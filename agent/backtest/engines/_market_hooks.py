"""提取的每 bar 市场钩子和品种分类辅助函数。

原始引擎（CryptoEngine、ForexEngine）和 CompositeEngine
调用相同的函数。零重复 — 单一数据源。

同时承载 ``runner.py`` 和 ``composite.py`` 共享的
品种 -> 市场检测辅助函数：``_MARKET_PATTERNS``、``_detect_market``、
``_is_china_futures``、``_detect_submarket``。将正则表保持在此处，
以避免截断重复路由 bug（裸 ``RB2410`` 因 composite.py
仅使用后缀检查而被路由到 GlobalFutures）再次发生。
"""

from __future__ import annotations

import re
from typing import Dict, List

import pandas as pd

from backtest.models import Position


# ── 品种 -> 市场分类（由 runner.py + composite.py 共享） ──

_MARKET_PATTERNS = [
    (re.compile(r"^\d{6}\.(SZ|SH|BJ)$", re.I), "a_share"),
    (re.compile(r"^(51|15|56)\d{4}\.(SZ|SH)$", re.I), "a_share"),
    (re.compile(r"^[A-Z]+\.US$", re.I), "us_equity"),
    (re.compile(r"^\d{3,5}\.HK$", re.I), "hk_equity"),
    (re.compile(r"^[A-Z]+-USDT$", re.I), "crypto"),
    (re.compile(r"^[A-Z]+/USDT$", re.I), "crypto"),
    # 中国期货：品种+交割月.交易所（如 IF2406.CFFEX, rb2410.SHFE）
    (re.compile(r"^[A-Za-z]{1,2}\d{3,4}\.(ZCE|DCE|SHFE|INE|CFFEX|GFEX)$", re.I), "futures"),
    # 全球期货：品种+月份代码（如 ESZ4, CLF25, GCM2025）
    (re.compile(r"^[A-Z]{2,4}[FGHJKMNQUVXZ]\d{1,2}$", re.I), "futures"),
    # 全球期货：品种+YYMM（如 CL2412, ES2503）
    (re.compile(r"^[A-Z]{2,4}\d{4}$", re.I), "futures"),
    # 全球期货：裸品种代码+交易所（如 ES.CME）
    (re.compile(r"^[A-Z]{2,4}\.(CME|CBOT|NYMEX|COMEX|ICE|EUREX)$", re.I), "futures"),
    # 外汇货币对：XXX/YYY 或 XXXXXX.FX
    (re.compile(r"^[A-Z]{3}/[A-Z]{3}$"), "forex"),
    (re.compile(r"^[A-Z]{6}\.FX$"), "forex"),
]

_CHINA_EXCHANGES = {"CFFEX", "SHFE", "DCE", "ZCE", "INE", "GFEX"}

# 已知的中国期货品种代码 — 当品种代码缺少交易所后缀时
# 用作启发式（如裸 ``RB2410``、``IF2406``）。没有此表，
# composite.py 会将此类裸代码错误路由到 GlobalFutures。
# 以小写存储；``_is_china_futures`` 在查找前将提取的品种
# 转为小写，因此调用者可以传入任何大小写（``RB2410`` 和
# ``rb2410`` 都能正确解析）。
_CN_FUTURES_PRODUCTS = {
    "if", "ic", "ih", "im", "t", "tf", "ts", "tl",
    "au", "ag", "cu", "al", "zn", "pb", "ni", "sn", "ss",
    "rb", "hc", "i", "j", "jm",
    "sc", "fu", "lu", "bu", "nr",
    "c", "cs", "m", "y", "a", "p", "jd", "lh",
    "cf", "sr", "ta", "ma", "ap", "rm", "oi",
    "pp", "l", "v", "eg", "eb", "pf", "sa", "fg", "ur",
    "si", "lc",
}


def _detect_market(code: str) -> str:
    """从品种格式推断市场类型。

    Args:
        code: 代码/品种字符串。

    Returns:
        市场类型（a_share/us_equity/hk_equity/crypto/futures/forex）；
        未知默认为 ``a_share``。
    """
    for pattern, market in _MARKET_PATTERNS:
        if pattern.match(code):
            return market
    return "a_share"


def _is_china_futures(code: str) -> bool:
    """检查期货代码是否属于中国交易所。

    识别两种形式：
      1. ``<品种><交割月>.<交易所>``，其中交易所为
         CFFEX/SHFE/DCE/ZCE/INE/GFEX 之一（如 ``IF2406.CFFEX``、``rb2410.SHFE``）。
      2. 裸 ``<品种><交割月>`` 无交易所后缀 — 与
         ``_CN_FUTURES_PRODUCTS`` 匹配（如 ``RB2410`` -> True）。

    Args:
        code: 品种字符串。

    Returns:
        如果看起来像中国期货合约则返回 True。
    """
    parts = code.upper().split(".")
    if len(parts) == 2:
        # 有交易所后缀 — 信任它。中国交易所 = True，其他
        # = False。没有此守卫，下面的品种代码启发式
        # 会将品种字母恰好与中国品种重名的全球期货
        # 误分类（如 ``M2412.CBOT`` — 美国豆粕）。
        return parts[1] in _CHINA_EXCHANGES
    # 裸代码（无交易所后缀）：回退到品种代码启发式。
    m = re.match(r"([A-Za-z]+)\d+", parts[0])
    if m:
        product = m.group(1).lower()
        if product in _CN_FUTURES_PRODUCTS:
            return True
    return False


