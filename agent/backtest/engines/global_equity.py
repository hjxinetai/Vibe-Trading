"""全球股票（美国 / 香港）回测引擎。

市场规则：
  美国：
    - T+0，允许做多/做空
    - 零佣金（零售券商）
    - 支持碎股（取整到 0.01）
    - 低滑点（高流动性）
  香港：
    - T+0，允许做多/做空
    - 印花税 0.1% 双边 + 征费
    - 手数取整（简化为 100 股）
    - 滑点高于美国
"""

from __future__ import annotations

import pandas as pd

from backtest.engines.base import BaseEngine


class GlobalEquityEngine(BaseEngine):
    """美国 / 香港股票引擎，通过 *market* 参数选择。

    配置键：
      - slippage_us: 默认 0.0005
      - slippage_hk: 默认 0.001
      - hk_stamp_tax: 默认 0.001（0.1% 双边）
      - hk_commission: 默认 0.00015（万1.5）
      - hk_levy: 默认 0.0000565（SFC + FRC）
      - hk_settlement: 默认 0.00002（CCASS）
    """

    def __init__(self, config: dict, market: str = "us"):
        config = {**config, "leverage": config.get("leverage", 1.0)}
        super().__init__(config)
        self.market = market

        # 美国默认值
        self.slippage_us: float = config.get("slippage_us", 0.0005)
        # 香港默认值
        self.slippage_hk: float = config.get("slippage_hk", 0.001)
        self.hk_stamp_tax: float = config.get("hk_stamp_tax", 0.001)
        self.hk_commission: float = config.get("hk_commission", 0.00015)
        self.hk_levy: float = config.get("hk_levy", 0.0000565)
        self.hk_settlement: float = config.get("hk_settlement", 0.00002)

    def can_execute(self, symbol: str, direction: int, bar: pd.Series) -> bool:
        """美国/香港：T+0，双向均允许。"""
        return True

    def round_size(self, raw_size: float, price: float) -> float:
        """美国：碎股（0.01）。香港：100 股整数倍。"""
        if self.market == "hk":
            return max(int(raw_size / 100) * 100, 0)
        return round(max(raw_size, 0.0), 2)

    def calc_commission(self, size: float, price: float, _direction: int, is_open: bool) -> float:
        """美国：零佣金。香港：印花税 + 征费。

        ``_direction`` 未使用 — 保留用于未来融券费用
       （美国 Reg-T 保证金、香港 SBL 成本）。
        """
        if self.market == "hk":
            notional = size * price
            comm = notional * self.hk_commission       # 券商佣金
            comm += notional * self.hk_stamp_tax       # 印花税双边
            comm += notional * self.hk_levy            # SFC + FRC 征费
            comm += notional * self.hk_settlement      # CCASS 结算费
            return comm
        # 美国：零佣金（SEC 费用可忽略）
        return 0.0

    def apply_slippage(self, price: float, direction: int) -> float:
        """美国：低滑点。香港：中等滑点。"""
        rate = self.slippage_hk if self.market == "hk" else self.slippage_us
        return price * (1 + direction * rate)
