"""为 swarm 的 user_vars 中提及的符号预取市场数据。

为什么需要此模块
---------------
Swarm 工作器是 LLM。如果没有显式的基础数据锚定，它们会愉快地引用
训练数据中的价格——对于模型截止日期后有任何交易的资产来说，这些
价格从定义上就是错误的。修复只能是结构性的：在工作器开始推理之前
向其提供真实的近期价格，并告知它只能引用这些价格。

此模块的功能
------------
* 扫描 ``user_vars`` 中的每个值，查找与加载器已理解的数据源后缀
  符号格式匹配的标记（``NVDA.US``、``700.HK``、``600519.SH``、
  ``BTC-USDT`` 等）。
* 通过 ``backtest.loaders.registry.resolve_loader``（使用
  ``source="auto"``）获取每个检测到的符号最近
  ``DEFAULT_WINDOW_DAYS`` 天的 OHLCV 数据。失败（已退市代码、
  网络故障）按符号吞没，不会影响整个运行。
* 渲染一个紧凑的 markdown 块，可插入工作器提示。

此模块**不**做的事
------------------
* 不匹配裸代码（不带 ``.US`` 的 ``NVDA``）——太容易与常见英文
  单词产生误匹配。用户在所有已发布的预设中已提供带后缀的符号。
* 不在运行中刷新数据。该块是在后台运行开始时拍摄的一次性快照；
  长时间运行的 swarm 在许多分钟后会看到过时数据，但这仍然严格
  优于一年前的训练数据价格。
"""

from __future__ import annotations

import logging
import os
import re
from datetime import date, timedelta
from typing import Iterable

logger = logging.getLogger(__name__)


# 每个符号获取的 OHLCV K 线窗口。30 个日历日约等于 21 个美股
# 交易日——足以提供"近期"视角，又不会使工作器提示膨胀。
DEFAULT_WINDOW_DAYS = 30
DEFAULT_MAX_SYMBOLS = 8
MAX_SYMBOLS_ENV = "SWARM_GROUNDING_MAX_SYMBOLS"

# 在工作器提示中渲染的最近行数。完整窗口仍用于计算
# 最小/最大行；表格为可读性而截断。
PROMPT_TABLE_TAIL = 5

# 内置加载器理解的符号模式。锚定在单词边界上，以避免
# 较长文本的子串触发匹配。
_SYMBOL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b[A-Z]{1,5}\.US\b"),
    re.compile(r"\b\d{3,5}\.HK\b"),
    re.compile(r"\b\d{6}\.(?:SZ|SH|BJ)\b"),
    re.compile(r"\b[A-Z]{2,6}-USDT\b"),
)


def extract_symbols_from_user_vars(user_vars: dict[str, str]) -> list[str]:
    """返回 *user_vars* 中任何位置提及的符号去重列表。

    保持首次出现的顺序，使工作器提示在其他条件不变时是确定性的。
    """
    seen: dict[str, None] = {}  # 有序集合
    for value in user_vars.values():
        if not isinstance(value, str):
            continue
        for pattern in _SYMBOL_PATTERNS:
            for match in pattern.findall(value):
                seen.setdefault(match, None)
    return list(seen.keys())


def max_grounding_symbols() -> int:
    """返回配置的符号获取上限。"""
    raw = os.getenv(MAX_SYMBOLS_ENV, "").strip()
    if not raw:
        return DEFAULT_MAX_SYMBOLS
    try:
        value = int(raw)
    except ValueError:
        logger.warning(
            "grounding: invalid %s=%r, using default %d",
            MAX_SYMBOLS_ENV, raw, DEFAULT_MAX_SYMBOLS,
        )
        return DEFAULT_MAX_SYMBOLS
    return max(1, value)


