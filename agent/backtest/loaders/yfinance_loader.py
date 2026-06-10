"""基于 yfinance 的港股/美股 OHLCV 数据加载器。"""

from __future__ import annotations

from collections import defaultdict
from typing import Dict, List, Optional, Union

import pandas as pd
import yfinance as yf

from backtest.loaders.base import validate_date_range
from backtest.loaders.registry import register

_OHLCV_COLUMNS = ["open", "high", "low", "close", "volume"]
_COLUMN_RENAMES = {
    "Open": "open",
    "High": "high",
    "Low": "low",
    "Close": "close",
    "Volume": "volume",
    "open": "open",
    "high": "high",
    "low": "low",
    "close": "close",
    "volume": "volume",
}
_INTERVAL_MAP = {
    "1D": "1d",
    "1H": "1h",
    "4H": "1h",
}


def _to_yfinance_symbol(code: str) -> str:
    """将项目符号转换为 yfinance 符号。

    Args:
        code: 项目符号，例如 ``AAPL.US`` 或 ``700.HK``。

    Returns:
        兼容 yfinance 的符号。
    """
    upper = code.strip().upper()
    if upper.endswith(".US"):
        return upper[:-3]
    if upper.endswith(".HK"):
        digits = upper[:-3]
        width = max(4, len(digits))
        return f"{digits.zfill(width)}.HK"
    return upper


def _to_yfinance_interval(interval: str) -> str:
    """将项目周期字符串映射为 yfinance 周期字符串。

    Args:
        interval: 回测周期，如 ``1D`` 或 ``5m``。

    Returns:
        yfinance 周期字符串。
    """
    normalized = str(interval or "1D").strip()
    return _INTERVAL_MAP.get(normalized, normalized.lower())


def _download_history(
    tickers: Union[List[str], str],
    start_date: str,
    end_date: str,
    interval: str,
) -> pd.DataFrame:
    """通过 yfinance 下载原始历史数据。

    Args:
        tickers: 一个或多个 yfinance 符号。
        start_date: 包含起始日期的字符串。
        end_date: 直接传递给 yfinance 的结束日期字符串。
        interval: yfinance 周期字符串。

    Returns:
        ``yf.download`` 返回的原始数据帧。
    """
    return yf.download(
        tickers,
        start=start_date,
        end=end_date,
        interval=interval,
        auto_adjust=False,
        progress=False,
    )


