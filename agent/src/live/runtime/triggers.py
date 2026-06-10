"""实盘运行时触发器——自主tick何时到期（SPEC §7.5 组件4）。

本模块在R1的壁钟调度器之上分层市场时段、间隔和事件触发器。nanobot
仅基于时间；交易额外需要市场时段感知（"美股市场现在开盘吗？"）
和事件驱动谓词（价格穿越、成交通知）。本模块拥有该层。

纯度契约（关键）：可测试的核心接收 ``now_ms``（epoch毫秒，UTC）
和任何市场/事件状态作为*参数*——它从不读取壁钟。这使得 :func:`due_now`
和 :func:`market_is_open` 在测试中具有确定性。唯一的时钟读取位于
轻量的 :func:`due_now_at` 便捷包装器中，它直接委托给纯核心。

冻结的公共契约（被R2盲导入）：

* :class:`Trigger` — 不可变触发器描述符。
* :func:`market_is_open` ``(market) -> bool`` — 给定市场现在是否开盘。
* :func:`due_now` ``(trigger, now_ms) -> bool`` — 触发器在 ``now_ms`` 是否到期。

仅使用标准库导入（``datetime`` / ``zoneinfo``）；无其他包依赖。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timezone
from enum import Enum
from typing import Callable, Mapping
from zoneinfo import ZoneInfo

# --------------------------------------------------------------------------- #
# 市场规格（模块级配置——不在函数内硬编码）。                                  #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class _MarketSpec:
    """一个市场的常规交易时段规格。

    Attributes:
        tz: 时段时间所表达的IANA时区。
        open_time: 本地开盘时间（含）。
        close_time: 本地收盘时间（不含——恰好在收盘钟响时的tick
            算作*已收盘*，符合交易所惯例）。
        weekdays: 允许的星期几，以 ``date.weekday()`` 值表示（周一==0）。
            空 == 每天（24/7市场如加密货币）。
        always_open: 24/7市场的短路标志；为 ``True`` 时跳过时间/
            星期/假日检查。
        holidays: 全天市场休市（不建模半天）。这是一个刻意小的
            静态集合——参见模块文档字符串的限制说明。
    """

    tz: str
    open_time: time
    close_time: time
    weekdays: frozenset[int] = frozenset()
    always_open: bool = False
    holidays: frozenset[date] = field(default_factory=frozenset)


# 美股市场假日。限制：这是手工维护的静态集合（无半天提前收盘，
# 无滚动计算）。覆盖当前和下一个日历年；按需扩展。
# 需要数十年覆盖的生产部署应在此规格后替换为
# `pandas_market_calendars`。
_US_EQUITY_HOLIDAYS: frozenset[date] = frozenset(
    {
        # 2026
        date(2026, 1, 1),  # 元旦
        date(2026, 1, 19),  # 马丁·路德·金纪念日
        date(2026, 2, 16),  # 华盛顿诞辰
        date(2026, 4, 3),  # 耶稣受难日
        date(2026, 5, 25),  # 阵亡将士纪念日
        date(2026, 6, 19),  # 六月节
        date(2026, 7, 3),  # 独立日（补休）
        date(2026, 9, 7),  # 劳动节
        date(2026, 11, 26),  # 感恩节
        date(2026, 12, 25),  # 圣诞节
        # 2027
        date(2027, 1, 1),  # 元旦
        date(2027, 1, 18),  # 马丁·路德·金纪念日
        date(2027, 2, 15),  # 华盛顿诞辰
        date(2027, 3, 26),  # 耶稣受难日
        date(2027, 5, 31),  # 阵亡将士纪念日
        date(2027, 6, 18),  # 六月节（补休）
        date(2027, 7, 5),  # 独立日（补休）
        date(2027, 9, 6),  # 劳动节
        date(2027, 11, 25),  # 感恩节
        date(2027, 12, 24),  # 圣诞节（补休）
    }
)

_WEEKDAYS_MON_FRI = frozenset({0, 1, 2, 3, 4})

# 市场注册表。键与运行器使用的AssetClass风格标识符匹配
# （例如 "us_equity"、"crypto"）。在此添加市场，不要在函数内硬编码。
MARKET_SPECS: Mapping[str, _MarketSpec] = {
    "us_equity": _MarketSpec(
        tz="America/New_York",
        open_time=time(9, 30),
        close_time=time(16, 0),
        weekdays=_WEEKDAYS_MON_FRI,
        holidays=_US_EQUITY_HOLIDAYS,
    ),
    "crypto": _MarketSpec(
        tz="UTC",
        open_time=time(0, 0),
        close_time=time(0, 0),
        always_open=True,
    ),
}


# --------------------------------------------------------------------------- #
# 触发器模型                                                                   #
# --------------------------------------------------------------------------- #


class TriggerKind(str, Enum):
    """在壁钟调度器之上分层的三个触发器家族。"""

    INTERVAL = "interval"
    MARKET = "market"
    EVENT = "event"


@dataclass(frozen=True)
class Trigger:
    """自主tick何时触发的不可变描述符。

    单个数据类覆盖所有三个家族；活动字段取决于 ``kind``。
    它是冻结的，因此授权令可以钉入一次，运行器永远不会在运行中修改它。

    Attributes:
        kind: 此触发器属于哪个家族。
        interval_ms: 仅INTERVAL——每隔这么多毫秒触发一次，从
            ``epoch_ms`` 开始计数。间隔触发器必须 > 0。
        epoch_ms: 仅INTERVAL——节奏测量的相位锚点（epoch毫秒）。
            默认为0（UNIX纪元），因此调度在重启间保持稳定。
        market: 仅MARKET——:data:`MARKET_SPECS` 中的键
            （例如 ``"us_equity"``）。当该市场开盘时触发器"到期"。
        predicate: 仅EVENT——针对运行器/事件源提供的事件状态映射
            求值的纯可调用对象。当等待的条件（价格穿越、成交等）
            满足时返回 ``True``。触发器携带谓词；运行器携带数据。

    通过类方法辅助（:meth:`interval`、:meth:`market`、:meth:`event`）
    构造比原始构造器更方便。
    """

    kind: TriggerKind
    interval_ms: int = 0
    epoch_ms: int = 0
    market: str | None = None
    predicate: Callable[[Mapping[str, object]], bool] | None = None

    @classmethod
    def interval(cls, interval_ms: int, *, epoch_ms: int = 0) -> "Trigger":
        """构建每隔 ``interval_ms`` 毫秒触发的间隔触发器。

        Args:
            interval_ms: 节奏（毫秒）；必须严格为正。
            epoch_ms: 相位锚点（epoch毫秒，默认0 == UNIX纪元）。

        Returns:
            一个冻结的INTERVAL :class:`Trigger`。

        Raises:
            ValueError: 如果 ``interval_ms`` 不严格为正。
        """
        if interval_ms <= 0:
            raise ValueError("interval_ms must be > 0")
        return cls(kind=TriggerKind.INTERVAL, interval_ms=interval_ms, epoch_ms=epoch_ms)

    @classmethod
    def market(cls, market: str) -> "Trigger":
        """为已知市场键构建市场时段触发器。

        Args:
            market: :data:`MARKET_SPECS` 中的键（例如 ``"us_equity"``）。

        Returns:
            一个冻结的MARKET :class:`Trigger`。

        Raises:
            ValueError: 如果 ``market`` 不是已注册的市场。
        """
        if market not in MARKET_SPECS:
            raise ValueError(f"unknown market: {market!r}")
        return cls(kind=TriggerKind.MARKET, market=market)

    @classmethod
    def event(cls, predicate: Callable[[Mapping[str, object]], bool]) -> "Trigger":
        """构建由纯谓词驱动的事件触发器。

        Args:
            predicate: 接收运行器提供的事件状态映射，当等待条件
                满足时返回 ``True`` 的可调用对象。

        Returns:
            一个冻结的EVENT :class:`Trigger`。
        """
        return cls(kind=TriggerKind.EVENT, predicate=predicate)


# --------------------------------------------------------------------------- #
# 纯核心                                                                       #
# --------------------------------------------------------------------------- #


def _ms_to_aware_dt(now_ms: int, tz: str) -> datetime:
    """将epoch毫秒转换为 ``tz`` 时区的时区感知datetime。

    Args:
        now_ms: epoch毫秒，UTC。
        tz: 目标IANA时区名称。

    Returns:
        本地化为 ``tz`` 的时区感知 :class:`datetime`。
    """
    utc_dt = datetime.fromtimestamp(now_ms / 1000.0, tz=timezone.utc)
    return utc_dt.astimezone(ZoneInfo(tz))


def market_is_open_at(market: str, now_ms: int) -> bool:
    """纯核心：``market`` 在 ``now_ms`` 时刻是否开盘。

    确定性——不读取时钟。24/7市场（``always_open``）始终开盘。
    时段市场仅在允许的星期几、假日集之外且在本地时间
    ``[open_time, close_time)`` 范围内开盘。

    Args:
        market: :data:`MARKET_SPECS` 中的键。
        now_ms: epoch毫秒，UTC。

    Returns:
        如果市场在 ``now_ms`` 开盘则为 ``True``，否则为 ``False``。

    Raises:
        ValueError: 如果 ``market`` 不是已注册的市场（大声失败——
            未知市场绝不能被静默视为开盘）。
    """
    spec = MARKET_SPECS.get(market)
    if spec is None:
        raise ValueError(f"unknown market: {market!r}")
    if spec.always_open:
        return True

    local_dt = _ms_to_aware_dt(now_ms, spec.tz)
    if spec.weekdays and local_dt.weekday() not in spec.weekdays:
        return False
    if local_dt.date() in spec.holidays:
        return False
    return spec.open_time <= local_dt.time() < spec.close_time


def due_now(trigger: Trigger, now_ms: int, *, event_state: Mapping[str, object] | None = None) -> bool:
    """纯核心：``trigger`` 在 ``now_ms`` 是否到期。

    确定性——不读取时钟；所有输入都是参数。

    * INTERVAL：当 ``(now_ms - epoch_ms)`` 落在 ``interval_ms`` 的
      精确倍数上时到期。调度器量化tick，因此调用方测试精确边界；
      这是运行器量化时钟产生的对齐方式。
    * MARKET：当触发器的市场在 ``now_ms`` 开盘时到期。
    * EVENT：当触发器的谓词对 ``event_state`` 返回真值时到期
      （运行器未提供时为空映射）。

    Args:
        trigger: 要评估的触发器。
        now_ms: epoch毫秒，UTC。
        event_state: EVENT触发器的事件源状态；其他类型忽略。

    Returns:
        如果触发器到期则为 ``True``，否则为 ``False``。

    Raises:
        ValueError: 如果触发器对其类型格式错误（例如EVENT触发器
            无谓词，或MARKET触发器无市场）。
    """
    if trigger.kind is TriggerKind.INTERVAL:
        if trigger.interval_ms <= 0:
            raise ValueError("interval trigger requires interval_ms > 0")
        elapsed = now_ms - trigger.epoch_ms
        return elapsed >= 0 and elapsed % trigger.interval_ms == 0

    if trigger.kind is TriggerKind.MARKET:
        if trigger.market is None:
            raise ValueError("market trigger requires a market")
        return market_is_open_at(trigger.market, now_ms)

    if trigger.kind is TriggerKind.EVENT:
        if trigger.predicate is None:
            raise ValueError("event trigger requires a predicate")
        return bool(trigger.predicate(event_state or {}))

    raise ValueError(f"unknown trigger kind: {trigger.kind!r}")


# --------------------------------------------------------------------------- #
# 时钟读取便捷包装器（委托给纯核心）                                           #
# --------------------------------------------------------------------------- #


def _now_ms() -> int:
    """当前壁钟时间的epoch毫秒数，UTC。

    Returns:
        当前时刻的epoch毫秒数。
    """
    return int(datetime.now(tz=timezone.utc).timestamp() * 1000)


def market_is_open(market: str) -> bool:
    """``market`` 现在是否开盘（壁钟）。

    纯 :func:`market_is_open_at` 的轻量便捷包装器；
    唯一的时钟读取发生在此处并立即委托。

    Args:
        market: :data:`MARKET_SPECS` 中的键。

    Returns:
        如果市场现在开盘则为 ``True``，否则为 ``False``。

    Raises:
        ValueError: 如果 ``market`` 不是已注册的市场。
    """
    return market_is_open_at(market, _now_ms())


def due_now_at(trigger: Trigger, *, event_state: Mapping[str, object] | None = None) -> bool:
    """``trigger`` 现在是否到期（壁钟）。

    纯 :func:`due_now` 的轻量便捷包装器；
    唯一的时钟读取发生在此处并立即委托。

    Args:
        trigger: 要评估的触发器。
        event_state: EVENT触发器的事件源状态。

    Returns:
        如果触发器现在到期则为 ``True``，否则为 ``False``。
    """
    return due_now(trigger, _now_ms(), event_state=event_state)
