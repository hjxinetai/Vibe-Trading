"""CCXT 加载器：统一的加密交易所数据（100+ 交易所）。

使用 CCXT 库从任何支持的交易所获取 OHLCV K线数据。
默认使用 Binance；可通过 CCXT_EXCHANGE 环境变量配置。
公开市场数据无需 API 密钥。
"""

from __future__ import annotations

import logging
import os
import time
from typing import Dict, List, Optional

import pandas as pd

from backtest.loaders.base import (
    check_budget,
    retry_with_budget,
    validate_date_range,
)
from backtest.loaders.registry import register

logger = logging.getLogger(__name__)

_INTERVAL_MAP = {
    "1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m",
    "1H": "1h", "4H": "4h", "1D": "1d",
}

# P12-b: ccxt 没有请求超时，且分页获取无界、无重试预算，
# 因此瞬态断连会导致 get_market_data 挂起 10 分钟以上。
# 限制每次 HTTP 调用，约束瞬态重试，并强制硬性挂钟预算，
# 使获取操作快速失败而非挂起。重试调度委托给
# :mod:`backtest.loaders.base`。
_CCXT_TIMEOUT_MS = int(os.getenv("CCXT_TIMEOUT_MS", "15000"))
_CCXT_FETCH_BUDGET_S = float(os.getenv("CCXT_FETCH_BUDGET_S", "60"))


def _first_proxy_env(*names: str) -> str:
    for name in names:
        value = os.getenv(name, "").strip()
        if value:
            return value
    return ""


def _ccxt_proxy_config() -> dict[str, str]:
    """从常规代理环境变量构建 CCXT 代理设置。"""
    all_proxy = _first_proxy_env("ALL_PROXY", "all_proxy")
    http_proxy = _first_proxy_env("HTTP_PROXY", "http_proxy") or all_proxy
    https_proxy = _first_proxy_env("HTTPS_PROXY", "https_proxy") or all_proxy or http_proxy

    proxies: dict[str, str] = {}
    if http_proxy:
        proxies["http"] = http_proxy
    if https_proxy:
        proxies["https"] = https_proxy
    return proxies


@register
class DataLoader:
    """基于 CCXT 的加密货币 OHLCV 加载器（100+ 交易所）。"""

    name = "ccxt"
    markets = {"crypto"}
    requires_auth = False

    def is_available(self) -> bool:
        """当 ccxt 已安装时可用。"""
        try:
            import ccxt  # noqa: F401
            return True
        except ImportError:
            return False

    def __init__(self) -> None:
        pass

    def _get_exchange(self):
        """创建交易所实例。"""
        import ccxt
        exchange_id = os.getenv("CCXT_EXCHANGE", "binance").lower()
        exchange_cls = getattr(ccxt, exchange_id, None)
        if exchange_cls is None:
            logger.warning("Unknown CCXT exchange %s, falling back to binance", exchange_id)
            exchange_cls = ccxt.binance

        config = {"enableRateLimit": True, "timeout": _CCXT_TIMEOUT_MS}
        proxies = _ccxt_proxy_config()
        if proxies:
            config["proxies"] = proxies
        return exchange_cls(config)

    def fetch(
        self,
        codes: List[str],
        start_date: str,
        end_date: str,
        *,
        interval: str = "1D",
        fields: Optional[List[str]] = None,
    ) -> Dict[str, pd.DataFrame]:
        """通过 CCXT 获取加密货币 OHLCV 数据。

        Args:
            codes: 符号，如 ``["BTC-USDT", "ETH-USDT"]``。
            start_date: 起始日期 (YYYY-MM-DD)。
            end_date: 结束日期 (YYYY-MM-DD)。
            interval: K线周期。
            fields: 忽略。

        Returns:
            符号 -> OHLCV DataFrame 的映射。
        """
        validate_date_range(start_date, end_date)

        exchange = self._get_exchange()
        timeframe = _INTERVAL_MAP.get(interval, "1d")
        since_ms = int(pd.Timestamp(start_date).timestamp() * 1000)
        end_ms = int((pd.Timestamp(end_date) + pd.Timedelta(days=1)).timestamp() * 1000)

        result: Dict[str, pd.DataFrame] = {}
        for code in codes:
            try:
                ccxt_symbol = code.replace("-", "/").upper()
                df = self._fetch_one(exchange, ccxt_symbol, timeframe, since_ms, end_ms)
                if df is not None and not df.empty:
                    result[code] = df
            except Exception as exc:
                logger.warning("CCXT failed for %s: %s", code, exc)
        return result

    @staticmethod
    def _fetch_one(
        exchange, symbol: str, timeframe: str, since_ms: int, end_ms: int,
    ) -> Optional[pd.DataFrame]:
        """单个符号的分页 OHLCV 获取。"""
        import ccxt

        all_rows: list = []
        cursor = since_ms
        limit = 1000
        deadline = time.monotonic() + _CCXT_FETCH_BUDGET_S
        label = f"ccxt fetch for {symbol}"

        for _ in range(200):
            check_budget(deadline, label, budget_s=_CCXT_FETCH_BUDGET_S)
            # ``ccxt.NetworkError`` 涵盖 RequestTimeout / DDoSProtection /
            # ExchangeNotAvailable —— 瞬态异常族。其他异常
            # （例如 ``ExchangeError`` 表示符号错误）不会被重试。
            ohlcv = retry_with_budget(
                lambda: exchange.fetch_ohlcv(symbol, timeframe, since=cursor, limit=limit),
                transient=ccxt.NetworkError,
                deadline=deadline,
                label=label,
            )
            if not ohlcv:
                break
            all_rows.extend(ohlcv)
            last_ts = ohlcv[-1][0]
            if last_ts >= end_ms or len(ohlcv) < limit:
                break
            cursor = last_ts + 1

        if not all_rows:
            return None

        df = pd.DataFrame(all_rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
        df["trade_date"] = pd.to_datetime(df["timestamp"], unit="ms")
        df = df.set_index("trade_date").sort_index()

        start_dt = pd.Timestamp(since_ms, unit="ms")
        end_dt = pd.Timestamp(end_ms, unit="ms")
        df = df[(df.index >= start_dt) & (df.index < end_dt)]

        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = pd.to_numeric(df[col], errors="coerce")

        df = df[["open", "high", "low", "close", "volume"]].dropna(
            subset=["open", "high", "low", "close"]
        )
        return df if not df.empty else None