def _flatten_columns(frame: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """在符号选择后展平任何残留的多级索引列。

    Args:
        frame: 价格数据帧。
        symbol: 用于列清理的 yfinance 符号。

    Returns:
        具有扁平字符串列的数据帧。
    """
    if not isinstance(frame.columns, pd.MultiIndex):
        return frame

    cleaned_columns = []
    for column in frame.columns:
        pieces = [str(part) for part in column if str(part) and str(part).upper() != symbol.upper()]
        cleaned_columns.append(pieces[-1] if pieces else str(column[-1]))
    flattened = frame.copy()
    flattened.columns = cleaned_columns
    return flattened


def _extract_symbol_frame(frame: pd.DataFrame, symbol: str, total_symbols: int) -> pd.DataFrame:
    """从原始 yfinance 数据帧中提取单个符号的切片。

    Args:
        frame: ``yf.download`` 返回的原始数据帧。
        symbol: 要提取的 yfinance 符号。
        total_symbols: 请求的唯一符号数量。

    Returns:
        单符号数据帧，不可用时返回空数据帧。
    """
    if frame.empty:
        return pd.DataFrame()

    if not isinstance(frame.columns, pd.MultiIndex):
        if total_symbols == 1:
            return frame.copy()
        return pd.DataFrame()

    for level in range(frame.columns.nlevels):
        if symbol in frame.columns.get_level_values(level):
            selected = frame.xs(symbol, axis=1, level=level, drop_level=True)
            return _flatten_columns(selected.copy(), symbol)
    return pd.DataFrame()


def _normalize_frame(frame: pd.DataFrame, requested_interval: str) -> pd.DataFrame:
    """将原始 yfinance 数据标准化为回测 OHLCV 模式。

    Args:
        frame: 原始或符号范围的 yfinance 数据帧。
        requested_interval: 原始回测周期。

    Returns:
        以 ``trade_date`` 为索引的标准化 OHLCV 数据帧。
    """
    if frame.empty:
        return pd.DataFrame(columns=_OHLCV_COLUMNS)

    normalized = _flatten_columns(frame.copy(), "")
    normalized = normalized.rename(columns=_COLUMN_RENAMES)

    for column in _OHLCV_COLUMNS:
        if column not in normalized.columns:
            if column == "volume":
                normalized[column] = 0.0
            else:
                return pd.DataFrame(columns=_OHLCV_COLUMNS)

    normalized = normalized.loc[:, _OHLCV_COLUMNS].copy()
    normalized = normalized.apply(pd.to_numeric, errors="coerce")

    index = pd.DatetimeIndex(pd.to_datetime(normalized.index))
    if getattr(index, "tz", None) is not None:
        index = index.tz_localize(None)
    normalized.index = index
    normalized.index.name = "trade_date"
    normalized = normalized.sort_index()
    normalized["volume"] = normalized["volume"].fillna(0.0)
    normalized = normalized.dropna(subset=["open", "high", "low", "close"])

    if requested_interval == "4H" and not normalized.empty:
        normalized = normalized.resample("4h").agg(
            {
                "open": "first",
                "high": "max",
                "low": "min",
                "close": "last",
                "volume": "sum",
            }
        )
        normalized = normalized.dropna(subset=["open", "high", "low", "close"])
        normalized.index.name = "trade_date"

    return normalized


@register
class DataLoader:
    """通过 yfinance 从 Yahoo Finance 获取港股/美股行情。"""

    name = "yfinance"
    markets = {"us_equity", "hk_equity"}
    requires_auth = False

    def is_available(self) -> bool:
        """始终可用（免费公开数据，无需认证）。"""
        return True

    def __init__(self) -> None:
        """初始化加载器。

        yfinance 是免费的公开数据封装，不需要凭据。
        """
        pass

    def fetch(
        self,
        codes: List[str],
        start_date: str,
        end_date: str,
        fields: Optional[List[str]] = None,
        interval: str = "1D",
    ) -> Dict[str, pd.DataFrame]:
        """以原始项目符号为键获取 OHLCV 历史数据。

        Args:
            codes: 项目符号，如 ``AAPL.US`` 和 ``700.HK``。
            start_date: 起始日期，``YYYY-MM-DD`` 格式。
            end_date: 结束日期，``YYYY-MM-DD`` 格式。
            fields: yfinance 忽略此参数；包含仅为接口兼容。
            interval: 回测周期，如 ``1D`` 或 ``1H``。

        Returns:
            输入符号到标准化 OHLCV 数据帧的映射。
        """
        del fields
        if not codes:
            return {}
        validate_date_range(start_date, end_date)

        requested_interval = str(interval or "1D").strip()
        yf_interval = _to_yfinance_interval(requested_interval)

        symbol_groups: Dict[str, List[str]] = defaultdict(list)
        for code in codes:
            symbol_groups[_to_yfinance_symbol(code)].append(code)

        unique_symbols = list(symbol_groups.keys())
        results: Dict[str, pd.DataFrame] = {}

        try:
            bulk_data = _download_history(unique_symbols, start_date, end_date, yf_interval)
        except Exception as exc:
            print(f"[WARN] yfinance bulk download failed for {unique_symbols}: {exc}")
            bulk_data = pd.DataFrame()

        for symbol in unique_symbols:
            try:
                symbol_frame = _extract_symbol_frame(bulk_data, symbol, len(unique_symbols))
                if symbol_frame.empty:
                    symbol_frame = _download_history(symbol, start_date, end_date, yf_interval)

                normalized = _normalize_frame(symbol_frame, requested_interval)
                if normalized.empty:
                    print(f"[WARN] yfinance returned no usable data for {symbol}")
                    continue

                for original_code in symbol_groups[symbol]:
                    results[original_code] = normalized.copy()
            except Exception as exc:
                print(f"[WARN] Failed to fetch data for {symbol}: {exc}")
                continue

        return results
