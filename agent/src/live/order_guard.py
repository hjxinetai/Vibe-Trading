"""交易前执行门控（SPEC.md 授权令执行 §3）。

:class:`LiveOrderGuardTool` 是拥有实盘订单门控的专用包装器。它子类化
:class:`~src.tools.mcp.MCPRemoteTool`，仅对券商的下单（WRITE/UNKNOWN）
远程工具实例化；每个读取工具保持未触及的普通 ``MCPRemoteTool.execute()``
路径，无门控。

在每次 ``execute()`` 时，它按顺序运行，且**全部故障闭合**，在任何券商调用之前：

1. ``load_mandate`` — 无有效授权令/未知模式版本 → 拒绝。
2. 过期 — 超过 ``consent.expires_at`` → 拒绝（路由到重新授权）。
3. ``halt_flag_set`` — 紧急停止已触发 → 拒绝，无远程调用。
4. ``extract_order_intent`` — 无法解析的订单 → 拒绝。
5. 通过券商的 READ MCP 工具读取持仓 + 余额（普通路径）。
6. ``check_mandate`` — 允许（通过 ``super().execute`` 转发）/ 拒绝
   （结构性：universe|instrument）/ 暂停等待重新授权（数量型）。

每日 ``trade_counter.json`` 仅在确认允许且转发的券商结果**非错误**时
递增（``MCPServerAdapter.call_tool`` 返回错误信封，不抛出异常——失败的转发
从未下过订单，也从不消耗计数），带 UTC 日期翻转。每个决策通过
:func:`src.live.audit.write_live_action` 写入一条实盘操作审计事件，
返回的 tool_result 在冻结的 ``"live_action"`` 键下携带该脱敏记录，
以便 api_server SSE 中继可以发出 ``live.action`` 事件而无需触及代理循环。

当订单按 ``quantity`` 计价时，门控推导实时报价（券商 ``get_quotes``
READ 工具优先，然后数据加载器），并执行显式名义金额和
``quantity`` × 价格中**较大者**——当无法获取报价时故障闭合拒绝——
以保持名义金额/敞口/杠杆上限的可执行性。

``repeatable = False`` 镜像了 ``MCPServerAdapter._call_tool`` 中的不重试
立场——实盘订单绝不能被静默重新发出。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from src.live.audit import LiveActionEvent, write_live_action
from src.live.enforcement import (
    BREACH_KIND_INSTRUMENT,
    BREACH_KIND_UNIVERSE,
    BreachEvent,
    OrderIntent,
    check_mandate,
    instrument_asset_class,
    last_price_usd,
)
from src.live.extractors import get_extractor
from src.live.halt import halt_flag_set
from src.live.mandate.model import MANDATE_SCHEMA_VERSION, Mandate
from src.live.mandate.store import load_mandate
from src.live.paths import broker_dir
from src.tools.mcp import MCPRemoteTool, MCPRemoteToolSpec, MCPServerAdapter

logger = logging.getLogger(__name__)

_COUNTER_FILENAME = "trade_counter.json"

#: api_server SSE 中继从返回的 tool_result 中读取的冻结标记键，
#: 用于发出 ``live.action`` 事件而无需触及代理循环。
LIVE_ACTION_RESULT_KEY = "live_action"

#: 门控用于快照持仓/余额和实时报价的回退 READ 工具。
#: ``src.trading`` 中的连接器映射在可用时覆盖这些。
_POSITIONS_TOOLS = ("get_positions",)
_BALANCE_TOOLS = ("get_account",)
_QUOTE_TOOLS = ("get_quotes",)

_DECISION_ALLOW = "allow"
_DECISION_DENY = "deny"
_DECISION_PAUSE = "pause_for_reauth"


class LiveOrderGuardTool(MCPRemoteTool):
    """券商下单远程工具的授权令执行包装器。"""

    repeatable = False
    is_readonly = False

    def __init__(
        self,
        adapter: MCPServerAdapter,
        spec: MCPRemoteToolSpec,
        *,
        broker: str | None = None,
        session_id: str = "",
    ) -> None:
        """初始化门控包装器。

        Args:
            adapter: 用于调用远程服务器的适配器（读 + 写）。
            spec: 下单远程工具的已解析本地元数据。
            broker: 用于授权令/计数器/停止查找的券商标识。
                默认为规格的 ``server_name``（通道以券商为键，例如
                ``"robinhood"``）。
            session_id: 来源会话 ID，标记到审计事件。
        """
        super().__init__(adapter, spec)
        self.broker = (broker or spec.server_name or "").strip().lower()
        self.session_id = session_id

    @property
    def remote_name(self) -> str:
        """券商的未加前缀的远程工具名称（例如 ``place_order``）。"""
        return self._spec.remote_name

    def execute(self, **kwargs: Any) -> str:
        """运行交易前门控，然后允许/拒绝/暂停订单。

        Args:
            **kwargs: 来自代理循环的订单工具参数。

        Returns:
            JSON 字符串：允许时为转发的券商结果；否则为结构化的拒绝信封
            （``status: "blocked"``），携带决策和（对于数量违规）
            :class:`BreachEvent`。
        """
        mandate = load_mandate(self.broker)
        if mandate is None or mandate.schema_version != MANDATE_SCHEMA_VERSION:
            return self._deny(
                reason="no valid mandate on file",
                checked=["mandate"],
                mandate=mandate,
            )

        if self._is_expired(mandate):
            return self._deny(
                reason="mandate expired — re-authorize",
                checked=["mandate", "expiry"],
                mandate=mandate,
                reauth=True,
            )

        if halt_flag_set(self.broker):
            return self._deny(
                reason="live trading halted",
                checked=["mandate", "expiry", "halt_flag"],
                mandate=mandate,
            )

        extractor = get_extractor(self.broker)
        intent = extractor(self.remote_name, kwargs) if extractor is not None else None
        if intent is None:
            return self._deny(
                reason="order intent could not be parsed",
                checked=["mandate", "expiry", "halt_flag", "intent"],
                mandate=mandate,
            )

        # 在授权令检查之前将任何数量对账为单一权威名义金额，
        # 以便 {notional_usd, quantity} 对不能绕过名义金额上限（H3），
        # 且仅数量订单保持上限可执行（H4）。
        intent = self._normalize_intent_notional(intent)
        if intent is None:
            return self._deny(
                reason="quantity order notional could not be priced (fail-closed)",
                checked=["mandate", "expiry", "halt_flag", "intent", "quote"],
                mandate=mandate,
            )

        positions = self._read_first(self._read_tools("positions", _POSITIONS_TOOLS))
        balance = self._read_first(self._read_tools("account", _BALANCE_TOOLS))
        daily_count = self._read_daily_count()

        breach = check_mandate(
            mandate,
            intent,
            positions,
            balance,
            broker=self.broker,
            remote_tool=self.remote_name,
            daily_count=daily_count,
        )

        if breach is None:
            return self._allow(mandate=mandate, intent=intent, kwargs=kwargs)

        if breach.kind in (BREACH_KIND_UNIVERSE, BREACH_KIND_INSTRUMENT):
            return self._deny_breach(breach, mandate=mandate, intent=intent, reauth=False)
        return self._deny_breach(breach, mandate=mandate, intent=intent, reauth=True)

    # -- 意图标准化（数量 → 名义金额）-----------------------------------------

    def _normalize_intent_notional(self, intent: OrderIntent) -> OrderIntent | None:
        """在意图上标记单一权威的 ``notional_usd``。

        关闭两个绕过路径（SPEC §4）：

        * **H3** — 同时携带 ``notional_usd`` 和 ``quantity`` 的订单
          以（显式名义金额，``quantity`` × 实时价格）中的较大者执行，
          因此小额名义金额不能将大额数量偷运过名义金额/敞口/杠杆计算。
        * **H4** — 仅数量订单从实时报价推导其名义金额，
          以保持名义金额上限的可执行性。

        故障闭合：当 ``quantity`` 存在但无法从券商报价工具或任何数据加载器
        获取报价时，订单被拒绝（返回 ``None``）而不是放行。
        当不存在 ``quantity`` 时，意图原样传递（其显式名义金额，如果有，
        在下游验证）。

        Args:
            intent: 提取器标准化的意图。

        Returns:
            一个 ``notional_usd`` 设置为执行值的新 :class:`OrderIntent`，
            或当数量订单无法定价时返回 ``None``。
        """
        if intent.quantity is None:
            return intent

        price = self._quote_price(intent)
        if price is None:
            return None
        implied = intent.quantity * price
        if implied != implied or implied <= 0:  # NaN / 非正 → 故障闭合
            return None

        explicit = intent.notional_usd if intent.notional_usd is not None else 0.0
        enforced = max(float(explicit), implied)
        return OrderIntent(
            symbol=intent.symbol,
            side=intent.side,
            notional_usd=enforced,
            quantity=intent.quantity,
            instrument_type=intent.instrument_type,
        )

    def _quote_price(self, intent: OrderIntent) -> float | None:
        """返回意图符号的实时 USD 价格，故障闭合。

        优先使用券商的 READ 报价工具（``get_quotes``），以便价格是券商自己的；
        回退到 Vibe-Trading 的数据加载器
        （:func:`src.live.enforcement.last_price_usd`，标准自动回退），
        当券商报价不可用时。当没有来源产生可用价格时返回 ``None``。

        Args:
            intent: 要定价符号的订单意图。

        Returns:
            正数 USD 价格，或 ``None``（→ 上游故障闭合拒绝）。
        """
        broker_price = self._broker_quote_price(intent.symbol)
        if broker_price is not None:
            return broker_price
        asset_class = instrument_asset_class(intent.instrument_type)
        if asset_class is None:
            return None
        try:
            return last_price_usd(intent.symbol, asset_class)
        except Exception as exc:  # 加载器链故障 → 故障闭合
            logger.warning("loader quote failed for %s: %s", intent.symbol, exc)
            return None

    def _broker_quote_price(self, symbol: str) -> float | None:
        """从券商的报价工具读取 ``symbol`` 的 USD 价格。

        通过非门控的读取路径（绝不通过门控）调用 ``get_quotes``，
        传入符号参数，并从常见信封形状中解析价格。
        在任何错误信封、缺失字段或无法解析的值时返回 ``None``——
        调用者随后回退到数据加载器。

        Args:
            symbol: 标准化大写符号。

        Returns:
            正数 USD 价格，或 ``None``。
        """
        for remote in self._read_tools("quote", _QUOTE_TOOLS):
            try:
                result = self._adapter.call_tool(
                    remote, {"symbol": symbol}, local_name=remote
                )
            except Exception as exc:
                logger.warning("broker quote tool %s failed: %s", remote, exc)
                continue
            if isinstance(result, dict) and result.get("status") == "error":
                continue
            price = _parse_quote_price(result, symbol)
            if price is not None:
                return price
        return None

    # -- 决策辅助方法 ---------------------------------------------------

    def _allow(self, *, mandate: Mandate, intent: OrderIntent, kwargs: dict) -> str:
        """原样转发订单；仅在成功时消耗计数 + 审计。

        ``MCPServerAdapter.call_tool`` 在券商/网络故障时不会抛出异常——
        它返回 ``{"status": "error", ...}`` 信封。因此门控检查转发的载荷（H2）：

        * **非错误** → 递增每日计数器并审计
          ``kind="order_placed"`` / ``outcome="accepted"``。
        * **错误信封** → 审计 ``kind="order_rejected"`` /
          ``outcome="error"``，不消耗每日计数（失败的转发
          从未下过订单）。

        无论哪种情况，返回的 tool_result 都在 :data:`LIVE_ACTION_RESULT_KEY`
        下携带脱敏的审计记录，以便 api_server SSE 中继可以发出
        ``live.action`` 事件而无需触及代理循环（H5）。
        """
        forwarded = super().execute(**kwargs)
        broker_response = self._safe_json(forwarded)
        is_error = self._is_error_envelope(broker_response)

        checked = [
            "mandate", "expiry", "halt_flag", "intent",
            "exclude_symbols", "allowed_instruments", "asset_classes",
            "max_order_notional_usd", "max_total_exposure_usd",
            "max_leverage", "max_trades_per_day", "account_funding_usd",
            "universe_floors",
        ]
        if is_error:
            record = self._audit(
                kind="order_rejected",
                outcome="error",
                mandate=mandate,
                intent=intent,
                broker_request=dict(kwargs),
                broker_response=broker_response,
                gate_decision={"allowed": True, "decision": _DECISION_ALLOW, "checked_limits": checked},
                error=self._error_message(broker_response),
            )
        else:
            # 仅确认的允许 + 非错误转发消耗每日计数。
            self._increment_daily_count()
            record = self._audit(
                kind="order_placed",
                outcome="accepted",
                mandate=mandate,
                intent=intent,
                broker_request=dict(kwargs),
                broker_response=broker_response,
                gate_decision={"allowed": True, "decision": _DECISION_ALLOW, "checked_limits": checked},
            )
        return self._embed_live_action(forwarded, record)

    def _deny(
        self,
        *,
        reason: str,
        checked: list[str],
        mandate: Mandate | None,
        reauth: bool = False,
    ) -> str:
        """审计 + 返回预意图/结构性拒绝的拒绝信封。"""
        record = self._audit(
            kind="order_rejected",
            outcome="blocked",
            mandate=mandate,
            intent=None,
            broker_request=None,
            broker_response=None,
            gate_decision={"allowed": False, "decision": _DECISION_DENY, "checked_limits": checked},
            error=reason,
        )
        return self._refusal(
            decision=_DECISION_DENY, reason=reason, reauth=reauth, record=record
        )

    def _deny_breach(
        self,
        breach: BreachEvent,
        *,
        mandate: Mandate,
        intent: OrderIntent,
        reauth: bool,
    ) -> str:
        """审计 + 返回 ``check_mandate`` 违规的拒绝。

        结构性违规（``reauth=False``）直接拒绝；数量违规
        （``reauth=True``）暂停等待重新授权，并展示完整的
        :class:`BreachEvent` 以便授权层可以渲染放宽提示。
        """
        decision = _DECISION_PAUSE if reauth else _DECISION_DENY
        record = self._audit(
            kind="breach",
            outcome="blocked",
            mandate=mandate,
            intent=intent,
            broker_request=None,
            broker_response=None,
            gate_decision={
                "allowed": False,
                "decision": decision,
                "limit": breach.limit,
                "kind": breach.kind,
                "limit_value": breach.limit_value,
                "attempted_value": breach.attempted_value,
            },
            error=breach.detail or f"order breaches {breach.limit}",
        )
        return self._refusal(
            decision=decision,
            reason=breach.detail or f"order breaches {breach.limit}",
            reauth=reauth,
            breach=breach,
            record=record,
        )

    def _refusal(
        self,
        *,
        decision: str,
        reason: str,
        reauth: bool,
        breach: BreachEvent | None = None,
        record: dict | None = None,
    ) -> str:
        """构建返回给代理循环的结构化拒绝信封。"""
        payload: dict[str, Any] = {
            "status": "blocked",
            "decision": decision,
            "reason": reason,
            "broker": self.broker,
            "remote_tool": self.remote_name,
            "requires_reauthorization": reauth,
        }
        if record is not None:
            payload[LIVE_ACTION_RESULT_KEY] = record
        if breach is not None:
            payload["breach"] = {
                "broker": breach.broker,
                "limit": breach.limit,
                "limit_value": breach.limit_value,
                "attempted_value": breach.attempted_value,
                "overage": breach.overage,
                "remote_tool": breach.remote_tool,
                "created_at": breach.created_at,
                "kind": breach.kind,
                "detail": breach.detail,
                "proposed_action": {
                    "symbol": breach.proposed_action.symbol,
                    "side": breach.proposed_action.side,
                    "notional_usd": breach.proposed_action.notional_usd,
                    "quantity": breach.proposed_action.quantity,
                    "instrument_type": breach.proposed_action.instrument_type.value,
                },
            }
        return json.dumps(payload, ensure_ascii=False)

    # -- 读取快照 ------------------------------------------------------

    def _read_first(self, candidates: tuple[str, ...]) -> object:
        """读取第一个响应的券商读取工具，故障闭合。

        通过普通 ``MCPServerAdapter.call_tool`` 路由（不通过门控），
        因此读取永远不会被门控。在任何错误信封或异常时返回 ``None``，
        以便下游检查故障闭合。

        Args:
            candidates: 按优先级排序的远程读取工具名称。

        Returns:
            第一个成功的工具结果载荷，或 ``None``。
        """
        for remote in candidates:
            try:
                result = self._adapter.call_tool(remote, {}, local_name=remote)
            except Exception as exc:
                logger.warning("live read tool %s failed: %s", remote, exc)
                continue
            if isinstance(result, dict) and result.get("status") == "error":
                continue
            return result
        return None

    def _read_tools(self, operation: str, fallback: tuple[str, ...]) -> tuple[str, ...]:
        """返回连接器特定的读取工具，回退到旧版名称。"""
        try:
            from src.trading.service import runner_tool_name

            remote = runner_tool_name(self.broker, operation)
        except Exception:  # pragma: no cover - 门控必须稍后故障闭合
            remote = None
        return (remote,) if remote else fallback

    # -- 每日计数器 ------------------------------------------------------

    def _counter_path(self):
        """返回每券商的 ``trade_counter.json`` 路径。"""
        return broker_dir(self.broker) / _COUNTER_FILENAME

    def _read_daily_count(self) -> int:
        """从持久化计数器返回今日订单计数（UTC 翻转）。

        缺失/不可读的计数器，或标记为先前 UTC 日期的计数器，
        读取为 ``0``。解析失败读取为 ``0``（计数是建议性的；
        券商执行硬上限）。
        """
        path = self._counter_path()
        if not path.is_file():
            return 0
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
        if not isinstance(raw, dict) or raw.get("date") != _utc_today():
            return 0
        try:
            return int(raw.get("count", 0))
        except (TypeError, ValueError):
            return 0

    def _increment_daily_count(self) -> None:
        """持久化今日递增后的订单计数（UTC 翻转，原子写入）。"""
        today = _utc_today()
        count = self._read_daily_count() + 1
        path = self._counter_path()
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_text(
            json.dumps({"date": today, "count": count}, ensure_ascii=False),
            encoding="utf-8",
        )
        tmp.replace(path)

    # -- 审计 + 杂项 -------------------------------------------------------

    def _audit(
        self,
        *,
        kind: str,
        outcome: str,
        mandate: Mandate | None,
        intent: OrderIntent | None,
        broker_request: dict | None,
        broker_response: dict | None,
        gate_decision: dict,
        error: str | None = None,
    ) -> dict | None:
        """写入一条实盘操作审计事件并返回脱敏记录。

        返回的记录（与写入账本的内容相同）嵌入在 tool_result 的
        :data:`LIVE_ACTION_RESULT_KEY` 下，以便 SSE 中继可以发出
        ``live.action`` 事件。审计绝不能阻塞决策，因此写入失败
        仅记录日志并返回 ``None``。

        Returns:
            脱敏的审计记录，或当写入失败时返回 ``None``。
        """
        consent = mandate.consent if mandate is not None else None
        try:
            event = LiveActionEvent(
                kind=kind,  # type: ignore[arg-type]
                session_id=self.session_id,
                outcome=outcome,  # type: ignore[arg-type]
                server=self.broker,
                remote_tool=self.remote_name,
                intent_normalized=_describe_intent(intent),
                mandate_snapshot_ref=consent.consent_token_sha256 if consent else None,
                consent_record_ref=consent.account_ref if consent else None,
                broker_request=broker_request,
                broker_response=broker_response,
                gate_decision=gate_decision,
                error=error,
            )
            return _record_live_action(event)
        except Exception as exc:  # 审计绝不能阻塞决策
            logger.warning("live-action audit write failed (%s): %s", kind, exc)
            return None

    def _is_expired(self, mandate: Mandate) -> bool:
        """返回授权令是否已超过其 ``expires_at``（故障闭合）。

        无法解析的 ``expires_at`` 被视为已过期（故障闭合）：
        具有格式错误过期时间的实盘授权令不得继续交易。
        """
        raw = mandate.consent.expires_at
        try:
            expires = datetime.fromisoformat(raw)
        except (TypeError, ValueError):
            return True
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) >= expires

    @staticmethod
    def _safe_json(text: str) -> dict | None:
        """尽力解析转发的券商结果用于审计记录。"""
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            return {"raw": text}
        return parsed if isinstance(parsed, dict) else {"raw": parsed}

    @staticmethod
    def _is_error_envelope(broker_response: dict | None) -> bool:
        """转发的结果是否为错误信封（H2）。

        ``MCPServerAdapter.call_tool`` 在券商/网络故障时返回
        ``{"status": "error", ...}`` 而不抛出异常。也将缺失/不可解析的
        响应视为错误（故障闭合：没有确认订单已下达）。
        """
        if not isinstance(broker_response, dict):
            return True
        return str(broker_response.get("status", "")).lower() == "error"

    @staticmethod
    def _error_message(broker_response: dict | None) -> str:
        """从错误信封中提取人类可读的错误信息。"""
        if isinstance(broker_response, dict):
            for key in ("error", "message", "detail"):
                value = broker_response.get(key)
                if isinstance(value, str) and value:
                    return value
        return "broker forward returned an error"

    @staticmethod
    def _embed_live_action(forwarded: str, record: dict | None) -> str:
        """在冻结的实盘操作键下嵌入脱敏的审计记录（H5）。

        转发的券商结果是 JSON 对象字符串；记录作为顶层 ``live_action``
        键添加，以便 api_server SSE 中继可以发出 ``live.action`` 事件
        而无需触及 ``loop.py``。如果结果不是 JSON 对象或没有记录，
        转发的字符串原样返回。
        """
        if record is None:
            return forwarded
        try:
            payload = json.loads(forwarded)
        except (TypeError, ValueError):
            return forwarded
        if not isinstance(payload, dict):
            return forwarded
        payload[LIVE_ACTION_RESULT_KEY] = record
        return json.dumps(payload, ensure_ascii=False)


def _record_live_action(event: LiveActionEvent) -> dict | None:
    """使用关键字合约调用 ``write_live_action``，回退到位置参数。

    冻结的合约是
    ``write_live_action(event, *, event_callback=None, trace_writer=None)``
    （G2 正在更新签名）。如果目前仅存在位置参数形式，关键字调用会
    抛出 ``TypeError``，我们回退到位置参数，以便此包对任一签名都能工作。
    """
    try:
        return write_live_action(event, event_callback=None, trace_writer=None)
    except TypeError:
        return write_live_action(event)


def _parse_quote_price(result: object, symbol: str) -> float | None:
    """从券商报价工具载荷中提取正数 USD 价格，故障闭合。

    接受 ``get_quotes`` 读取工具可能返回的常见信封形状：

    * 带有价格字段的扁平字典（``price`` / ``last_price`` / ``last`` /
      ``mark_price`` / ``ask`` / ``bid``）；
    * 以符号为键 → 报价字典的字典；
    * 带有 ``quotes`` / ``data`` 报价字典列表的字典（当存在时按
      ``symbol`` / ``ticker`` 匹配，否则取唯一条目）。

    未知的额外键被忽略，绝不猜测。在无法解析时返回 ``None``，
    以便调用者回退到数据加载器。

    Args:
        result: 券商报价工具的标准化载荷。
        symbol: 请求的标准化大写符号。

    Returns:
        正数 USD 价格，或 ``None``。
    """
    if not isinstance(result, dict):
        return None

    direct = _price_from_quote_dict(result)
    if direct is not None:
        return direct

    keyed = result.get(symbol)
    if isinstance(keyed, dict):
        price = _price_from_quote_dict(keyed)
        if price is not None:
            return price

    for container_key in ("quotes", "data", "results"):
        rows = result.get(container_key)
        if not isinstance(rows, list):
            continue
        match = _match_quote_row(rows, symbol)
        if match is not None:
            price = _price_from_quote_dict(match)
            if price is not None:
                return price
    return None


def _match_quote_row(rows: list, symbol: str) -> dict | None:
    """从列表中选取 ``symbol`` 的报价行，或唯一条目。"""
    dict_rows = [row for row in rows if isinstance(row, dict)]
    for row in dict_rows:
        for key in ("symbol", "ticker", "instrument"):
            value = row.get(key)
            if isinstance(value, str) and value.strip().upper() == symbol:
                return row
    return dict_rows[0] if len(dict_rows) == 1 else None


def _price_from_quote_dict(quote: dict) -> float | None:
    """从报价字典中返回第一个可解析的正数价格，否则返回 None。"""
    for key in ("price", "last_price", "last", "mark_price", "close", "ask", "bid"):
        if key in quote:
            try:
                value = float(quote[key])
            except (TypeError, ValueError):
                continue
            if value == value and value > 0:  # 有限 + 正数
                return value
    return None


def _utc_today() -> str:
    """返回今日 UTC 日历日期，格式为 ``YYYY-MM-DD``。"""
    return datetime.now(timezone.utc).date().isoformat()


def _describe_intent(intent: OrderIntent | None) -> str | None:
    """渲染审计记录的人类可读标准化意图。"""
    if intent is None:
        return None
    size = (
        f"${intent.notional_usd:g}"
        if intent.notional_usd is not None
        else f"{intent.quantity:g} units"
        if intent.quantity is not None
        else "?"
    )
    return f"{intent.side} {size} {intent.symbol} ({intent.instrument_type.value})"
