"""Mootdx 加载器：通过 TCP 直连通达信服务器获取 A 股 OHLCV 数据（无 IP 封禁）。

Mootdx (https://github.com/mootdx/mootdx) 使用通达信原生二进制协议
通过 TCP 通信，不受 HTTP 抓取频率限制的影响（该限制会定期导致
akshare → 东方财富路径中断）。仅提供公开市场数据，无需令牌，
无单 IP 限流。

范围：仅 A 股 OHLCV（沪/深/京从符号自动检测）。Mootdx 的
扩展市场接口（期货/期权）在 v0.11.7 版本中上游存在问题——
这些市场回退到 tushare/akshare。
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional

import pandas as pd

from backtest.loaders.base import validate_date_range
from backtest.loaders.registry import register

logger = logging.getLogger(__name__)

# Mootdx 频率代码（参见 mootdx.consts）。
_INTRADAY_FREQ: dict[str, int] = {
    "1m": 8,
    "5m": 0,
    "15m": 1,
    "30m": 2,
    "1H": 3,
}
_DAILY_FREQ: dict[str, int] = {
    "1D": 4,
    "1W": 5,
    "1M": 6,
}

# bars() 返回以最新K线结尾的一页 N 行数据。更早的页面需要
# 使用 ``start=offset_into_history`` 请求。我们将分页上限
# 设为 MAX_PAGES，以防止范围过大的请求对 TDX 服务器长时间轮询。
_BARS_PAGE = 800
_MAX_PAGES = 25  # 25 × 800 = 20 000 根K线（约10年日线，约5年1小时线，约3个月1分钟线）


def _is_a_share(code: str) -> bool:
    """接受显式的 `.SH/.SZ/.BJ` 后缀或纯6位数字代码。"""
    upper = code.upper()
    if upper.endswith((".SH", ".SZ", ".BJ")):
        return True
    return len(code) == 6 and code.isdigit()


def _is_bj(code: str) -> bool:
    """检测北交所符号。Mootdx 标准工厂不提供北交所数据
    （get_k_data 抛出 KeyError，bars() 返回空），因此加载器
    记录警告并跳过这些符号，而非静默返回空结果。"""
    upper = code.upper()
    if upper.endswith(".BJ"):
        return True
    # 4xxxxx / 8xxxxx 是北交所前缀（纯6位数字形式）。
    return len(code) == 6 and code.isdigit() and code[0] in ("4", "8")


@register
class DataLoader:
    """基于 Mootdx 的 A 股 OHLCV 加载器（TCP 直连，无需认证）。"""

    name = "mootdx"
    markets = {"a_share"}
    requires_auth = False

    def __init__(self) -> None:
        self._client = None

    def is_available(self) -> bool:
        """当 mootdx 已安装时可用。"""
        try:
            import mootdx  # noqa: F401
            return True
        except ImportError:
            return False

    def _get_client(self):
        if self._client is None:
            from mootdx.quotes import Quotes
            self._client = Quotes.factory(market="std")
        return self._client

    def fetch(
        self,
        codes: List[str],
        start_date: str,
        end_date: str,
        *,
        interval: str = "1D",
        fields: Optional[List[str]] = None,
    ) -> Dict[str, pd.DataFrame]:
        """通过 mootdx 获取 A 股 OHLCV 数据。

        Args:
            codes: 符号列表。支持 `.SH/.SZ/.BJ` 后缀或纯6位
                数字代码；非 A 股符号会被静默跳过。
            start_date: YYYY-MM-DD。
            end_date: YYYY-MM-DD。
            interval: 支持的值：``1m / 5m / 15m / 30m / 1H / 1D / 1W / 1M``。
            fields: 忽略。

        Returns:
            符号 -> OHLCV DataFrame 的映射。

        Raises:
            ValueError: 如果 ``interval`` 不在支持的集合中。
        """
        validate_date_range(start_date, end_date)
        if interval not in _DAILY_FREQ and interval not in _INTRADAY_FREQ:
            raise ValueError(
                f"Unsupported interval for mootdx: {interval!r}. "
                f"Supported: {sorted(_DAILY_FREQ) + sorted(_INTRADAY_FREQ)}"
            )

        result: Dict[str, pd.DataFrame] = {}
        for code in codes:
            if not _is_a_share(code):
                logger.debug("mootdx: skipping non-A-share symbol %s", code)
                continue
            if _is_bj(code):
                logger.warning(
                    "mootdx: 北交所 (%s) not supported upstream; use akshare/tushare",
                    code,
                )
                continue
            try:
                df = self._fetch_one(code, start_date, end_date, interval)
                if df is not None and not df.empty:
                    result[code] = df
            except Exception as exc:
                logger.warning("mootdx failed for %s: %s", code, exc)
        return result

    def _fetch_one(
        self, code: str, start_date: str, end_date: str, interval: str,
    ) -> Optional[pd.DataFrame]:
        symbol = code.split(".")[0]
        client = self._get_client()

        # 日线有原生的日期范围 API；分钟线及周线/月线
        # 仅支持从最新位置偏移，因此我们向后翻页遍历历史数据，
        # 直到某页的第一行早于 start_date。
        if interval == "1D":
            df = client.get_k_data(code=symbol, start_date=start_date, end_date=end_date)
            return self._normalize_daily(df)

        freq = _DAILY_FREQ.get(interval) or _INTRADAY_FREQ[interval]
        return self._fetch_bars_paginated(client, symbol, freq, start_date, end_date)

    @staticmethod
    def _fetch_bars_paginated(
        client, symbol: str, freq: int, start_date: str, end_date: str,
    ) -> Optional[pd.DataFrame]:
        """向后遍历 ``bars()`` 页面直到覆盖请求的时间窗口，
        然后裁剪并拼接。

        Mootdx ``bars()`` 默认返回最新的 ``_BARS_PAGE`` 行；
        ``start=N`` 跳过最新的 N 行。我们翻页直到某页的
        最早行等于或早于 ``start_date``，或者直到
        ``_MAX_PAGES`` 耗尽（非常久远或交易稀少的符号）。
        """
        start_ts = pd.Timestamp(start_date)
        chunks: list[pd.DataFrame] = []
        for page in range(_MAX_PAGES):
            df = client.bars(
                symbol=symbol,
                frequency=freq,
                start=page * _BARS_PAGE,
                offset=_BARS_PAGE,
            )
            if df is None or df.empty:
                break
            chunks.append(df)
            first_dt = pd.to_datetime(df["datetime"].iloc[0])
            if first_dt <= start_ts:
                break
        else:
            logger.warning(
                "mootdx: %s %s pagination hit cap (%d pages) without reaching %s",
                symbol, freq, _MAX_PAGES, start_date,
            )
        if not chunks:
            return None
        combined = pd.concat(chunks, ignore_index=False)
        return DataLoader._normalize_bars(combined, start_date, end_date)

    @staticmethod
    def _normalize_daily(df: Optional[pd.DataFrame]) -> Optional[pd.DataFrame]:
        """将 `get_k_data()` 输出标准化为 OHLCV 契约格式。

        get_k_data 返回列 ``[open, close, high, low, vol, amount,
        date, code]``，其中 ``date`` 为索引名。
        """
        if df is None or df.empty:
            return None
        out = df.rename(columns={"vol": "volume"}).copy()
        out.index = pd.to_datetime(out.index)
        out.index.name = "trade_date"
        for col in ("open", "high", "low", "close", "volume"):
            out[col] = pd.to_numeric(out[col], errors="coerce")
        out = out[["open", "high", "low", "close", "volume"]].dropna(
            subset=["open", "high", "low", "close"]
        )
        return out.sort_index() if not out.empty else None

    @staticmethod
    def _normalize_bars(
        df: Optional[pd.DataFrame], start_date: str, end_date: str,
    ) -> Optional[pd.DataFrame]:
        """将 `bars()` 输出标准化并裁剪到请求的时间窗口。

        bars() 返回 ``[open, close, high, low, vol, amount, year, month,
        day, hour, minute, datetime, volume]``，以 datetime 为索引。
        ``volume``（小写，最后一列）是规范的股数计数；
        ``vol`` 是 mootdx 为兼容性保留的历史别名。
        """
        if df is None or df.empty:
            return None
        out = df.copy()
        if "datetime" in out.columns:
            out["trade_date"] = pd.to_datetime(out["datetime"])
            out = out.set_index("trade_date")
        else:
            out.index = pd.to_datetime(out.index)
            out.index.name = "trade_date"
        out = out.sort_index()
        for col in ("open", "high", "low", "close", "volume"):
            out[col] = pd.to_numeric(out[col], errors="coerce")
        out = out[["open", "high", "low", "close", "volume"]].dropna(
            subset=["open", "high", "low", "close"]
        )
        # 包含当日结束时间，因此 `2025-02-01` 窗口保留 15:00 的K线。
        end_ts = pd.Timestamp(end_date) + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)
        out = out.loc[pd.Timestamp(start_date):end_ts]
        return out if not out.empty else None
