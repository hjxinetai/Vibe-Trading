"""回测引擎的共享数据模型。

仓位、交易和权益快照的不可变数据类。
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class Position:
    """单个品种的未平仓仓位。

    Args:
        symbol: 品种标识符。
        direction: 1 为做多，-1 为做空。
        entry_price: 入场成交价格。
        entry_time: 仓位开仓时间戳。
        size: 股数/币数。
        leverage: 有效杠杆（现货/股票为 1）。
        entry_bar_idx: 入场时在日期数组中的索引（用于 holding_bars）。
        entry_commission: 入场时支付的佣金。
    """

    symbol: str
    direction: int
    entry_price: float
    entry_time: pd.Timestamp
    size: float
    leverage: float = 1.0
    entry_bar_idx: int = 0
    entry_commission: float = 0.0


@dataclass(frozen=True)
class TradeRecord:
    """已完成的往返交易。

    Args:
        symbol: 品种标识符。
        direction: 1 为做多，-1 为做空。
        entry_price: 入场成交价格。
        exit_price: 出场成交价格。
        entry_time: 入场时间戳。
        exit_time: 出场时间戳。
        size: 交易的股数/币数。
        leverage: 有效杠杆。
        pnl: 已实现盈亏（现金计）。
        pnl_pct: 已实现盈亏占保证金百分比。
        exit_reason: 平仓原因（signal / liquidation / end_of_backtest）。
        holding_bars: 持有的 bar 数。
        commission: 总佣金（入场 + 出场）。
    """

    symbol: str
    direction: int
    entry_price: float
    exit_price: float
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    size: float
    leverage: float
    pnl: float
    pnl_pct: float
    exit_reason: str
    holding_bars: int
    commission: float


@dataclass(frozen=True)
class EquitySnapshot:
    """单一时间点的组合状态。

    Args:
        timestamp: bar 时间戳。
        capital: 可用现金。
        unrealized: 所有仓位的未实现盈亏总额。
        equity: capital + margin_in_use + unrealized。
        positions: 未平仓仓位数。
    """

    timestamp: pd.Timestamp
    capital: float
    unrealized: float
    equity: float
    positions: int
