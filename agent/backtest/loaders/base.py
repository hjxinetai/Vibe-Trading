"""DataLoader 协议、共享异常与有界重试辅助工具。

重试/预算辅助工具是任何调用不稳定外部 API 的加载器的规范模式：
挂钟截止时间加上仅对声明的瞬态异常类应用的小幅退避策略。
新加载器应导入 :func:`check_budget` 和 :func:`retry_with_budget`，
而非重新实现该循环。
"""

from __future__ import annotations

import time
from typing import Callable, Protocol, TypeVar, runtime_checkable

import pandas as pd


class NoAvailableSourceError(Exception):
    """当给定市场没有可用数据源时抛出。"""


def validate_date_range(start_date: str, end_date: str) -> None:
    """验证 start_date <= end_date。

    Args:
        start_date: 起始日期字符串 (YYYY-MM-DD)。
        end_date: 结束日期字符串 (YYYY-MM-DD)。

    Raises:
        ValueError: 如果日期无效或起始日期大于结束日期。
    """
    try:
        start = pd.Timestamp(start_date)
        end = pd.Timestamp(end_date)
    except Exception as exc:
        raise ValueError(f"Invalid date format: start={start_date!r}, end={end_date!r}") from exc
    if start > end:
        raise ValueError(f"start_date ({start_date}) > end_date ({end_date})")


# ---------------------------------------------------------------------------
# 有界重试 / 预算辅助工具（由 ccxt_loader、okx 及任何未来调用不稳定
# 外部 API 的加载器共享）。
# ---------------------------------------------------------------------------

DEFAULT_BACKOFF: tuple[float, ...] = (0.5, 1.5, 4.0)
DEFAULT_MAX_RETRIES = 3


def check_budget(deadline: float, label: str, budget_s: float | None = None) -> None:
    """当单调时钟超过 ``deadline`` 时抛出 :class:`TimeoutError`。

    在分页获取的页面之间使用此函数，以便在挂钟预算耗尽时快速失败，
    而非继续处理更多请求。

    Args:
        deadline: 超过此 ``time.monotonic()`` 时刻即中止。
        label: 用于异常消息的自由格式标签
            （例如 ``"ccxt fetch for BTC/USDT"``）。
        budget_s: 原始预算秒数，存在时原样包含在消息中。
    """
    if time.monotonic() > deadline:
        suffix = f" exceeded {budget_s:.0f}s budget" if budget_s is not None else " exceeded budget"
        raise TimeoutError(f"{label}{suffix}")


_T = TypeVar("_T")


def retry_with_budget(
    fn: Callable[[], _T],
    *,
    transient: type[BaseException] | tuple[type[BaseException], ...],
    deadline: float,
    label: str,
    max_retries: int = DEFAULT_MAX_RETRIES,
    backoff: tuple[float, ...] = DEFAULT_BACKOFF,
) -> _T:
    """在声明的瞬态错误上以有界重试预算调用 ``fn``。

    在重试之间休眠 ``min(backoff[attempt], remaining_budget)``，
    因此较短的剩余预算永远不会花费完整的退避时间。最终的瞬态
    失败——无论是 ``max_retries`` 耗尽还是截止时间已过——都会
    被包装为 :class:`TimeoutError`，并将原始异常保留为 ``__cause__``。
    任何不在 ``transient`` 中的异常在首次出现时原样传播
    （我们不会重试调用者未选择加入的异常类）。

    Args:
        fn: 产生结果的无参数可调用对象。
        transient: 被视为瞬态且可重试的异常类。
        deadline: 超过此 ``time.monotonic()`` 时刻即中止重试。
        label: 用于 TimeoutError 消息的自由格式标签
            （例如 ``"OKX fetch for BTC-USDT"``）。
        max_retries: 首次调用后的额外尝试次数。总尝试次数
            = ``max_retries + 1``。
        backoff: 每次重试的休眠秒数。必须至少有
            ``max_retries`` 个条目。

    Returns:
        ``fn`` 的返回值。

    Raises:
        ValueError: ``backoff`` 短于 ``max_retries``。
        TimeoutError: 所有重试耗尽或截止时间已过。
        任何非瞬态异常: 从 ``fn`` 原样传播。
    """
    if len(backoff) < max_retries:
        raise ValueError(
            f"backoff has {len(backoff)} entries; need >= max_retries ({max_retries})"
        )
    for attempt in range(max_retries + 1):
        try:
            return fn()
        except transient as exc:
            remaining = deadline - time.monotonic()
            if attempt == max_retries or remaining <= 0:
                raise TimeoutError(
                    f"{label} failed after {attempt + 1} attempt(s): {exc}"
                ) from exc
            time.sleep(min(backoff[attempt], max(0.0, remaining)))
    raise AssertionError("不可达: 重试循环必须返回或抛出异常")  # pragma: no cover


@runtime_checkable
class DataLoaderProtocol(Protocol):
    """每个数据源加载器必须满足的接口。"""

    name: str
    markets: set[str]
    requires_auth: bool

    def is_available(self) -> bool:
        """检查此数据源是否可用（令牌存在、网络正常等）。"""
        ...

    def fetch(
        self,
        codes: list[str],
        start_date: str,
        end_date: str,
        *,
        interval: str = "1D",
        fields: list[str] | None = None,
    ) -> dict[str, pd.DataFrame]:
        """获取 OHLCV 数据。

        Returns:
            映射 ``{symbol: DataFrame(trade_date, open, high, low, close, volume)}``。
        """
        ...
