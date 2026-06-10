"""跨资产相关性矩阵计算。

计算可配置回溯窗口内日收益率的
成对 Pearson 或 Spearman 相关系数。由 /correlation API 端点使用。
"""

from __future__ import annotations

from typing import Dict, Literal

import pandas as pd
import numpy as np
from scipy.stats import spearmanr


def infer_market(code: str) -> str:
    """从代码符号推断市场键。"""
    code_upper = code.upper()
    crypto_suffixes = ("USDT", "BTC", "ETH", "BNB", "SOL", "ADA", "DOGE")
    if any(code_upper.endswith(s) for s in crypto_suffixes) or "/" in code:
        return "crypto"
    # 先检查 .HK 后缀，以便前导零代码如 0700.HK / 0005.HK
    # 在 A 股前缀检查之前被正确分类
    if code_upper.endswith(".HK"):
        return "hk_equity"
    if code_upper.startswith(("6", "000", "001", "002")):
        return "a_share"
    if code_upper.startswith(("0", "399")):
        return "a_share"
    if code_upper.startswith(("0", "1", "2", "3", "4")):
        return "hk_equity"
    return "us_equity"


def _rolling_correlation_matrix(
    price_series: Dict[str, pd.DataFrame],
    window: int,
    method: Literal["pearson", "spearman"],
) -> tuple[list[str], list[list[float]]]:
    """计算多个价格序列的相关性矩阵。

    Args:
        price_series: 资产代码 -> 含 ``close`` 列的 DataFrame 的映射。
        window: 滚动窗口大小（天）。
        method: "pearson" 或 "spearman"。

    Returns:
        (labels, matrix)，其中 labels 是排序后的代码列表，matrix
        是对称的 NxN 相关系数矩阵。
    """
    if not price_series:
        return [], []

    codes = sorted(price_series.keys())

    # 构建对齐的收益率 DataFrame（行索引 = 日期）
    returns_frames = []
    closes = {}
    for code, df in price_series.items():
        if df.empty:
            raise ValueError(f"Price series for '{code}' is empty")
        if "close" not in df.columns and "close" not in df.index.names:
            raise ValueError(f"No 'close' column in price series for '{code}'")
        # 支持基于列和基于索引的 trade_date
        if "trade_date" in df.index.names and "trade_date" not in df.columns:
            ts = df["close"]
        else:
            ts = df.set_index("trade_date")["close"]
        closes[code] = ts.sort_index()

    for code in codes:
        ts = closes[code]
        # 归一化为仅日期（午夜），以便跨市场资产
        # （如通过 OKX/CCXT 在 UTC 午夜的加密货币 vs
        # 通过 yfinance 在 EDT 午夜 = UTC 04:00 的美股）
        # 正确对齐。
        ts.index = ts.index.normalize()
        rets = ts.pct_change().dropna()
        rets.name = code
        returns_frames.append(rets)

    # 将所有序列对齐到公共索引（内连接）
    aligned = pd.concat(returns_frames, axis=1).dropna()
    if aligned.empty:
        ranges = {
            code: f"{closes[code].index.min()} .. {closes[code].index.max()}"
            for code in codes
            if len(closes[code]) > 0
        }
        raise ValueError(
            f"No overlapping return data between assets. "
            f"Date ranges: {ranges}"
        )

    # 应用尾部窗口 — 仅使用对齐数据的最后 `window` 行
    if len(aligned) > window:
        aligned = aligned.iloc[-window:]

    n = len(aligned)
    if n < 2:
        raise ValueError("Not enough data points to compute correlation")

    labels = codes
    n_assets = len(labels)
    matrix = [[1.0] * n_assets for _ in range(n_assets)]

    for i in range(n_assets):
        for j in range(i + 1, n_assets):
            xi = aligned.iloc[:, i].values
            xj = aligned.iloc[:, j].values
            if method == "spearman":
                corr, _ = spearmanr(xi, xj)
            else:
                corr = np.corrcoef(xi, xj)[0, 1]
            if np.isnan(corr):
                corr = 0.0
            matrix[i][j] = round(corr, 4)
            matrix[j][i] = round(corr, 4)

    return labels, matrix


def compute_correlation_matrix(
    codes: list[str],
    days: int = 90,
    method: Literal["pearson", "spearman"] = "pearson",
) -> Dict[str, object]:
    """获取价格数据并计算资产列表的相关性矩阵。

    Args:
        codes: 资产代码列表（如 ["BTC-USDT", "ETH-USDT", "SPY"]）。
        days: 回溯窗口天数（默认 90）。
        method: 相关性方法。

    Returns:
        包含键的字典：labels、matrix、window、method。
    """
    from datetime import datetime, timedelta

    end_date = datetime.now().strftime("%Y-%m-%d")
    start_date = (datetime.now() - timedelta(days=days + 60)).strftime("%Y-%m-%d")

    # 在此导入以避免循环
    from backtest.loaders.registry import resolve_loader

    price_series: Dict[str, pd.DataFrame] = {}

    for code in codes:
        market = infer_market(code)
        try:
            loader = resolve_loader(market)
        except Exception:
            # 回退到 yfinance 用于 us_equity / hk_equity
            try:
                from backtest.loaders.registry import LOADER_REGISTRY
                if "yfinance" in LOADER_REGISTRY:
                    loader = LOADER_REGISTRY["yfinance"]()
                else:
                    continue
            except Exception:
                continue

        try:
            result = loader.fetch(
                codes=[code],
                start_date=start_date,
                end_date=end_date,
                interval="1D",
                fields=["trade_date", "open", "high", "low", "close", "volume"],
            )
            if code in result and not result[code].empty:
                price_series[code] = result[code]
        except Exception:
            continue

    if len(price_series) < 2:
        raise ValueError(
            f"Could not fetch price data for at least 2 assets. "
            f"Fetched: {list(price_series.keys())}"
        )

    labels, matrix = _rolling_correlation_matrix(price_series, days, method)
    return {
        "labels": labels,
        "matrix": matrix,
        "window": days,
        "method": method,
    }
