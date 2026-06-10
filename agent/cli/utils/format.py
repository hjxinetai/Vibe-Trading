"""CLI 表面的纯格式化辅助工具。

这些镜像了 Web 应用中使用的格式化约定（参见
``frontend/src/lib/format.ts``），使 CLI 中打印的时长与
聊天气泡中打印的时长一致：

* ``format_duration(ms_or_s)`` → ``"230ms" | "1.4s" | "4m 12s"``
* ``format_tokens(n)`` → ``"1.2k tokens" | "452 tokens"``
* ``abbreviate_num(n)`` → ``"$0.003" | "12.4M" | "452"``

所有函数都是纯函数，并容忍 ``None`` / 负数输入，因此调用方
可以直接传入原始计数值而无需预先验证。
"""

from __future__ import annotations

from typing import Union

Number = Union[int, float]


# ---------------------------------------------------------------------------
# 时长
# ---------------------------------------------------------------------------


def format_duration(value: Number | None, *, unit: str = "ms") -> str:
    """将时长渲染为简短的人类可读字符串。

    Args:
        value: 数值时长。默认以毫秒处理——这与代码库的其余部分
            一致（工具回调、``cli/_legacy.py`` 中的 ``elapsed_ms``、
            加载动画时钟）。如果已有秒数，传入 ``unit="s"``。
        unit: ``"ms"``（默认）或 ``"s"``。

    Returns:
        紧凑标签，例如 ``"230ms"``、``"1.4s"``、``"2m 05s"``。
        ``None`` 和负值渲染为 ``"—"``。
    """

    if value is None:
        return "—"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "—"
    if v < 0:
        return "—"

    if unit == "s":
        seconds = v
    elif unit == "ms":
        seconds = v / 1000.0
    else:
        raise ValueError(f"unit 必须为 'ms' 或 's'，收到 {unit!r}")

    if seconds < 1.0:
        return f"{int(round(seconds * 1000))}ms"
    if seconds < 60:
        # 1.4s, 12.0s — 保留一位小数以传达亚秒抖动
        return f"{seconds:.1f}s"
    minutes, rem = divmod(int(round(seconds)), 60)
    if minutes < 60:
        return f"{minutes}m {rem:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m"


# ---------------------------------------------------------------------------
# Token
# ---------------------------------------------------------------------------


def format_tokens(count: Number | None) -> str:
    """渲染带有千级后缀的 token 计数。

    Args:
        count: 整数型 token 计数。``None`` / 负数 → ``"0 tokens"``。

    Returns:
        例如 ``"452 tokens"``、``"1.2k tokens"``、``"3.4M tokens"``。
    """

    if count is None:
        return "0 tokens"
    try:
        n = int(count)
    except (TypeError, ValueError):
        return "0 tokens"
    if n <= 0:
        return "0 tokens"

    if n < 1_000:
        return f"{n} tokens"
    if n < 1_000_000:
        return f"{n / 1_000:.1f}k tokens"
    if n < 1_000_000_000:
        return f"{n / 1_000_000:.1f}M tokens"
    return f"{n / 1_000_000_000:.1f}B tokens"


# ---------------------------------------------------------------------------
# 通用缩写（美元 / 计数 / 大小）
# ---------------------------------------------------------------------------


def abbreviate_num(value: Number | None, *, currency: str | None = None) -> str:
    """使用量级后缀缩写数字。

    用于水平空间紧张的状态栏数字。``$1`` 以下的货币金额
    保留 3 位小数精度，使每次调用成本可读（例如 ``$0.003``）。

    Args:
        value: 要缩写的原始数字。``None`` → ``"—"``。
        currency: 可选的货币符号前缀（例如 ``"$"``）。设置后，
            小的小数值保留 3 位小数。

    Returns:
        缩写字符串。示例::

            abbreviate_num(452)          → "452"
            abbreviate_num(12_400)       → "12.4k"
            abbreviate_num(3_200_000)    → "3.2M"
            abbreviate_num(0.003, currency="$") → "$0.003"
            abbreviate_num(1.42,  currency="$") → "$1.42"
    """

    if value is None:
        return "—"
    try:
        n = float(value)
    except (TypeError, ValueError):
        return "—"

    prefix = currency or ""
    sign = "-" if n < 0 else ""
    n_abs = abs(n)

    if currency is not None and n_abs < 1.0:
        # 3 位小数传达每 token / 每次调用成本精度
        return f"{sign}{prefix}{n_abs:.3f}"

    if n_abs < 1_000:
        if currency is not None or not float(n_abs).is_integer():
            return f"{sign}{prefix}{n_abs:.2f}".rstrip("0").rstrip(".")
        return f"{sign}{prefix}{int(n_abs)}"

    for unit, divisor in (("k", 1_000), ("M", 1_000_000), ("B", 1_000_000_000), ("T", 1_000_000_000_000)):
        if n_abs < divisor * 1_000:
            return f"{sign}{prefix}{n_abs / divisor:.1f}{unit}"

    return f"{sign}{prefix}{n_abs:.1e}"


__all__ = ["format_duration", "format_tokens", "abbreviate_num"]
