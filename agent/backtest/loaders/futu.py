"""基于 Futu OpenAPI 的港股和中国 A 股 OHLCV 数据加载器。"""

from __future__ import annotations

import logging
import os
from typing import Dict, List, Optional

import pandas as pd

from backtest.loaders.base import NoAvailableSourceError, validate_date_range
from backtest.loaders.registry import register

logger = logging.getLogger(__name__)

_OHLCV_COLUMNS = ["open", "high", "low", "close", "volume"]

_INTERVAL_MAP: dict[str, str] = {
    "1D": "K_DAY",
    "1H": "K_60M",
    "4H": "K_240M",
    "1W": "K_WEEK",
    "1M": "K_MON",
}


def _to_futu_symbol(code: str) -> str:
    """将项目符号转换为 Futu OpenAPI 格式。

    Examples:
        700.HK    -> HK.00700
        5.HK      -> HK.00005
        000001.SZ -> SZ.000001
        600519.SH -> SH.600519
    """
    upper = code.strip().upper()
    if upper.endswith(".HK"):
        return f"HK.{upper[:-3].zfill(5)}"
    if upper.endswith(".SZ"):
        return f"SZ.{upper[:-3].zfill(6)}"
    if upper.endswith(".SH"):
        return f"SH.{upper[:-3].zfill(6)}"
    return upper


def _to_futu_ktype(interval: str):
    """将项目周期字符串映射为 futu KLType 枚举值。

    延迟导入 futu，以便在未安装 futu 时仍可导入本模块。
    未知周期回退到 K_DAY。
    """
    from futu import KLType  # noqa: PLC0415
    return getattr(KLType, _INTERVAL_MAP.get(interval.strip(), "K_DAY"))


def _normalize_frame(df: pd.DataFrame) -> pd.DataFrame:
    """将 Futu kline DataFrame 标准化为标准 OHLCV 模式。

    Args:
        df: ``request_history_kline()`` 返回的原始 DataFrame。

    Returns:
        列为 [open, high, low, close, volume]，以 ``trade_date``
        （无时区 DatetimeIndex）为索引，升序排列的 DataFrame。
    """
    if df.empty:
        return pd.DataFrame(columns=_OHLCV_COLUMNS)

    result = df.copy()
    result.index = pd.to_datetime(result["time_key"])
    result.index.name = "trade_date"
    result = result[_OHLCV_COLUMNS].copy()
    result = result.apply(pd.to_numeric, errors="coerce")
    result["volume"] = result["volume"].fillna(0.0)
    result = result.dropna(subset=["open", "high", "low", "close"])
    return result.sort_index()


@register
class FutuLoader:
    """通过 Futu OpenAPI 获取港股和中国 A 股行情。

    需要本地运行 FutuOpenD (https://www.futunn.com/download/openAPI)
    并设置环境变量 ``FUTU_HOST`` / ``FUTU_PORT``。
    """

    name = "futu"
    markets = {"hk_equity", "a_share"}
    requires_auth = True

    def __init__(self) -> None:
        self._host = os.environ.get("FUTU_HOST", "127.0.0.1")
        self._port = int(os.environ.get("FUTU_PORT", "11111"))

    def is_available(self) -> bool:
        """当环境变量已设置且 FutuOpenD 可达时返回 True。"""
        if not os.environ.get("FUTU_HOST") or not os.environ.get("FUTU_PORT"):
            return False
        try:
            import futu  # noqa: PLC0415
            ctx = futu.OpenQuoteContext(host=self._host, port=self._port)
            ctx.close()
            return True
        except Exception:
            return False

    def fetch(
        self,
        codes: List[str],
        start_date: str,
        end_date: str,
        *,
        interval: str = "1D",
        fields: Optional[List[str]] = None,
    ) -> Dict[str, pd.DataFrame]:
        """从 Futu OpenAPI 获取 OHLCV 历史数据。

        Args:
            codes: 项目符号，如 ``700.HK`` 或 ``000001.SZ``。
            start_date: 起始日期，``YYYY-MM-DD`` 格式。
            end_date: 结束日期，``YYYY-MM-DD`` 格式。
            interval: 回测周期 — ``1D``、``1H`` 或 ``4H``。
            fields: 忽略；包含仅为接口兼容。

        Returns:
            输入符号到标准化 OHLCV 数据帧的映射。

        Raises:
            NoAvailableSourceError: 如果 FutuOpenD 连接失败。
        """
        del fields
        if not codes:
            return {}
        validate_date_range(start_date, end_date)

        try:
            import futu  # noqa: PLC0415
            ktype = _to_futu_ktype(interval)
            ctx = futu.OpenQuoteContext(host=self._host, port=self._port)
        except Exception as exc:
            raise NoAvailableSourceError(
                f"Cannot connect to FutuOpenD at {self._host}:{self._port}: {exc}"
            ) from exc

        results: Dict[str, pd.DataFrame] = {}
        try:
            for code in codes:
                futu_code = _to_futu_symbol(code)
                ret, data = ctx.request_history_kline(
                    futu_code,
                    start=start_date,
                    end=end_date,
                    ktype=ktype,
                    max_count=10_000,
                )
                if ret != futu.RET_OK:
                    logger.warning("Futu returned error for %s: %s", futu_code, data)
                    continue
                results[code] = _normalize_frame(data)
        finally:
            ctx.close()

        return results
