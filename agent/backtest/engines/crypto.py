"""加密货币永续合约回测引擎。

市场规则：
  - 7x24 交易，无方向限制
  - Maker/Taker 费率分离
  - 每 8 小时结算一次资金费率（00:00/08:00/16:00 UTC）
  - 维持保证金率 <= 100% 时强制平仓
  - 允许小数仓位
"""

from __future__ import annotations

import pandas as pd

from backtest.engines.base import BaseEngine
from backtest.engines._market_hooks import (
    calc_crypto_funding_fee,
    check_crypto_liquidation,
)


class CryptoEngine(BaseEngine):
    """加密货币永续合约引擎。

    配置键：
      - leverage: 默认 1.0
      - maker_rate: 默认 0.0002
      - taker_rate: 默认 0.0005
      - slippage: 默认 0.0005
      - margin_mode: "isolated"（默认）或 "cross"
      - funding_rate: 每次结算的固定费率，默认 0.0001
    """

    def __init__(self, config: dict):
        super().__init__(config)
        self.maker_rate: float = config.get("maker_rate", 0.0002)
        self.taker_rate: float = config.get("taker_rate", 0.0005)
        self.slippage_rate: float = config.get("slippage", 0.0005)
        self.funding_rate: float = config.get("funding_rate", 0.0001)
        self._funding_applied: set = set()   # (symbol, date, hour) — 每时段去重
        self._funding_daily_done: set = set()  # (symbol, date) — 日回退去重

    def can_execute(self, symbol: str, direction: int, bar: pd.Series) -> bool:
        """加密货币：7x24，做多/做空/平仓均允许。"""
        return True

    def round_size(self, raw_size: float, price: float) -> float:
        """加密货币支持小数仓位，保留 6 位小数。"""
        return round(max(raw_size, 0.0), 6)

    def calc_commission(self, size: float, price: float, _direction: int, is_open: bool) -> float:
        """Maker/Taker 分离。开仓通常为 Taker，平仓为 Maker。

        ``_direction`` 未使用 — 保留用于未来永续合约
        多空腿资金费率不对称。
        """
        rate = self.taker_rate if is_open else self.maker_rate
        return size * price * rate

    def apply_slippage(self, price: float, direction: int) -> float:
        """滑点：不利于交易方向。"""
        return price * (1 + direction * self.slippage_rate)

    def on_bar(self, symbol: str, bar: pd.Series, timestamp: pd.Timestamp) -> None:
        """加密货币每 bar 钩子：资金费率 + 强平检查。"""
        fee = calc_crypto_funding_fee(
            symbol, bar, timestamp, self.positions,
            self.funding_rate, self._funding_applied, self._funding_daily_done,
        )
        self.capital -= fee

        if check_crypto_liquidation(symbol, bar, self.positions):
            pos = self.positions.get(symbol)
            if pos is not None:
                mark_price = float(bar.get("close", pos.entry_price))
                liq_price = self.apply_slippage(mark_price, -pos.direction)
                self._close_position(symbol, liq_price, timestamp, "liquidation")