def fetch_grounding_data(
    symbols: Iterable[str],
    *,
    window_days: int = DEFAULT_WINDOW_DAYS,
    today: date | None = None,
) -> dict[str, list[dict]]:
    """获取 *symbols* 的 OHLCV 数据，返回代码 -> K 线列表的映射。

    每根 K 线是一个包含 ``trade_date``（ISO 字符串）、``open``、
    ``high``、``low``、``close``、``volume`` 的普通字典。解析失败
    的符号会从结果中省略并记录警告。

    Args:
        symbols: 带后缀符号的可迭代对象（``NVDA.US`` 等）。
        window_days: 日历日回溯天数。默认为
            :data:`DEFAULT_WINDOW_DAYS`。
        today: 覆盖上界（主要用于测试）。默认为
            ``date.today()``。

    Returns:
        以*原始*符号字符串为键、K 线列表为值的字典。无符号解析
        成功时为空。
    """
    symbols_list = list(symbols)
    if not symbols_list:
        return {}

    end = today or date.today()
    start = end - timedelta(days=window_days)
    start_str = start.isoformat()
    end_str = end.isoformat()

    # 延迟导入，这样提取/格式化层的单元测试就不必为了导入
    # 而拖入 pandas 和加载器图。``resolve_loader`` 期望一个
    # *市场*键（``"us_equity"`` 等），而非原始代码；``_detect_market``
    # 是 ``runner.py`` 已经用于分派我们在此提取的相同格式的函数，
    # 因此复用它可保持路由与代码库其余部分一致。
    from backtest.loaders.registry import resolve_loader
    from backtest.runner import _detect_market

    out: dict[str, list[dict]] = {}
    for code in symbols_list:
        try:
            market = _detect_market(code)
            loader = resolve_loader(market)  # 已经是即用实例
            df_map = loader.fetch([code], start_str, end_str, interval="1D")
        except Exception as exc:  # pragma: no cover — 依赖网络
            logger.warning(
                "grounding: failed to fetch %s — %s", code, exc, exc_info=False
            )
            continue
        df = df_map.get(code)
        if df is None or df.empty:
            logger.info("grounding: no data returned for %s", code)
            continue
        rows: list[dict] = []
        for ts, row in df.iterrows():
            rows.append({
                "trade_date": getattr(ts, "isoformat", lambda: str(ts))(),
                "open": float(row.get("open", 0.0)),
                "high": float(row.get("high", 0.0)),
                "low": float(row.get("low", 0.0)),
                "close": float(row.get("close", 0.0)),
                "volume": float(row.get("volume", 0.0)),
            })
        if rows:
            out[code] = rows
    return out


def format_grounding_block(grounding: dict[str, list[dict]]) -> str:
    """将 *grounding* 渲染为可插入提示的 markdown 块。

    如果没有符号有数据则返回空字符串——调用者可将其作为假值
    守卫，使该部分完全省略而非渲染空标题。
    """
    if not grounding:
        return ""

    sections: list[str] = []
    for code, rows in grounding.items():
        if not rows:
            continue
        first_date = rows[0]["trade_date"][:10]
        last_date = rows[-1]["trade_date"][:10]
        closes = [row["close"] for row in rows]
        window_low = min(closes)
        window_high = max(closes)
        last_close = closes[-1]

        lines = [
            f"### {code}  (window {first_date} → {last_date})",
            "",
            "| Date | Close | Volume |",
            "| --- | ---: | ---: |",
        ]
        for row in rows[-PROMPT_TABLE_TAIL:]:
            lines.append(
                f"| {row['trade_date'][:10]} | {row['close']:.2f} "
                f"| {int(row['volume']):,} |"
            )
        lines.append("")
        lines.append(
            f"**Latest close:** {last_close:.2f} ({last_date})  "
            f"**Window range:** {window_low:.2f} – {window_high:.2f}"
        )
        sections.append("\n".join(lines))

    if not sections:
        return ""

    header = (
        "## Ground Truth — Recent Market Data\n\n"
        "**These are the authoritative current prices for this run.** Do NOT "
        "cite prices, valuations, multiples, or returns from your training "
        "data — markets have moved. If you need a price outside this window, "
        "call `get_market_data` for the relevant range. When you state a "
        "price, cite the date from this table."
    )
    return header + "\n\n" + "\n\n".join(sections)
