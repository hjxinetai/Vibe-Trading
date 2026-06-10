"""崩溃恢复 + 持仓对账（SPEC.md §7.5 组件5）。

这是持久化运行时中最困难的部分，**没有nanobot对应物**。在启动时和每个交易tick之前，
运行器必须回答一个问题才能被允许再次交易：*券商真实状态是否与我们崩溃前持久化的
最后已知状态匹配？* 交易不是幂等的，因此朴素的"恢复+重发"会弥补一个漏洞
（丢失工作），却打开一个更严重的漏洞（双重交易真实资金）。

危险情况是**下单过程中崩溃**：我们请求券商下单，进程死亡，我们永远不知道是否成交。
订单可能是挂起的、可能已成交、或者可能从未到达券商。不重试规则
（SPEC §8.5 — ``_call_tool`` 故意从不重试变更调用，且
``LiveOrderGuardTool.repeatable = False``）意味着我们**绝不**自动重发此类订单。
因此对账的职责是*分类并呈现*模糊性，绝不自动纠正或自动重发。

设计合约（冻结 — R2的运行器盲导入这些）：

* :func:`reconcile` 接收券商键加上三个**注入的READ可调用对象**
  （``read_positions`` / ``read_balance`` / ``read_open_orders``）。这些在运行时
  是券商的只读MCP工具，在测试中是桩。对账**绝不**接收、持有或调用券商*写入*工具
  ——这就是我们在结构上保证它不能重发订单的方式。
* 它将券商真实状态与持久化的最后已知状态进行差异比较，后者位于
  ``<runtime_root>/<broker>/runtime_state.json``（通过
  :func:`src.live.paths.broker_dir`）。
* 每个差异被分类为 :class:`DeltaKind` 之一：
  ``matched`` / ``unknown_fill`` / ``orphan_order`` / ``mid_order_ambiguous``。
* 返回的 :class:`ReconcileReport` 携带分类后的差异以及运行器查询的
  整体 ``is_safe`` / ``requires_halt`` 标志。任何
  ``mid_order_ambiguous``（或 ``unknown_fill``）差异都会翻转 ``requires_halt``：
  运行器停止并呈现——绝不静默重试。
* 在*干净*的对账（券商真实状态完全对账，无模糊性）之后，新的最后已知状态
  被原子持久化（临时文件 + ``os.replace``）。

幂等性 / 客户端订单ID：当客户端订单ID可以从记录状态推导时，我们将其携带在
差异和 :attr:`ReconcileReport.recorded_client_order_ids` 中，以便运行器/券商层
可以去重而非重发。映射到客户端订单ID的确切券商字段是券商特定的；
参见 ``_client_order_id`` 中需要真实券商目录的映射TODO。
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from src.live.mandate.store import load_mandate
from src.live.paths import broker_dir

logger = logging.getLogger(__name__)

#: 券商目录下持久化的最后已知运行时状态的文件名。
_STATE_FILENAME = "runtime_state.json"

#: 持久化运行时状态文档的schema版本。
RUNTIME_STATE_SCHEMA_VERSION = 1

#: 券商READ可调用对象：无参数，返回券商真实载荷。
#: ``read_positions`` / ``read_open_orders`` 返回字典序列；
#: ``read_balance`` 返回单个字典。它们在运行时是券商的只读MCP工具，
#: 在测试中是构造的桩。它们都不变更状态。
ReadList = Callable[[], Sequence[Mapping[str, Any]]]
ReadDict = Callable[[], Mapping[str, Any]]


class DeltaKind:
    """单个对账差异的分类标签。

    不是 :class:`enum.Enum`，以便调用方可以在审计记录中与裸字符串比较而无需导入；
    集合是封闭的，在此处记录。

    Attributes:
        MATCHED: 券商真实状态和我们的记录状态一致——无需操作。
        UNKNOWN_FILL: 券商显示了一个我们没有记录的成交（持仓或已成交订单）。
            危险：真实资金在没有我们审计追踪的情况下移动了。强制停止。
        ORPHAN_ORDER: 我们记录了一个券商不显示的挂单/未成交订单。
            它已被取消、拒绝或成交后在场外清算。不自动重发；呈现给运行器调查。
        MID_ORDER_AMBIGUOUS: 我们记录了一个*已提交但未确认*的订单
            （在崩溃前下单，从未审计为已接受/已成交），而券商既不显示它挂起
            也不确认匹配的成交。它可能在我们审计写入之前就已成交。不重试规则
            禁止重发；此差异被呈现并强制停止。
    """

    MATCHED = "matched"
    UNKNOWN_FILL = "unknown_fill"
    ORPHAN_ORDER = "orphan_order"
    MID_ORDER_AMBIGUOUS = "mid_order_ambiguous"


#: 意味着真实资金可能在没有干净审计追踪的情况下移动的差异类型，
#: 因此运行器必须停止并呈现，而非在下一个tick交易。
_HALTING_KINDS = frozenset({DeltaKind.UNKNOWN_FILL, DeltaKind.MID_ORDER_AMBIGUOUS})


@dataclass(frozen=True)
class ReconcileDelta:
    """券商真实状态与记录状态之间的一个分类差异。

    Attributes:
        kind: :class:`DeltaKind` 的标签之一。
        subject: ``"order"`` 或 ``"position"`` — 此差异涉及的券商事实类型。
        identity: 主题的稳定标识（券商订单ID或符号），用于关联差异的两端。
            绝不是凭证。
        client_order_id: 当可用时从记录状态推导的客户端订单ID，
            以便运行器可以去重而非重发。当无法推导时为 ``None``
            （例如未知的券商侧成交）。
        detail: 此差异被提出原因的人类可读解释。
        recorded: 主题的记录状态视图（脱敏安全；仅ID和数量），
            或当我们没有记录时为 ``None``。
        broker: 主题的券商真实状态视图，或当券商未报告时为 ``None``。
    """

    kind: str
    subject: str
    identity: str
    client_order_id: str | None
    detail: str
    recorded: Mapping[str, Any] | None
    broker: Mapping[str, Any] | None


@dataclass(frozen=True)
class ReconcileReport:
    """一次对账通过的结果（SPEC §7.5 组件5）。

    运行器（R2）在构造交易回合**之前**查询 :attr:`is_safe` / :attr:`requires_halt`。
    对账绝不自动重发或自动纠正：``requires_halt`` 报告意味着运行器停止并
    呈现差异，遵循不重试规则（SPEC §8.5）。

    Attributes:
        broker: 生成此报告的券商键。
        ts: 对账通过的ISO-8601 UTC时间戳（毫秒精度）。
        deltas: 所有分类差异；空 == 完全对账。
        recorded_client_order_ids: 我们为挂单存档的客户端订单ID，
            呈现出来以便券商层可以去重而非重发。
        state_persisted: 当干净对账持久化了新的最后已知状态时为 ``True``；
            当通过不安全而保留持久化时为 ``False``（我们绝不覆盖未解决模糊性的
            持久化记录）。
        had_prior_state: 在冷启动/首次启动时为 ``False``（无先前状态文件），
            当加载并差异比较了先前持久化状态时为 ``True``。
    """

    broker: str
    ts: str
    deltas: tuple[ReconcileDelta, ...]
    recorded_client_order_ids: tuple[str, ...]
    state_persisted: bool
    had_prior_state: bool

    @property
    def is_safe(self) -> bool:
        """当没有差异需要停止时返回 ``True``。

        安全意味着运行器可以继续构造交易回合。安全报告仍可能携带
        良性的 ``matched`` / ``orphan_order`` 差异；它仅排除
        资金移动无审计的类型。
        """
        return not self.requires_halt

    @property
    def requires_halt(self) -> bool:
        """当任何差异意味着运行器必须停止+呈现时返回 ``True``。

        在 ``unknown_fill`` 或 ``mid_order_ambiguous`` 时触发——这些情况下
        真实资金可能在没有干净审计追踪的情况下移动。不重试规则禁止通过重发
        解决这些问题；它们必须被呈现给人类。
        """
        return any(delta.kind in _HALTING_KINDS for delta in self.deltas)


def _utc_now_iso_ms() -> str:
    """返回当前UTC时间，格式为毫秒精度的ISO-8601字符串。"""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _client_order_id(recorded_order: Mapping[str, Any]) -> str | None:
    """从记录的订单推导客户端订单ID用于去重。

    客户端订单ID是券商回显的幂等键，以便调用方可以识别自己的先前提交
    而非重发。我们在下单时存储它；此处我们读回它。

    TODO(broker-catalog): 规范字段名是券商特定的。Robinhood Agentic MCP的
    订单schema尚未冻结（SPEC §9 "still open"），因此我们查找下面的知名别名。
    当真实目录落地时，在每个券商的映射中固定确切字段，而非此别名扫描。

    Args:
        recorded_order: 持久化状态中的一个记录订单字典。

    Returns:
        客户端订单ID字符串，或当没有记录时为 ``None``。
    """
    for key in ("client_order_id", "client_oid", "clientOrderId", "clord_id"):
        value = recorded_order.get(key)
        if value:
            return str(value)
    return None


def _order_identity(order: Mapping[str, Any]) -> str | None:
    """返回用于跨侧关联订单的券商侧标识。

    优先使用券商订单ID；回退到客户端订单ID，以便已提交但未确认的订单
    （尚无券商ID）仍有用于差异比较的稳定标识。

    Args:
        order: 来自券商真实状态或记录状态的订单字典。

    Returns:
        稳定标识字符串，或当订单不携带任何ID时为 ``None``。
    """
    for key in ("order_id", "id", "broker_order_id"):
        value = order.get(key)
        if value:
            return str(value)
    return _client_order_id(order)


def _is_confirmed(recorded_order: Mapping[str, Any]) -> bool:
    """返回记录的订单是否在任何崩溃前已被持久化确认。

    记录的订单在我们审计了券商的接受并获知其券商订单ID后即为"已确认"。
    未确认的订单是我们提交了但从未持久化其命运的订单——下单过程中崩溃的候选。

    Args:
        recorded_order: 持久化状态中的一个记录订单字典。

    Returns:
        当订单有券商订单ID且状态非挂起时为 ``True``。
    """
    has_broker_id = any(recorded_order.get(k) for k in ("order_id", "id", "broker_order_id"))
    status = str(recorded_order.get("status", "")).lower()
    return has_broker_id and status not in ("", "pending", "submitted", "unconfirmed")


def _position_symbol(position: Mapping[str, Any]) -> str | None:
    """返回持仓字典的符号，缺失/平仓时为 ``None``。"""
    symbol = position.get("symbol") or position.get("ticker")
    return str(symbol) if symbol else None


def _position_qty(position: Mapping[str, Any]) -> float:
    """返回持仓字典的有符号数量（缺失时为0.0）。"""
    for key in ("qty", "quantity", "position"):
        if key in position and position[key] is not None:
            try:
                return float(position[key])
            except (TypeError, ValueError):
                return 0.0
    return 0.0


def reconcile(
    broker: str,
    read_positions: ReadList,
    read_balance: ReadDict,
    read_open_orders: ReadList,
) -> ReconcileReport:
    """将券商真实状态与持久化的最后已知状态进行对账。

    通过注入的READ可调用对象拉取券商的持仓、余额和挂单，将它们与
    上次关机/崩溃前持久化的状态（``<runtime_root>/<broker>/runtime_state.json``）
    进行差异比较，分类每个差异，并返回 :class:`ReconcileReport`。授权令被加载
    用于来源/日志上下文，但对账与授权令形状无关。在干净（安全）对账时，
    新的最后已知状态被原子持久化；在不安全对账时，未解决模糊性的持久化记录
    保持不变。

    此函数**绝不**变更券商状态：它只被传递READ可调用对象，没有写入路径。
    不重试规则（SPEC §8.5）在设计上被强制执行——模糊订单被分类为
    ``mid_order_ambiguous`` 并通过 :attr:`ReconcileReport.requires_halt` 呈现，
    绝不重发。

    Args:
        broker: 券商键，例如 ``"robinhood"``。
        read_positions: 注入的READ可调用对象，返回当前券商持仓作为字典序列。
        read_balance: 注入的READ可调用对象，返回券商余额字典。
        read_open_orders: 注入的READ可调用对象，返回挂单/未成交订单
            作为字典序列。

    Returns:
        分类后的 :class:`ReconcileReport`。运行器在决定本tick是否可以交易之前
        查询 :attr:`ReconcileReport.is_safe` / :attr:`~ReconcileReport.requires_halt`。
    """
    # 仅用于来源上下文；对账不依赖其形状。
    mandate = load_mandate(broker)
    if mandate is None:
        logger.info("reconcile(%s): no committed mandate on file (provenance only)", broker)

    prior = _load_state(broker)
    had_prior_state = prior is not None
    recorded_orders = list(prior.get("open_orders", [])) if prior else []
    recorded_positions = list(prior.get("positions", [])) if prior else []

    broker_orders = list(read_open_orders())
    broker_positions = list(read_positions())
    balance = dict(read_balance())  # 为持久化快照+调用方上下文而拉取

    # 在冷启动/首次启动时，没有持久化基线可供差异比较，因此券商真实状态
    # 直接成为基线，差异为零——我们从未记录过的持仓不是"未知成交"，
    # 因为我们从未记录过任何东西。差异比较仅在先前持久化状态存在时运行。
    deltas: list[ReconcileDelta] = []
    if had_prior_state:
        deltas.extend(_diff_orders(recorded_orders, broker_orders))
        deltas.extend(_diff_positions(recorded_positions, broker_positions))

    recorded_client_order_ids = tuple(
        coid for coid in (_client_order_id(o) for o in recorded_orders) if coid
    )

    report = ReconcileReport(
        broker=broker,
        ts=_utc_now_iso_ms(),
        deltas=tuple(deltas),
        recorded_client_order_ids=recorded_client_order_ids,
        state_persisted=False,
        had_prior_state=had_prior_state,
    )

    # 仅在干净对账时持久化新的最后已知状态。我们绝不覆盖未解决模糊性的
    # 持久化记录——运行器需要原始记录订单来呈现给人类。
    if report.is_safe:
        _persist_state(broker, broker_orders, broker_positions, balance, report.ts)
        report = ReconcileReport(
            broker=report.broker,
            ts=report.ts,
            deltas=report.deltas,
            recorded_client_order_ids=report.recorded_client_order_ids,
            state_persisted=True,
            had_prior_state=report.had_prior_state,
        )
    else:
        logger.warning(
            "reconcile(%s): UNSAFE — %d halting delta(s); state NOT advanced",
            broker,
            sum(1 for d in report.deltas if d.kind in _HALTING_KINDS),
        )

    return report


def _diff_orders(
    recorded_orders: Sequence[Mapping[str, Any]],
    broker_orders: Sequence[Mapping[str, Any]],
) -> list[ReconcileDelta]:
    """分类差异的订单侧。

    Args:
        recorded_orders: 关机前我们持久化为挂起/已提交的订单。
        broker_orders: 券商当前报告为挂起/挂单的订单。

    Returns:
        每个已匹配、孤立或下单过程中模糊的订单对应一个 :class:`ReconcileDelta`。
        （未知的券商侧成交通过 :func:`_diff_positions` 在持仓侧呈现；
        记录侧缺少但券商侧仍*挂起*的券商订单是良性的，不提出。）
    """
    broker_by_id = {
        ident: order
        for order in broker_orders
        if (ident := _order_identity(order)) is not None
    }

    deltas: list[ReconcileDelta] = []
    for recorded in recorded_orders:
        identity = _order_identity(recorded)
        coid = _client_order_id(recorded)
        if identity is not None and identity in broker_by_id:
            deltas.append(
                ReconcileDelta(
                    kind=DeltaKind.MATCHED,
                    subject="order",
                    identity=identity,
                    client_order_id=coid,
                    detail="recorded order still open on broker",
                    recorded=dict(recorded),
                    broker=dict(broker_by_id[identity]),
                )
            )
            continue

        # 券商不显示挂起的记录订单。分歧取决于我们是否在崩溃前
        # 持久化确认了它。
        if _is_confirmed(recorded):
            deltas.append(
                ReconcileDelta(
                    kind=DeltaKind.ORPHAN_ORDER,
                    subject="order",
                    identity=identity or (coid or "<unknown>"),
                    client_order_id=coid,
                    detail=(
                        "confirmed order absent from broker open-orders "
                        "(cancelled / rejected / filled-and-cleared); not resent"
                    ),
                    recorded=dict(recorded),
                    broker=None,
                )
            )
        else:
            deltas.append(
                ReconcileDelta(
                    kind=DeltaKind.MID_ORDER_AMBIGUOUS,
                    subject="order",
                    identity=identity or (coid or "<unknown>"),
                    client_order_id=coid,
                    detail=(
                        "submitted-but-unconfirmed order: may have filled before "
                        "the audit write; no-retry rule forbids resend — surfaced "
                        "for halt"
                    ),
                    recorded=dict(recorded),
                    broker=None,
                )
            )
    return deltas


def _diff_positions(
    recorded_positions: Sequence[Mapping[str, Any]],
    broker_positions: Sequence[Mapping[str, Any]],
) -> list[ReconcileDelta]:
    """分类差异的持仓侧。

    我们没有记录的券商持仓（或数量）是 ``unknown_fill``：
    真实资金在没有匹配审计记录的情况下移动了。仍与券商真实状态匹配的
    记录持仓是 ``matched``。

    Args:
        recorded_positions: 关机前我们持久化的持仓。
        broker_positions: 券商当前报告的持仓。

    Returns:
        每个券商真实状态与记录快照不同（或匹配）的符号对应一个 :class:`ReconcileDelta`。
    """
    recorded_by_symbol = {
        sym: _position_qty(p)
        for p in recorded_positions
        if (sym := _position_symbol(p)) is not None
    }

    deltas: list[ReconcileDelta] = []
    for position in broker_positions:
        symbol = _position_symbol(position)
        if symbol is None:
            continue
        broker_qty = _position_qty(position)
        recorded_qty = recorded_by_symbol.get(symbol)
        if recorded_qty is not None and recorded_qty == broker_qty:
            deltas.append(
                ReconcileDelta(
                    kind=DeltaKind.MATCHED,
                    subject="position",
                    identity=symbol,
                    client_order_id=None,
                    detail="recorded position matches broker truth",
                    recorded={"symbol": symbol, "qty": recorded_qty},
                    broker=dict(position),
                )
            )
        else:
            deltas.append(
                ReconcileDelta(
                    kind=DeltaKind.UNKNOWN_FILL,
                    subject="position",
                    identity=symbol,
                    client_order_id=None,
                    detail=(
                        "broker reports a position/quantity we have no record of "
                        f"(recorded={recorded_qty}, broker={broker_qty}); "
                        "real money moved without a matching audit record"
                    ),
                    recorded=(
                        None
                        if recorded_qty is None
                        else {"symbol": symbol, "qty": recorded_qty}
                    ),
                    broker=dict(position),
                )
            )
    return deltas


def _state_path(broker: str) -> Path:
    """返回 ``broker`` 的持久化运行时状态路径。"""
    return broker_dir(broker) / _STATE_FILENAME


def _load_state(broker: str) -> dict[str, Any] | None:
    """加载 ``broker`` 的持久化最后已知运行时状态。

    加载是故障开放到冷启动的：缺失文件意味着首次/冷启动（``None``）。
    *损坏的*文件不会被静默视为冷启动——那会隐藏部分写入——它被重命名到一边
    并作为全新启动呈现，因此差异比较永远不会针对半真半假的数据运行。

    Args:
        broker: 券商键。

    Returns:
        解码后的状态字典，或冷启动/不可读状态时为 ``None``。
    """
    path = _state_path(broker)
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        corrupt = path.with_name(f"{path.name}.corrupt-{int(datetime.now().timestamp())}")
        try:
            os.replace(path, corrupt)
        except OSError:
            pass
        logger.warning(
            "reconcile(%s): runtime_state.json unreadable (%s); renamed to %s, cold start",
            broker,
            exc,
            corrupt.name,
        )
        return None
    if not isinstance(raw, dict):
        logger.warning("reconcile(%s): runtime_state.json is not an object; cold start", broker)
        return None
    return raw


def _persist_state(
    broker: str,
    open_orders: Sequence[Mapping[str, Any]],
    positions: Sequence[Mapping[str, Any]],
    balance: Mapping[str, Any],
    ts: str,
) -> None:
    """原子地持久化新的最后已知状态（临时文件 + ``os.replace``）。

    同目录临时文件被写入然后原子重命名覆盖目标，因此写入过程中的SIGKILL
    永远不会留下后续对账可能误读的截断状态文件（镜像授权令提交+调度器存储
    模式，SPEC §7.5 组件1）。

    Args:
        broker: 券商键。
        open_orders: 要记录为新基线的券商真实挂单。
        positions: 要记录为新基线的券商真实持仓。
        balance: 券商真实余额快照。
        ts: 用于标记状态的ISO-8601 UTC时间戳。
    """
    payload = {
        "schema_version": RUNTIME_STATE_SCHEMA_VERSION,
        "broker": broker,
        "reconciled_at": ts,
        "open_orders": [dict(o) for o in open_orders],
        "positions": [dict(p) for p in positions],
        "balance": dict(balance),
    }
    path = _state_path(broker)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        # 在没有POSIX权限的平台（例如Windows）上尽力而为。
        pass
    os.replace(tmp, path)
