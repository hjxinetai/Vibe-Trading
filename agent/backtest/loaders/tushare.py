"""Tushare 加载器，用于 A 股日线和分钟线行情及可选基本面数据。

支持的 ``interval``: 1D（默认）/ 1m / 5m / 15m / 30m / 1H。
分钟数据使用 ``pro.stk_mins()``（Tushare 积分 >= 2000）。
"""

import os
from typing import Dict, List, Optional

import pandas as pd

from backtest.loaders.base import validate_date_range
from backtest.loaders.registry import register


TUSHARE_TOKEN_PLACEHOLDERS = {"", "your-tushare-token"}


@register
class DataLoader:
    """基于 Tushare 的 OHLCV 加载器。"""

    name = "tushare"
    markets = {"a_share", "futures", "fund"}
    requires_auth = True

    def is_available(self) -> bool:
        """当 TUSHARE_TOKEN 已设置时可用。"""
        return os.getenv("TUSHARE_TOKEN", "").strip() not in TUSHARE_TOKEN_PLACEHOLDERS

    def __init__(self) -> None:
        """初始化 Tushare pro API。"""
        import tushare as ts

        token = os.getenv("TUSHARE_TOKEN", "")
        self.api = ts.pro_api(token)

    def fetch(
        self,
        codes: List[str],
        start_date: str,
        end_date: str,
        fields: Optional[List[str]] = None,
        interval: str = "1D",
    ) -> Dict[str, pd.DataFrame]:
        """通过 Tushare API 获取 A 股行情。

        Args:
            codes: 股票代码（例如 ``000001.SZ``）。
            start_date: 起始日期 (YYYY-MM-DD)。
            end_date: 结束日期 (YYYY-MM-DD)。
            fields: 额外的基本面列（仅日线）。
            interval: K线周期 (1D/1m/5m/15m/30m/1H)，默认 ``1D``。

        Returns:
            代码 -> OHLCV DataFrame 的映射。
        """
        validate_date_range(start_date, end_date)

        if interval != "1D":
            return self._fetch_minutes(codes, start_date, end_date, interval)

        sd = start_date.replace("-", "")
        ed = end_date.replace("-", "")
        result: Dict[str, pd.DataFrame] = {}

        for code in codes:
            try:
                df = self.api.daily(ts_code=code, start_date=sd, end_date=ed)
                if df is None or df.empty:
                    continue
                df = df.sort_values("trade_date")
                df["trade_date"] = pd.to_datetime(df["trade_date"])
                df = df.set_index("trade_date")
                df = df.rename(columns={"vol": "volume"})
                for col in ["open", "high", "low", "close", "volume"]:
                    if col in df.columns:
                        df[col] = pd.to_numeric(df[col], errors="coerce")
                ohlcv = df[["open", "high", "low", "close", "volume"]].dropna(
                    subset=["open", "high", "low", "close"]
                )
                result[code] = ohlcv
            except Exception as exc:
                print(f"[WARN] failed to fetch {code}: {exc}")

        return self._merge_basic_fields(result, codes, start_date, end_date, fields)

    def _merge_basic_fields(
        self,
        result: Dict[str, pd.DataFrame],
        codes: List[str],
        start_date: str,
        end_date: str,
        fields: Optional[List[str]],
    ) -> Dict[str, pd.DataFrame]:
        """合并 daily_basic API 的基本面列。

        Args:
            result: 已有的 OHLCV 数据帧。
            codes: 所有请求的代码。
            start_date: 起始日期。
            end_date: 结束日期。
            fields: daily_basic 中的额外列名。

        Returns:
            更新后的结果映射。
        """
        if not fields:
            return result

        sd = start_date.replace("-", "")
        ed = end_date.replace("-", "")
        active_codes = [c for c in codes if c in result]

        for code in active_codes:
            try:
                basic = self.api.daily_basic(
                    ts_code=code,
                    start_date=sd,
                    end_date=ed,
                    fields="ts_code,trade_date," + ",".join(fields),
                )
                if basic is not None and not basic.empty:
                    basic["trade_date"] = pd.to_datetime(basic["trade_date"])
                    basic = basic.set_index("trade_date").sort_index()
                    for f in fields:
                        if f in basic.columns:
                            result[code][f] = basic[f]
            except Exception as exc:
                print(f"[WARN] daily_basic for {code} failed: {exc}")

        return result

    def _fetch_minutes(
        self,
        codes: List[str],
        start_date: str,
        end_date: str,
        interval: str,
    ) -> Dict[str, pd.DataFrame]:
        """通过 stk_mins 获取分钟线行情。

        Args:
            codes: 股票代码。
            start_date: 起始日期 (YYYY-MM-DD)。
            end_date: 结束日期 (YYYY-MM-DD)。
            interval: 分钟K线 (1m/5m/15m/30m/1H)。

        Returns:
            代码 -> DataFrame 的映射。
        """
        freq_map = {"1m": "1min", "5m": "5min", "15m": "15min", "30m": "30min", "1H": "60min"}
        freq = freq_map.get(interval)
        if not freq:
            print(f"[ERROR] unsupported Tushare interval: {interval}")
            return {}

        sd = start_date.replace("-", "")
        ed = end_date.replace("-", "")
        result: Dict[str, pd.DataFrame] = {}

        for code in codes:
            try:
                df = self.api.stk_mins(ts_code=code, freq=freq, start_date=sd, end_date=ed)
                if df is None or df.empty:
                    print(f"[WARN] empty Tushare minute data: {code} (points >= 2000 required)")
                    continue
                df = df.sort_values("trade_time")
                df["trade_date"] = pd.to_datetime(df["trade_time"])
                df = df.set_index("trade_date")
                df = df.rename(columns={"vol": "volume"})
                for col in ["open", "high", "low", "close", "volume"]:
                    if col in df.columns:
                        df[col] = pd.to_numeric(df[col], errors="coerce")
                ohlcv = df[["open", "high", "low", "close", "volume"]].dropna(
                    subset=["open", "high", "low", "close"]
                )
                result[code] = ohlcv
            except Exception as exc:
                print(f"[WARN] failed to fetch minute data {code}: {exc}")
        return result
