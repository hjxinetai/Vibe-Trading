"""回测比较的基准代码解析和获取。

提供轻量级、零依赖的方式，根据一组策略代码
和数据源获取基准参考数据。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pandas as pd

from backtest.loaders.yfinance_loader import DataLoader as YfinanceLoader


# -------------------------------------------------------------------
# 基准映射：市场类型 → 默认代码
# -------------------------------------------------------------------

MARKET_BENCHMARKS: dict[str, Optional[str]] = {
    "us_equity":  "SPY",
    "hk_equity":  "HK.03100",   # 恒生中国企业 ETF
    "a_share":    "000300.SH",  # 沪深300（中国 A 股核心指数）
    "crypto":     "BTC-USDT",
    "futures":    "ES.CME",      # E-mini 标普500 期货
    "forex":      None,         # 无通用基准
}


@dataclass
class BenchmarkResult:
    ticker:     str
    ret_series: pd.Series       # 每 bar 收益率，index = 时间戳
    total_ret: float          # 期间总收益率


def resolve_benchmark(
    strategy_codes: list[str],
    source:       str,
    start_date:   str,
    end_date:     str,
    interval:     str = "1D",
    explicit:     Optional[str] = None,
) -> Optional[BenchmarkResult]:
    """解析适当的基准代码并获取其收益率序列。

    Args:
        strategy_codes: 正在回测的品种（用于市场推断）。
        source:         数据源名称（tushare / yfinance / okx / akshare / ccxt）。
        start_date:     回测开始日期。
        end_date:       回测结束日期。
        interval:       bar 周期（1m / 5m / 15m / 30m / 1H / 4H / 1D）。
        explicit:       覆盖代码（如通过配置传入 "SPY"）。

    Returns:
        包含收益率序列和总收益的 BenchmarkResult，如果无适用
        基准（外汇或获取失败）则返回 None。
    """
    ticker = _resolve_ticker(strategy_codes, source, explicit)
    if ticker is None:
        return None

    try:
        bench_df = _fetch_benchmark(ticker, start_date, end_date, interval)
    except Exception:
        return None

    if bench_df.empty or "close" not in bench_df.columns:
        return None

    close = bench_df["close"].dropna()
    if len(close) < 2:
        return None

    ret_series = close.pct_change().fillna(0.0)
    total_ret   = float((1 + ret_series).prod() - 1)

    return BenchmarkResult(ticker=ticker, ret_series=ret_series, total_ret=total_ret)


# -------------------------------------------------------------------
# 内部辅助函数
# -------------------------------------------------------------------

def _resolve_ticker(
    codes:     list[str],
    source:    str,
    explicit:  Optional[str],
) -> Optional[str]:
    """选择要使用的基准代码。"""

    if explicit:
        return explicit

    # 从 source + 第一个代码模式推断市场
    market = _infer_market(codes, source)
    ticker = MARKET_BENCHMARKS.get(market)

    # yfinance 是基准获取的通用回退
    # 但仅适用于 us_equity / hk_equity 市场类型
    if ticker and market not in {"us_equity", "hk_equity"}:
        # 仅在确实能获取时使用基准
        pass

    return ticker


def _infer_market(codes: list[str], source: str) -> str:
    """从品种模式和 source 粗略推断市场。"""
    if not codes:
        return "us_equity"

    first = codes[0].upper()

    if source in ("okx", "ccxt") or "-" in first or "/" in first:
        return "crypto"
    if first.endswith(".US"):
        return "us_equity"
    if first.endswith(".HK"):
        return "hk_equity"
    if source in ("tushare", "akshare"):
        if first.isdigit() and len(first) == 6:
            return "a_share"
        if first.startswith(("IF", "IC", "IH", "IM", "T", "TF")):
            return "futures"
        return "a_share"

    return "us_equity"


def _fetch_benchmark(
    ticker:    str,
    start_date: str,
    end_date:   str,
    interval:   str,
) -> pd.DataFrame:
    """通过 yfinance 获取基准 OHLCV 数据（单品种，无需认证）。"""
    loader = YfinanceLoader()
    result = loader.fetch([ticker], start_date, end_date, interval=interval)

    if isinstance(result, dict):
        df = result.get(ticker)
    elif isinstance(result, pd.DataFrame):
        df = result
    else:
        return pd.DataFrame()

    if df is None or (isinstance(df, pd.DataFrame) and df.empty):
        return pd.DataFrame()

    return df
