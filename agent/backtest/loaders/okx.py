"""OKX 现货K线加载器（加密货币）。

使用 OKX V5 公开 REST API（无需认证）。
支持 1m/5m/15m/30m/1H/4H/1D。
每次请求最多 300 根K线；通过 ``after`` 参数分页获取更长历史。
"""

import os
import time
from typing import Dict, List, Optional

import pandas as pd
import requests

from backtest.loaders.base import (
    check_budget,
    retry_with_budget,
    validate_date_range,
)
from backtest.loaders.registry import register

BASE_URL = "https://www.okx.com/api/v5"
_MAX_PER_PAGE = 300
# P12-b 一致性: OKX 已设置每次请求的超时，但没有重试预算，
# 因此瞬态故障会导致整个符号丢失，而慢速层级可能卡住
# ~max_pages*timeout。像 ccxt 加载器一样对其进行限制；重试
# 调度委托给 :mod:`backtest.loaders.base`。
_OKX_TIMEOUT = int(os.getenv("OKX_TIMEOUT_S", "15"))
_OKX_FETCH_BUDGET_S = float(os.getenv("OKX_FETCH_BUDGET_S", "60"))


@register
class DataLoader:
    """OKX 加密货币 OHLCV 加载器。"""

    name = "okx"
    markets = {"crypto"}
    requires_auth = False

    def is_available(self) -> bool:
        """始终可用（公开 API，无需认证）。"""
        return True

    def __init__(self) -> None:
        """公开K线无需凭据。"""
        pass

    def fetch(
        self,
        codes: List[str],
        start_date: str,
        end_date: str,
        fields: Optional[List[str]] = None,
        interval: str = "1D",
    ) -> Dict[str, pd.DataFrame]:
        """通过 OKX 公开 API 获取加密货币 OHLCV 数据。

        Args:
            codes: 符号，如 ``["BTC-USDT", "ETH-USDT"]``。
            start_date: 起始日期 (YYYY-MM-DD)。
            end_date: 结束日期 (YYYY-MM-DD)。
            fields: 忽略（OKX 没有额外字段）。
            interval: K线周期 (1m/5m/15m/30m/1H/4H/1D)，默认 ``1D``。

        Returns:
            符号 -> DataFrame 的映射。
        """
        validate_date_range(start_date, end_date)

        if fields:
            print(f"[WARN] OKX ignores extra fields: {fields}")

        valid_intervals = {"1m", "5m", "15m", "30m", "1H", "4H", "1D"}
        if interval not in valid_intervals:
            print(f"[WARN] unsupported OKX interval {interval}, using 1D")
            interval = "1D"

        codes = [c.replace("/", "-").upper() for c in codes]

        start_ts = int(pd.Timestamp(start_date).timestamp() * 1000)
        end_ts = int((pd.Timestamp(end_date) + pd.Timedelta(days=1)).timestamp() * 1000)

        max_pages = 200 if interval in ("1m", "5m") else 50 if interval in ("15m", "30m") else 20

        result: Dict[str, pd.DataFrame] = {}
        for symbol in codes:
            try:
                df = self._fetch_candles(symbol, start_ts, end_ts, interval, max_pages)
                if df is not None and not df.empty:
                    result[symbol] = df
            except Exception as exc:
                print(f"[WARN] failed to fetch {symbol}: {exc}")
        return result

    def _fetch_candles(
        self, inst_id: str, start_ts: int, end_ts: int,
        bar: str = "1D", max_pages: int = 20,
    ) -> Optional[pd.DataFrame]:
        """分页K线下载。

        Args:
            inst_id: OKX 产品 ID。
            start_ts: 起始时间 (毫秒)。
            end_ts: 结束时间 (毫秒)。
            bar: K线周期。
            max_pages: 最大分页轮次。

        Returns:
            OHLCV DataFrame 或 None。
        """
        all_rows: list = []
        after = str(end_ts)
        deadline = time.monotonic() + _OKX_FETCH_BUDGET_S
        label = f"OKX fetch for {inst_id}"

        for _ in range(max_pages):
            check_budget(deadline, label, budget_s=_OKX_FETCH_BUDGET_S)
            params = {
                "instId": inst_id,
                "bar": bar,
                "limit": str(_MAX_PER_PAGE),
                "after": after,
            }

            def _do_request() -> dict:
                resp = requests.get(
                    f"{BASE_URL}/market/candles",
                    params=params,
                    timeout=_OKX_TIMEOUT,
                )
                return resp.json()

            data = retry_with_budget(
                _do_request,
                transient=requests.RequestException,
                deadline=deadline,
                label=label,
            )
            if data.get("code") != "0" or not data.get("data"):
                break

            rows = data["data"]
            rows = [r for r in rows if r[8] == "1"]
            all_rows.extend(rows)

            oldest_ts = int(rows[-1][0]) if rows else start_ts
            if oldest_ts <= start_ts or len(data["data"]) < _MAX_PER_PAGE:
                break
            after = str(oldest_ts)

        if not all_rows:
            print(f"[WARN] OKX empty response: {inst_id}")
            return None

        columns = ["ts", "open", "high", "low", "close", "vol", "volCcy", "volCcyQuote", "confirm"]
        df = pd.DataFrame(all_rows, columns=columns)
        df["trade_date"] = pd.to_datetime(df["ts"].astype("int64"), unit="ms")
        for col in ["open", "high", "low", "close"]:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        df["volume"] = pd.to_numeric(df["vol"], errors="coerce").fillna(0)
        df = df.set_index("trade_date").sort_index()

        start_dt = pd.Timestamp(start_ts, unit="ms")
        end_dt = pd.Timestamp(end_ts, unit="ms")
        df = df[(df.index >= start_dt) & (df.index < end_dt)]

        df = df[["open", "high", "low", "close", "volume"]].dropna(subset=["open", "high", "low", "close"])
        return df if not df.empty else None
