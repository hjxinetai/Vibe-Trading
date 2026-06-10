"""外汇（FX 即期 / CFD）回测引擎。

市场规则：
  - 5x24（周一悉尼开盘至周五纽约收盘）
  - 点差替代显式佣金（买卖价差）
  - 杠杆：50:1 至 500:1（可配置）
  - 标准手 = 100,000 单位基础货币
  - 隔夜掉期（展期利息）在每日收盘时结算
  - 无涨跌停，无方向限制
  - 盈亏以报价货币计（交叉货币对通过出场价转换）
"""

from __future__ import annotations

import pandas as pd

from backtest.engines.base import BaseEngine
# ``_normalize_symbol`` 位于 ``_market_hooks``（单一数据源）；
# 在此重新导入，以便外部调用者（测试）保持现有导入路径。
from backtest.engines._market_hooks import _normalize_symbol, calc_forex_swap


# ── 典型点差（1 点 = 大多数货币对 0.0001，日元对 0.01） ──

_SPREAD_PIPS: dict[str, float] = {
    # 主要货币对
    "EUR/USD": 1.0, "GBP/USD": 1.2, "USD/JPY": 1.0, "USD/CHF": 1.3,
    "AUD/USD": 1.2, "USD/CAD": 1.5, "NZD/USD": 1.5,
    # 交叉盘
    "EUR/GBP": 1.5, "EUR/JPY": 1.5, "GBP/JPY": 2.5, "EUR/CHF": 1.8,
    "AUD/JPY": 2.0, "CHF/JPY": 2.5, "EUR/AUD": 2.0, "GBP/AUD": 3.0,
    "EUR/CAD": 2.5, "GBP/CAD": 3.5, "AUD/CAD": 2.5, "NZD/JPY": 2.5,
    # 异国货币对（点差较大）
    "USD/TRY": 15.0, "USD/ZAR": 10.0, "USD/MXN": 8.0,
    "USD/SGD": 3.0, "USD/HKD": 3.0, "USD/CNH": 5.0,
}
_DEFAULT_SPREAD_PIPS = 2.0

# 标准手大小
STANDARD_LOT = 100_000


def _pip_value(symbol: str) -> float:
    """货币对的 1 点大小。

    Args:
        symbol: 外汇货币对（如 'EUR/USD'、'USD/JPY'）。

    Returns:
        1 点的价格单位（0.0001 或日元对 0.01）。
    """
    quote = symbol.split("/")[1] if "/" in symbol else symbol[3:6]
    return 0.01 if quote.upper() == "JPY" else 0.0001


class ForexEngine(BaseEngine):
    """外汇即期 / CFD 货币对引擎。

    配置键：
      - leverage: 默认 100.0（100:1）
      - spread_pips_override: 覆盖所有货币对的点差
      - lot_size: 默认 100000（标准手）
      - swap_enabled: 默认 True
      - slippage_pips: 点差之外的额外滑点，默认 0.3
    """

    def __init__(self, config: dict):
        config = {**config, "leverage": config.get("leverage", 100.0)}
        super().__init__(config)
        self.spread_override = config.get("spread_pips_override")
        self.lot_size: float = config.get("lot_size", STANDARD_LOT)
        self.swap_enabled: bool = config.get("swap_enabled", True)
        self.slippage_pips: float = config.get("slippage_pips", 0.3)
        self._last_swap_dates: dict = {}  # 每个品种的掉期跟踪

    def can_execute(self, symbol: str, direction: int, bar: pd.Series) -> bool:
        """外汇：5x24，无限制。"""
        return True

    def round_size(self, raw_size: float, price: float) -> float:
        """取整到微型手粒度（0.01 手 = 1000 单位）。

        仓位大小以货币单位（而非手数）表示，以兼容盈亏计算。
        取整到最近的 1000 单位（微型手）。
        """
        return max(int(raw_size / 1000) * 1000, 0)

    def calc_commission(self, size: float, price: float, _direction: int, is_open: bool) -> float:
        """外汇：点差即成本，嵌入滑点中。无显式佣金。

        部分 ECN 券商按手收取佣金；为简化，此处为零。
        成本通过 apply_slippage 捕获（半点差应用于成交价）。
        ``_direction`` 未使用 — 保留用于未来 ECN 按手费率
        建模（多空资金不对称）。
        """
        return 0.0

    def apply_slippage(self, price: float, direction: int) -> float:
        """使用 _active_symbol 应用半点差 + 滑点，以获取正确的点差/点值。"""
        return self.apply_slippage_for_symbol(self._active_symbol, price, direction)

    def apply_slippage_for_symbol(self, symbol: str, price: float, direction: int) -> float:
        """按品种的滑点计算，使用正确的点差。

        Args:
            symbol: 外汇货币对。
            price: 中间价。
            direction: 1（买入）或 -1（卖出）。

        Returns:
            滑点后价格。
        """
        pair = _normalize_symbol(symbol)
        pip = _pip_value(pair)

        if self.spread_override is not None:
            spread_pips = self.spread_override
        else:
            spread_pips = _SPREAD_PIPS.get(pair, _DEFAULT_SPREAD_PIPS)

        total_pips = (spread_pips / 2) + self.slippage_pips
        return price + direction * total_pips * pip

    def on_bar(self, symbol: str, bar: pd.Series, timestamp: pd.Timestamp) -> None:
        """在交易日结束时应用每日掉期/展期。"""
        if not self.swap_enabled:
            return
        swap = calc_forex_swap(
            symbol, timestamp, self.positions,
            self.lot_size, self._last_swap_dates,
        )
        self.capital += swap

    def get_contract_multiplier(self, symbol: str) -> float:
        """外汇：乘数为 1.0（仓位以货币单位计）。"""
        return 1.0
