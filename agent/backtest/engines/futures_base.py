"""所有期货引擎的基类。

在 BaseEngine 之上增加合约乘数感知。
仅期货引擎继承此类；股票/加密货币/外汇直接使用 BaseEngine。

乘数影响：
  - 盈亏：direction * size * multiplier * (exit - entry)
  - 保证金：size * price * multiplier / leverage
  - 仓位计算：target_notional / (price * multiplier)
"""

from __future__ import annotations

from abc import abstractmethod

from backtest.engines.base import BaseEngine


class FuturesBaseEngine(BaseEngine):
    """支持合约乘数的 BaseEngine。

    子类除了标准市场规则方法外，
    还必须实现 ``get_contract_multiplier(symbol)``。
    """

    @abstractmethod
    def get_contract_multiplier(self, symbol: str) -> float:
        """品种的合约乘数。

        Args:
            symbol: 期货代码（如 'IF2406.CFFEX'、'ESZ4'）。

        Returns:
            点数到货币的乘数（如 IF=300, ES=50）。
        """

    # ── 覆盖盈亏 / 保证金 / 仓位计算以包含乘数 ──

    def _calc_pnl(
        self, symbol: str, direction: int, size: float,
        entry_price: float, exit_price: float,
    ) -> float:
        cm = self.get_contract_multiplier(symbol)
        return direction * size * cm * (exit_price - entry_price)

    def _calc_margin(
        self, symbol: str, size: float, price: float, leverage: float,
    ) -> float:
        cm = self.get_contract_multiplier(symbol)
        return size * price * cm / leverage

    def _calc_raw_size(
        self, symbol: str, target_notional: float, price: float,
    ) -> float:
        cm = self.get_contract_multiplier(symbol)
        return target_notional / (price * cm)
