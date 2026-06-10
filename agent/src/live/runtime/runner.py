"""持久化实盘交易运行器循环（SPEC.md §7.5 组件2 + 7）。

运行器是将交互式授权通道转化为*自主*通道的持久化进程：它按调度/市场触发器唤醒，
在已提交的授权令范围内决策和交易，然后休眠，并在重启后存活。本模块实现了
§7.5 八个组件中的两个：

* **组件2 — 运行器循环。** 每个tick按固定的故障闭合顺序执行：
  ``halt → 主动过期 → 对账 → 自主回合 → 审计``。授权令被**内联钉入**
  本运行器构建的回合提示中，因此能经受 ``loop.py`` 的5层压缩——在运行器自有的
  提示字符串中完成，绝不编辑受保护的 ``src/agent/context.py``。
* **组件7 — 主动过期。** ``ConsentMeta.expires_at`` 在每个tick检查
  （而非仅在下单时）：过期的授权令触发停止并清除权限*在任何代理调用之前*，
  因此死授权令永远不会到达下单路径。

此处遵循的信任与安全不变量：

* **仅通过调用方调用代理。** 代理仅通过已有的公共入口（默认绑定到
  ``SessionService.send_message`` 的注入式异步调用方）访问。本模块从不导入或编辑
  ``src/agent/`` 或 ``src/session/`` 内部——它是一个*调用方*。
* **变更调用不重试（§8 发现5）。** 当对账发现不安全/模糊的券商状态时
  （例如下单过程中崩溃，成交可能在审计写入之前已落地），tick**中止**——
  绝不自动重发。对账而非重发，才能闭合跨重启的双重交易漏洞。
* **通过重计算恢复。** :meth:`LiveRunner.run_loop` 在（重新）启动时重新加载
  授权令并重新计算调度；没有中途任务检查点。

每个外部依赖——调度器、触发器、对账、代理调用方和时钟——都是可注入的，
因此运行器无需实盘代理或券商即可进行单元测试。参见 ``docs/live-trading/SPEC.md``
§7.5。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Mapping, Protocol

from src.live.audit import LiveActionEvent, write_live_action
from src.live.halt import halt_flag_set, trip_halt
from src.live.mandate.model import Mandate
from src.live.mandate.store import load_mandate
from src.live.runtime.flatten import flatten_and_cancel
from src.live.runtime.jobstore import JobStore
from src.live.runtime.liveness import write_heartbeat
from src.live.runtime.scheduler import Job, Scheduler
from src.live.runtime.triggers import Trigger, due_now

logger = logging.getLogger(__name__)

#: Tick结果码（:meth:`LiveRunner.run_once` 的 ``outcome`` 键）。
TICK_HALTED = "halted"
TICK_NO_MANDATE = "no_mandate"
TICK_EXPIRED = "expired"
TICK_RECONCILE_UNSAFE = "reconcile_unsafe"
TICK_RECONCILE_ERROR = "reconcile_error"
TICK_INVOKED = "invoked"
TICK_ERROR = "error"

#: 当运行器触发HALT哨兵时记录的停止来源归因。
_RUNNER_TRIP_SOURCE = "file"

#: MARKET触发器的默认监控节奏（毫秒）——运行器按此间隔唤醒，
#: tick本身重新检查市场状态+授权令。60秒保持运行器响应性而不冲击券商。
#: 运维人员可通过 ``LiveRunner(market_watch_ms=...)`` 按运行器配置；
#: 这是一个运维轮询旋钮，而非用户授权的安全限制，
#: 因此它位于运行器上（而非仅承载交易限制的授权令上）。
_DEFAULT_MARKET_WATCH_MS = 60_000

# ---- 注入依赖契约（鸭子类型；针对R1/R3/R4盲编码）---------------


class _Job(Protocol):
    """运行器依赖的最小 :class:`src.live.runtime.scheduler.Job` 视图。"""

    id: str
    next_run_at: int
    schedule: Any


class _Scheduler(Protocol):
    """最小 :class:`src.live.runtime.scheduler.Scheduler` 视图（R1契约）。"""

    def start(self) -> Any: ...

    def stop(self) -> Any: ...

    def add_job(self, job: _Job) -> Any: ...

    def remove_job(self, job_id: str) -> Any: ...


#: 异步代理调用方：``(session_id, prompt) -> result dict``。默认绑定到
#: 公共 ``SessionService.send_message`` 入口（而非循环内部）。
AgentCaller = Callable[[str, str], Awaitable[Mapping[str, Any]]]

#: 匹配R4的对账可调用对象：``reconcile(broker, read_positions,
#: read_balance, read_open_orders) -> ReconcileReport``。
ReconcileFn = Callable[..., Any]

#: 注入对账的券商READ可调用对象（无写入面）。
ReadCallable = Callable[[], Any]

#: 注入抢占式停止扫描的券商WRITE可调用对象（下单/撤单）。
#: 接收规范化订单/撤单字典，返回券商原始响应。
SubmitCallable = Callable[[dict[str, Any]], Mapping[str, Any]]

#: 抢占式平仓动作签名（镜像
#: :func:`src.live.runtime.flatten.flatten_and_cancel`）。可注入，以便测试
#: 可以断言在停止触发时它恰好触发一次而无需真实券商。
FlattenFn = Callable[..., Mapping[str, Any]]

#: 心跳写入器签名（镜像
#: :func:`src.live.runtime.liveness.write_heartbeat`）。可注入，以便测试
#: 可以观察每个tick的存活写入而无需触碰文件系统。
HeartbeatFn = Callable[..., int]

#: 返回时区感知UTC ``datetime`` 的时钟（注入以实现确定性）。
ClockFn = Callable[[], datetime]


def _default_clock() -> datetime:
    """返回当前时间作为时区感知的UTC ``datetime``。"""
    return datetime.now(timezone.utc)


def _report_is_unsafe(report: Any) -> bool:
    """返回对账报告是否标记了不安全/模糊状态。

    R4拥有 :class:`~src.live.runtime.reconcile.ReconcileReport`；其具体
    字段名未在本包契约中冻结，因此此处防御性地读取报告的可能形状，
    并**故障闭合**（将无法识别的报告视为不安全），这样模糊的券商状态
    永远不会滑入交易路径。

    Args:
        report: 注入的对账可调用对象返回的对象。

    Returns:
        如果报告不安全/模糊则为 ``True``（中止tick）。
    """
    if report is None:
        return True
    # 正向安全属性：存在且为真意味着安全。
    for safe_attr in ("safe_to_trade", "is_safe", "safe", "ok", "clean"):
        if hasattr(report, safe_attr):
            return not bool(getattr(report, safe_attr))
    # 负向属性：存在且为真意味着不安全。
    for unsafe_attr in ("unsafe", "ambiguous", "has_discrepancies", "discrepancies"):
        if hasattr(report, unsafe_attr):
            return bool(getattr(report, unsafe_attr))
    # 无法识别的报告形状无法证明安全。
    return True


def _parse_expiry(raw: str) -> datetime | None:
    """将ISO-8601 UTC ``expires_at`` 字符串解析为时区感知的 ``datetime``。

    授权令提交路径写入的过期时间带有尾随 ``Z``（例如
    ``2026-06-28T00:00:00Z``）；:func:`datetime.fromisoformat` 在
    Python 3.11之前不接受 ``Z``，因此先将其规范化为 ``+00:00``。
    朴素结果假定为UTC。当值无法解析时返回 ``None``，以便调用方可以
    故障闭合。

    Args:
        raw: ``ConsentMeta.expires_at`` 的值。

    Returns:
        时区感知的UTC ``datetime``，或无法解析时为 ``None``。
    """
    if not isinstance(raw, str) or not raw.strip():
        return None
    normalized = raw.strip()
    if normalized.endswith(("Z", "z")):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _mandate_is_expired(mandate: Mandate, now: datetime) -> bool:
    """返回 ``mandate`` 在 ``now`` 时刻是否已达到/超过过期时间（故障闭合）。

    无法解析的 ``expires_at`` 被视为已过期：带有格式错误过期时间的
    实盘授权令绝不能继续交易（镜像 ``order_guard._is_expired``）。

    Args:
        mandate: 已加载的授权令。
        now: 注入的当前UTC时间。

    Returns:
        如果授权令已死则为 ``True``。
    """
    expires = _parse_expiry(mandate.consent.expires_at)
    if expires is None:
        return True
    return now >= expires


def _pin_mandate_prompt(broker: str, mandate: Mandate, now: datetime) -> str:
    """构建内联钉入完整授权令的自主回合提示。

    授权令文本直接嵌入本运行器拥有的提示中，因此能经受 ``loop.py``
    上下文压缩——受保护的 ``context.py`` 未被触碰。提示明确陈述了
    有界自主契约：代理在这些限制*之内*自由交易，任何超出限制的动作
    必须推迟（绝不违反）；执行门控是硬性后盾。

    Args:
        broker: 运行器驱动的券商键。
        mandate: 活跃的、未过期的授权令。
        now: 注入的当前UTC时间（戳入提示供LLM使用）。

    Returns:
        完整的自主回合用户提示。
    """
    caps = mandate.hard_caps
    universe = mandate.universe
    instruments = ", ".join(i.value for i in caps.allowed_instruments) or "(none)"
    asset_classes = ", ".join(a.value for a in universe.asset_classes) or "(none)"
    excluded = ", ".join(universe.exclude_symbols) or "(none)"
    return (
        "You are running an AUTONOMOUS live-trading tick under a bounded "
        "mandate. Trade freely INSIDE the limits below; you must NEVER place an "
        "order that would breach any limit — defer instead. The enforcement "
        "gate and kill switch are hard backstops outside your control.\n\n"
        f"Broker: {broker}\n"
        f"Tick time (UTC): {now.isoformat(timespec='seconds')}\n"
        f"Mandate expires (UTC): {mandate.consent.expires_at}\n\n"
        "=== HARD CAPS (vibe-enforced; broker funding is the absolute ceiling) ===\n"
        f"- Account funding (USD): {caps.account_funding_usd}\n"
        f"- Max single-order notional (USD): {caps.max_order_notional_usd}\n"
        f"- Max total exposure (USD): {caps.max_total_exposure_usd}\n"
        f"- Max gross leverage: {caps.max_leverage}\n"
        f"- Allowed instruments: {instruments}\n"
        f"- Max trades per UTC day: {caps.max_trades_per_day}\n\n"
        "=== DISCOVERY UNIVERSE (pick symbols within these structural filters) ===\n"
        f"- Asset classes: {asset_classes}\n"
        f"- Min market cap (USD): {universe.min_market_cap_usd}\n"
        f"- Min avg daily volume (USD): {universe.min_avg_daily_volume_usd}\n"
        f"- Excluded symbols (hard denylist): {excluded}\n\n"
        "Assess the current opportunity set, then act within the mandate. If no "
        "action is warranted this tick, hold and explain why."
    )


@dataclass(frozen=True)
class TickResult:
    """一次 :meth:`LiveRunner.run_once` tick的不可变结果。

    Attributes:
        outcome: ``TICK_*`` 码之一。
        broker: tick运行的券商。
        reason: 人类可读的详情（不适用时为空）。
        agent_result: 当tick到达调用步骤时来自代理调用方的原始结果字典，
            否则为 ``None``。
        audit_id: 为此tick写入的审计记录id，有则返回，否则为 ``None``。
    """

    outcome: str
    broker: str
    reason: str = ""
    agent_result: Mapping[str, Any] | None = None
    audit_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """返回此tick结果的普通JSON可序列化视图。"""
        return {
            "outcome": self.outcome,
            "broker": self.broker,
            "reason": self.reason,
            "agent_result": dict(self.agent_result) if self.agent_result else None,
            "audit_id": self.audit_id,
        }


class LiveRunner:
    """一个实盘券商通道的持久化自主运行器（§7.5 #2, #7）。

    运行器拥有每个tick的执行顺序和调度循环。每个外部依赖都是注入的，
    因此该类无需实盘代理或券商即可完全进行单元测试。

    Attributes:
        broker: 此运行器驱动的券商键（例如 ``"robinhood"``）。
    """

    def __init__(
        self,
        broker: str,
        *,
        agent_caller: AgentCaller,
        reconcile_fn: ReconcileFn,
        read_positions: ReadCallable,
        read_balance: ReadCallable,
        read_open_orders: ReadCallable,
        scheduler: _Scheduler | None = None,
        clock: ClockFn = _default_clock,
        load_mandate_fn: Callable[[str], Mandate | None] = load_mandate,
        write_audit_fn: Callable[[LiveActionEvent], Mapping[str, Any]] = write_live_action,
        halt_flag_fn: Callable[[str | None], bool] = halt_flag_set,
        trip_halt_fn: Callable[..., Any] = trip_halt,
        report_unsafe_fn: Callable[[Any], bool] = _report_is_unsafe,
        submit_fn: SubmitCallable | None = None,
        flatten_fn: FlattenFn = flatten_and_cancel,
        heartbeat_fn: HeartbeatFn = write_heartbeat,
        job_store: JobStore | None = None,
        triggers: list[Trigger] | None = None,
        market_watch_ms: int = _DEFAULT_MARKET_WATCH_MS,
        session_id: str = "",
    ) -> None:
        """初始化运行器。

        Args:
            broker: 此运行器驱动的券商键。
            agent_caller: 绑定到公共 ``SessionService`` 入口的异步
                ``(session_id, prompt) -> result`` 调用方。运行器从不触碰
                代理循环内部。
            reconcile_fn: R4 ``reconcile(broker, read_positions, read_balance,
                read_open_orders) -> ReconcileReport``。
            read_positions: 当前持仓的券商READ可调用对象。
            read_balance: 账户余额的券商READ可调用对象。
            read_open_orders: 挂单的券商READ可调用对象。
            scheduler: :meth:`run_loop` 使用的R1调度器。当仅使用
                :meth:`run_once` 时可为 ``None``。
            clock: 可注入的UTC时钟，用于确定性过期测试。
            load_mandate_fn: 可注入的授权令加载器（默认为受保护的只读存储加载器）。
            write_audit_fn: 可注入的审计写入器。
            halt_flag_fn: 可注入的停止标志检查。
            trip_halt_fn: 可注入的停止触发器（用于主动过期）。
            report_unsafe_fn: 判断对账报告是否不安全/模糊的谓词
                （默认为防御性鸭子类型检查）。
            submit_fn: 仅由抢占式停止扫描使用的券商WRITE可调用对象（下单/撤单）。
                ``None``（默认）表示未接入写入面，因此停止触发时无法撤单/平仓——
                协作门控仍会阻止未来订单。实际工厂将券商的 ``place_order`` /
                ``cancel_order`` 工具绑定在此。
            flatten_fn: 抢占式扫描动作（默认为
                :func:`src.live.runtime.flatten.flatten_and_cancel`）。可注入，
                以便测试可以断言在触发时它恰好触发一次。
            heartbeat_fn: 存活写入器（默认为
                :func:`src.live.runtime.liveness.write_heartbeat`）。每个tick和
                每次循环迭代时调用，以 :attr:`runner_id` 为键。
            job_store: 在 :meth:`run_loop` 启动时加载的持久化作业存储（R1），
                用于通过重计算恢复。``None``（默认）在 :meth:`run_loop` 内部
                惰性构造默认存储。
            triggers: 当未向 :meth:`run_loop` 传递显式 ``jobs`` 时，
                运行器从中调度tick的监控触发器（R3）。``None`` 表示无触发器派生
                的作业（调用方可直接传递作业）。
            market_watch_ms: MARKET触发器唤醒运行器的轮询节奏（毫秒）；
                tick在每次唤醒时重新检查市场状态+授权令。运维旋钮（默认60秒），
                而非安全限制——非正值回退到默认值。
            session_id: 传递给代理调用方+审计记录的会话id。
        """
        self.broker = broker
        self._agent_caller = agent_caller
        self._reconcile_fn = reconcile_fn
        self._read_positions = read_positions
        self._read_balance = read_balance
        self._read_open_orders = read_open_orders
        self._scheduler = scheduler
        self._clock = clock
        self._load_mandate = load_mandate_fn
        self._write_audit = write_audit_fn
        self._halt_flag = halt_flag_fn
        self._trip_halt = trip_halt_fn
        self._report_unsafe = report_unsafe_fn
        self._submit_fn = submit_fn
        self._flatten_fn = flatten_fn
        self._heartbeat = heartbeat_fn
        self._job_store = job_store
        self._triggers = list(triggers or [])
        self._market_watch_ms = market_watch_ms if market_watch_ms > 0 else _DEFAULT_MARKET_WATCH_MS
        self._session_id = session_id or f"live-{broker}"
        #: 抢占式扫描触发后设置一次，使已触发的通道永远不会在连续tick中
        #: 平仓两次（不重试，SPEC §8.5）。
        self._flatten_fired = False

    @property
    def runner_id(self) -> str:
        """返回此运行器的存活/心跳键。

        与API服务器的 ``_runner_liveness_state`` 和CLI ``live status`` 路径
        对齐，两者都按裸券商键读取存活状态。保持心跳键一致是使运行中的
        运行器显示为*存活*而非永远死亡的关键。

        Returns:
            券商键（状态路径期望的运行器id）。
        """
        return self.broker

    async def run_once(self) -> dict[str, Any]:
        """按固定顺序运行一个故障闭合tick；返回结果字典。

        执行顺序（每步在失败时短路tick）：

        1. **停止** — 如果紧急停止开关已触发，中止、审计、返回。
        2. **授权令 + 主动过期** — 加载授权令；如果缺失或已过
           ``expires_at``，触发停止+清除权限+审计，并在任何代理调用之前
           返回。死授权令永远不会到达步骤5。
        3. **对账** — 通过注入的READ可调用对象拉取券商真实状态；
           不安全/模糊的报告中止tick（不自动重发，§8发现5）。
        4. **钉入 + 调用** — 构建内联完整授权令的自主回合提示，
           通过公共调用方调用代理。
        5. **审计** — 记录tick结果。

        Returns:
            JSON可序列化的tick结果（参见 :meth:`TickResult.to_dict`）。
        """
        now = self._clock()
        self._write_heartbeat(now)

        if self._halt_flag(self.broker):
            return self._halted_result()

        mandate = self._load_mandate(self.broker)
        if mandate is None:
            return self._no_mandate_result()
        if _mandate_is_expired(mandate, now):
            return self._expired_result()

        reconcile_outcome = self._run_reconcile()
        if reconcile_outcome is not None:
            return reconcile_outcome

        return await self._invoke_and_audit(mandate, now)

    def _run_reconcile(self) -> dict[str, Any] | None:
        """交易前对账券商真实状态；不安全/出错时中止。

        Returns:
            当tick必须中止时返回tick结果字典（不安全状态或对账失败——
            故障闭合），当可以安全进行代理调用时返回 ``None``。
        """
        try:
            report = self._reconcile_fn(
                self.broker,
                self._read_positions,
                self._read_balance,
                self._read_open_orders,
            )
        except Exception as exc:  # 对账失败是故障闭合：不交易。
            logger.warning("live reconcile failed for %s: %s", self.broker, exc)
            audit_id = self._audit(
                kind="breach",
                outcome="blocked",
                intent="reconcile failed — tick aborted (fail-closed)",
                error=str(exc),
            )
            return TickResult(
                outcome=TICK_RECONCILE_ERROR,
                broker=self.broker,
                reason="reconcile raised; tick aborted",
                audit_id=audit_id,
            ).to_dict()

        if self._report_unsafe(report):
            logger.warning("live reconcile unsafe for %s — aborting tick", self.broker)
            audit_id = self._audit(
                kind="breach",
                outcome="blocked",
                intent="reconcile flagged unsafe/ambiguous — no auto-resend",
            )
            return TickResult(
                outcome=TICK_RECONCILE_UNSAFE,
                broker=self.broker,
                reason="reconcile flagged unsafe/ambiguous broker state",
                audit_id=audit_id,
            ).to_dict()
        return None

    async def _invoke_and_audit(self, mandate: Mandate, now: datetime) -> dict[str, Any]:
        """用钉入的授权令调用代理，然后审计结果。

        Args:
            mandate: 要内联钉入的活跃、未过期授权令。
            now: 注入的tick时间。

        Returns:
            tick结果字典。
        """
        prompt = _pin_mandate_prompt(self.broker, mandate, now)
        try:
            result = await self._agent_caller(self._session_id, prompt)
        except Exception as exc:
            logger.exception("live agent invocation failed for %s", self.broker)
            audit_id = self._audit(
                kind="breach",
                outcome="error",
                intent="autonomous tick — agent invocation error",
                error=str(exc),
            )
            return TickResult(
                outcome=TICK_ERROR,
                broker=self.broker,
                reason=str(exc),
                audit_id=audit_id,
            ).to_dict()

        audit_id = self._audit(
            kind="order_placed",
            outcome="accepted",
            intent="autonomous tick completed",
        )
        return TickResult(
            outcome=TICK_INVOKED,
            broker=self.broker,
            agent_result=result,
            audit_id=audit_id,
        ).to_dict()

    def _write_heartbeat(self, now: datetime) -> None:
        """为此tick记录存活心跳（尽力而为）。

        心跳写入失败绝不能中止tick（交易决策远比存活信号重要），
        因此错误被记录并吞没——遗漏的心跳只会使运行器*看起来*过时，
        由收割器安全处理。

        Args:
            now: tick的UTC时间，转换为epoch毫秒用于心跳。
        """
        try:
            self._heartbeat(self.runner_id, now_ms=int(now.timestamp() * 1000))
        except Exception:  # noqa: BLE001 — 存活写入绝不能中断交易
            logger.warning("failed to write heartbeat for %s", self.runner_id, exc_info=True)

    def _halted_result(self) -> dict[str, Any]:
        """触发一次抢占式扫描，审计，并返回已停止tick的结果。

        这闭合了漏洞#1（SPEC §7.5 #6）：触发的停止不再仅仅是协作式的
        （拒绝下一个订单）。运行器通过注入的券商提交可调用对象取消每个
        挂单，并根据授权令的平仓标志平掉持仓。扫描在每个运行器生命周期中
        最多运行一次（``_flatten_fired`` 锁存）：持续tick的已停止通道
        绝不能重新提交平仓（不重试，SPEC §8.5）。如果未接入券商写入面
        （``submit_fn is None``），则跳过扫描，仅由协作门控阻止未来订单。
        """
        self._run_preemptive_sweep()
        audit_id = self._audit(
            kind="halt_tripped",
            outcome="blocked",
            intent="tick aborted — kill switch tripped",
        )
        return TickResult(
            outcome=TICK_HALTED,
            broker=self.broker,
            reason="kill switch tripped",
            audit_id=audit_id,
        ).to_dict()

    def _run_preemptive_sweep(self) -> None:
        """取消挂单 + （根据授权令）平仓持仓，恰好执行一次。

        在运行器观察到HALT触发的瞬间调用。通过 ``_flatten_fired`` 锁存
        在跨tick间保持幂等，因此不重试规则（SPEC §8.5）即使在已停止的
        运行器持续唤醒时也成立。扫描失败会被审计但不重试——平仓/撤单的
        副作用不是幂等的。
        """
        if self._flatten_fired or self._submit_fn is None:
            return
        self._flatten_fired = True
        try:
            self._flatten_fn(
                self.broker,
                self._submit_fn,
                self._read_positions,
                self._read_open_orders,
            )
        except Exception as exc:  # noqa: BLE001 — 通过审计呈现，绝不重试
            logger.exception("preemptive flatten failed for %s", self.broker)
            self._audit(
                kind="breach",
                outcome="error",
                intent="preemptive halt sweep failed — not retried (no-retry §8.5)",
                error=str(exc),
            )

    def _no_mandate_result(self) -> dict[str, Any]:
        """审计 + 返回无有效授权令时的结果。"""
        audit_id = self._audit(
            kind="order_rejected",
            outcome="blocked",
            intent="tick aborted — no valid mandate on file",
        )
        return TickResult(
            outcome=TICK_NO_MANDATE,
            broker=self.broker,
            reason="no valid mandate",
            audit_id=audit_id,
        ).to_dict()

    def _expired_result(self) -> dict[str, Any]:
        """触发停止，清除权限，审计，并在主动过期时返回。

        这是§7.5组件7的主动路径：过期在tick中被处理，而非推迟到
        下一次下单尝试，因此死授权令永远不会到达代理调用。紧急停止开关
        被触发（按券商），因此此通道的所有进行中实盘权限被立即切断。
        """
        try:
            self._trip_halt(
                _RUNNER_TRIP_SOURCE,
                "mandate expired — proactive runner stop",
                broker=self.broker,
            )
        except Exception:  # 触发失败绝不能吞没过期结果。
            logger.exception("failed to trip halt on expiry for %s", self.broker)
        audit_id = self._audit(
            kind="halt_tripped",
            outcome="blocked",
            intent="mandate expired — proactive stop, authority revoked",
        )
        return TickResult(
            outcome=TICK_EXPIRED,
            broker=self.broker,
            reason="mandate expired — proactive stop",
            audit_id=audit_id,
        ).to_dict()

    def _audit(
        self,
        *,
        kind: str,
        outcome: str,
        intent: str,
        error: str | None = None,
    ) -> str | None:
        """为tick结果写入一条实盘操作审计记录。

        审计失败被吞没（仅记录日志），因此账本问题绝不能使*阻塞*的
        tick结果看起来像是已继续执行。

        Args:
            kind: :class:`~src.live.audit.LiveActionKind`。
            outcome: :class:`~src.live.audit.LiveActionOutcome`。
            intent: 规范化的人类可读意图字符串。
            error: 可选的错误描述。

        Returns:
            已写入记录的 ``audit_id``，或写入失败时为 ``None``。
        """
        event = LiveActionEvent(
            kind=kind,  # type: ignore[arg-type]
            session_id=self._session_id,
            outcome=outcome,  # type: ignore[arg-type]
            server=self.broker,
            intent_normalized=intent,
            error=error,
        )
        try:
            record = self._write_audit(event)
        except Exception:
            logger.exception("failed to write live-action audit for %s", self.broker)
            return None
        return record.get("audit_id") if isinstance(record, Mapping) else event.audit_id

    def run_loop(self, jobs: list[_Job] | None = None) -> None:
        """启动调度器并注册tick作业（通过重计算恢复）。

        每次（重新）启动时从持久化输入重新计算——重新加载授权令并注册
        监控节奏作业——而非恢复中途任务检查点（§7.5："重启时通过重计算恢复
        ……而非中途任务检查点"）。当授权令缺失或已过期时，循环不启动：
        没有需要调度的内容，死授权令绝不能唤醒运行器。

        调度器（R1）和触发器（R3）拥有壁钟触发；此方法仅连接作业并启动
        调度器。调度器预期在每个触发的作业上调用 :meth:`run_once`。

        Args:
            jobs: 要注册的监控节奏作业（R1 :class:`Job` 实例）。当
                ``None`` 时，运行器从持久化输入重新计算作业：首先从持久化
                作业存储中加载任何已持久化的作业（恢复），否则从注入的
                触发器（R3）合成作业。只有当两者都没有时，调度器才以空集启动。

        Raises:
            RuntimeError: 如果未注入调度器。
        """
        if self._scheduler is None:
            raise RuntimeError("run_loop requires an injected scheduler")

        now = self._clock()
        mandate = self._load_mandate(self.broker)
        if mandate is None:
            logger.warning("live runner not starting for %s: no mandate", self.broker)
            return
        if _mandate_is_expired(mandate, now):
            logger.warning("live runner not starting for %s: mandate expired", self.broker)
            self._expired_result()
            return

        resolved_jobs = self._resolve_jobs(jobs, now)
        for job in resolved_jobs:
            self._scheduler.add_job(job)
        self._scheduler.start()
        logger.info(
            "live runner started for %s with %d job(s)", self.broker, len(resolved_jobs)
        )

    def _resolve_jobs(self, jobs: list[_Job] | None, now: datetime) -> list[Job]:
        """在（重新）启动时重新计算监控节奏作业（通过重计算恢复）。

        优先级：显式 ``jobs`` 参数优先（测试/调用方注入）；否则从作业存储
        重新加载持久化作业（重启恢复相同节奏）；否则从注入的触发器（R3）
        合成作业并持久化，以便下次重启恢复。没有中途任务检查点——
        只有从持久化输入重新计算的调度。

        Args:
            jobs: 要使用的显式作业，或 ``None`` 以重新计算。
            now: 当前UTC时间（锚定合成作业的首次触发）。

        Returns:
            要向调度器注册的 :class:`Job` 列表。
        """
        if jobs is not None:
            return list(jobs)

        store = self._job_store or JobStore()
        try:
            persisted = store.load()
        except Exception:  # noqa: BLE001 — 损坏的存储绝不能卡住启动
            logger.exception("job store load failed for %s; recomputing", self.broker)
            persisted = []
        if persisted:
            return persisted

        synthesized = self._jobs_from_triggers(now)
        if synthesized:
            try:
                store.save(synthesized)
            except Exception:  # noqa: BLE001 — 启动时持久化是尽力而为
                logger.exception("job store save failed for %s", self.broker)
        return synthesized

    def _jobs_from_triggers(self, now: datetime) -> list[Job]:
        """将注入的触发器（R3）转换为可调度的监控作业（R1）。

        INTERVAL触发器映射到按自身节奏的 ``interval:<ms>`` 作业；
        MARKET触发器映射到默认监控节奏间隔作业（tick本身重新检查
        市场状态+授权令）；EVENT触发器在此跳过，因为它们由
        带外事件源触发，而非壁钟。

        Args:
            now: 当前UTC时间，用于锚定首次触发。

        Returns:
            每个可调度触发器对应一个 :class:`Job`。
        """
        now_ms = int(now.timestamp() * 1000)
        built: list[Job] = []
        for index, trigger in enumerate(self._triggers):
            kind = getattr(trigger, "kind", None)
            kind_value = getattr(kind, "value", kind)
            if kind_value == "interval":
                interval_ms = int(trigger.interval_ms)
            elif kind_value == "market":
                interval_ms = self._market_watch_ms
            else:  # 事件触发器由带外源触发，不通过壁钟
                logger.info(
                    "skipping non-wall-clock trigger %s for %s", kind_value, self.broker
                )
                continue
            built.append(
                Job(
                    id=f"{self.broker}-{kind_value}-{index}",
                    next_run_at=now_ms + interval_ms,
                    schedule=f"interval:{interval_ms}",
                    payload={"broker": self.broker, "trigger": kind_value},
                )
            )
        return built

    def stop_loop(self) -> None:
        """停止已注入的调度器（幂等）。"""
        if self._scheduler is not None:
            self._scheduler.stop()