def _detect_submarket(codes: List[str]) -> str:
    """从品种后缀检测美国 vs 香港。

    Args:
        codes: 品种代码。

    Returns:
        如果任何代码以 ``.HK`` 结尾则返回 ``"hk"``，否则返回 ``"us"``。
    """
    for code in codes:
        if code.upper().endswith(".HK"):
            return "hk"
    return "us"

# ── 加密货币：OKX 分层维持保证金表（简化） ──

_TIER_TABLE = [
    (100_000, 0.004),
    (500_000, 0.006),
    (1_000_000, 0.01),
    (5_000_000, 0.02),
    (10_000_000, 0.05),
    (float("inf"), 0.10),
]

FUNDING_HOURS = {0, 8, 16}


def _maintenance_rate(notional_usd: float) -> float:
    """查找分层维持保证金率。"""
    for tier_max, rate in _TIER_TABLE:
        if notional_usd <= tier_max:
            return rate
    return _TIER_TABLE[-1][1]


def calc_crypto_funding_fee(
    symbol: str,
    bar: pd.Series,
    timestamp: pd.Timestamp,
    positions: Dict[str, Position],
    funding_rate: float,
    applied_set: set,
    daily_done_set: set,
) -> float:
    """计算某个品种的加密货币资金费率。

    Args:
        symbol: 品种代码。
        bar: 当前 bar 数据。
        timestamp: bar 时间戳。
        positions: 共享仓位字典。
        funding_rate: 每次结算的固定费率。
        applied_set: (symbol, date, hour) 去重集合 — 会被修改。
        daily_done_set: (symbol, date) 去重集合 — 会被修改。

    Returns:
        费用金额（正 = 多头支付，负 = 多头收取）。
    """
    if not hasattr(timestamp, "date"):
        return 0.0

    current_date = timestamp.date()
    hour = timestamp.hour if hasattr(timestamp, "hour") else 0

    if hour in FUNDING_HOURS:
        key = (symbol, current_date, hour)
        if key in applied_set:
            return 0.0
        applied_set.add(key)
    else:
        day_key = (symbol, current_date)
        if day_key in daily_done_set:
            return 0.0
        daily_done_set.add(day_key)

    pos = positions.get(symbol)
    if pos is None:
        return 0.0

    mark_price = float(bar.get("close", pos.entry_price))
    notional = pos.size * mark_price
    return notional * funding_rate * pos.direction


def check_crypto_liquidation(
    symbol: str,
    bar: pd.Series,
    positions: Dict[str, Position],
) -> bool:
    """检查加密货币仓位是否应被强平。

    Args:
        symbol: 品种代码。
        bar: 当前 bar 数据。
        positions: 共享仓位字典。

    Returns:
        如果应触发强平则返回 True。
        不执行强平 — 由调用者处理。
    """
    pos = positions.get(symbol)
    if pos is None or pos.leverage <= 1.0:
        return False

    mark_price = float(bar.get("close", pos.entry_price))
    margin = pos.size * pos.entry_price / pos.leverage
    unrealized = pos.direction * pos.size * (mark_price - pos.entry_price)

    notional = pos.size * mark_price
    maint_rate = _maintenance_rate(notional)
    maint_margin = notional * maint_rate

    return (margin + unrealized) <= maint_margin


# ── 外汇：掉期表 ──

_SWAP_LONG: dict[str, float] = {
    "EUR/USD": -6.5, "GBP/USD": -3.0, "USD/JPY": 8.0, "USD/CHF": 4.0,
    "AUD/USD": -2.0, "USD/CAD": 2.0, "NZD/USD": -1.5,
}
_SWAP_SHORT: dict[str, float] = {
    "EUR/USD": 3.5, "GBP/USD": -1.0, "USD/JPY": -12.0, "USD/CHF": -8.0,
    "AUD/USD": -1.0, "USD/CAD": -5.0, "NZD/USD": -2.0,
}


def _normalize_symbol(symbol: str) -> str:
    """将外汇品种标准化为 'XXX/YYY' 格式。"""
    s = symbol.replace(".FX", "").replace(".", "").strip()
    if "/" in s:
        return s.upper()
    if len(s) == 6:
        return f"{s[:3]}/{s[3:]}".upper()
    return s.upper()


def calc_forex_swap(
    symbol: str,
    timestamp: pd.Timestamp,
    positions: Dict[str, Position],
    lot_size: float,
    last_swap_dates: dict,
) -> float:
    """计算某个品种的外汇掉期。

    Args:
        symbol: 外汇货币对。
        timestamp: bar 时间戳。
        positions: 共享仓位字典。
        lot_size: 标准手大小（如 100_000）。
        last_swap_dates: 每个品种的日期跟踪字典 — 会被修改。

    Returns:
        掉期金额（正 = 收入，负 = 支出）。
    """
    if not hasattr(timestamp, "date"):
        return 0.0

    current_date = timestamp.date()
    if last_swap_dates.get(symbol) == current_date:
        return 0.0
    last_swap_dates[symbol] = current_date

    pos = positions.get(symbol)
    if pos is None:
        return 0.0

    pair = _normalize_symbol(symbol)
    lots = pos.size / lot_size

    if pos.direction == 1:
        swap_per_lot = _SWAP_LONG.get(pair, -1.0)
    else:
        swap_per_lot = _SWAP_SHORT.get(pair, -1.0)

    # 周三 = 三倍掉期（覆盖周六+周日）
    multiplier = 3.0 if timestamp.weekday() == 2 else 1.0
    return lots * swap_per_lot * multiplier
