"""复合跨市场回测引擎。

管理跨多个市场引擎的共享资金池。
子引擎作为无状态的"规则手册"用于市场特定
计算（佣金、滑点、手数取整等）。
所有状态（资金、仓位、交易）存储在 CompositeEngine 中。
"""

from __future__ import annotations

from typing import Dict, List

import pandas as pd

from backtest.engines.base import BaseEngine
from backtest.engines._market_hooks import (
    _detect_market,
    _is_china_futures,
    calc_crypto_funding_fee,
    check_crypto_liquidation,
    calc_forex_swap,
)


def _build_rule_engines(config: dict, codes: List[str]) -> Dict[str, BaseEngine]:
    """为检测到的每种市场类型实例化一个子引擎。"""
    markets = {_detect_market(c) for c in codes}
    engines: Dict[str, BaseEngine] = {}

    for market in markets:
        if market == "a_share":
            from backtest.engines.china_a import ChinaAEngine
            engines["a_share"] = ChinaAEngine(config)
        elif market == "us_equity":
            from backtest.engines.global_equity import GlobalEquityEngine
            engines["us_equity"] = GlobalEquityEngine(config, market="us")
        elif market == "hk_equity":
            from backtest.engines.global_equity import GlobalEquityEngine
            engines["hk_equity"] = GlobalEquityEngine(config, market="hk")
        elif market == "crypto":
            from backtest.engines.crypto import CryptoEngine
            engines["crypto"] = CryptoEngine(config)
        elif market == "forex":
            from backtest.engines.forex import ForexEngine
            engines["forex"] = ForexEngine(config)
        elif market == "futures":
            china = any(
                _is_china_futures(c) for c in codes if _detect_market(c) == "futures"
            )
            if china:
                from backtest.engines.china_futures import ChinaFuturesEngine
                engines["futures"] = ChinaFuturesEngine(config)
            else:
                from backtest.engines.global_futures import GlobalFuturesEngine
                engines["futures"] = GlobalFuturesEngine(config)

    return engines


class CompositeEngine(BaseEngine):
    """共享资金池的跨市场引擎。

    子引擎是无状态的规则提供者。所有仓位、资金
    和交易存储在此处（继承自 BaseEngine）。

    Args:
        config: 回测配置字典。
        codes: 跨越多个市场的品种代码列表。
    """

    def __init__(self, config: dict, codes: List[str]):
        super().__init__(config)

        # 构建品种 -> 市场映射
        self._symbol_market: Dict[str, str] = {c: _detect_market(c) for c in codes}

        # 构建子引擎（每种市场类型一个）
        self._rule_engines = _build_rule_engines(config, codes)

        # 加密货币去重状态（由 CompositeEngine 拥有，而非子引擎）
        self._funding_applied: set = set()
        self._funding_daily_done: set = set()

        # 外汇去重状态
        self._last_swap_dates: dict = {}

    def _rule_for(self, symbol: str) -> BaseEngine:
        """获取为该品种提供规则的子引擎。"""
        market = self._symbol_market.get(symbol, "a_share")
        return self._rule_engines[market]

    # ── 无状态方法分派 ──

    def can_execute(self, symbol: str, direction: int, bar: pd.Series) -> bool:
        """市场规则检查，含 A 股 T+1 拦截器。"""
        market = self._symbol_market.get(symbol, "a_share")

        # T+1：在此拦截，因为子引擎无法访问共享仓位
        if market == "a_share" and direction == 0:
            pos = self.positions.get(symbol)
            if pos is not None:
                bar_date = None
                if hasattr(bar, "name") and hasattr(bar.name, "date"):
                    bar_date = bar.name.date()
                entry_date = (
                    pos.entry_time.date()
                    if hasattr(pos.entry_time, "date")
                    else None
                )
                if bar_date and entry_date and bar_date == entry_date:
                    return False

        # 委托剩余检查（涨跌停、禁止做空等）
        return self._rule_for(symbol).can_execute(symbol, direction, bar)

    def round_size(self, raw_size: float, price: float) -> float:
        """委托给活跃品种的子引擎。"""
        return self._rule_for(self._active_symbol).round_size(raw_size, price)

    def calc_commission(
        self, size: float, price: float, direction: int, is_open: bool,
    ) -> float:
        """委托给活跃品种的子引擎。"""
        return self._rule_for(self._active_symbol).calc_commission(
            size, price, direction, is_open,
        )

    def apply_slippage(self, price: float, direction: int) -> float:
        """委托给活跃品种的子引擎。"""
        sub = self._rule_for(self._active_symbol)
        # ForexEngine 需要在子引擎上设置 _active_symbol
        sub._active_symbol = self._active_symbol
        return sub.apply_slippage(price, direction)

    # ── 盈亏 / 保证金分派（按品种路由，而非 _active_symbol） ──

    def _calc_pnl(
        self, symbol: str, direction: int, size: float,
        entry_price: float, exit_price: float,
    ) -> float:
        return self._rule_for(symbol)._calc_pnl(
            symbol, direction, size, entry_price, exit_price,
        )

    def _calc_margin(
        self, symbol: str, size: float, price: float, leverage: float,
    ) -> float:
        return self._rule_for(symbol)._calc_margin(symbol, size, price, leverage)

    def _calc_raw_size(
        self, symbol: str, target_notional: float, price: float,
    ) -> float:
        return self._rule_for(symbol)._calc_raw_size(symbol, target_notional, price)

    # ── 有状态钩子（直接实现，不分派） ──

    def on_bar(self, symbol: str, bar: pd.Series, timestamp: pd.Timestamp) -> None:
        """按市场类型分派的每 bar 钩子。"""
        market = self._symbol_market.get(symbol)

        if market == "crypto":
            crypto_sub = self._rule_engines["crypto"]
            fee = calc_crypto_funding_fee(
                symbol, bar, timestamp, self.positions,
                crypto_sub.funding_rate,
                self._funding_applied, self._funding_daily_done,
            )
            self.capital -= fee

            if check_crypto_liquidation(symbol, bar, self.positions):
                pos = self.positions.get(symbol)
                if pos is not None:
                    mark_price = float(bar.get("close", pos.entry_price))
                    liq_price = crypto_sub.apply_slippage(mark_price, -pos.direction)
                    self._close_position(symbol, liq_price, timestamp, "liquidation")

        elif market == "forex":
            forex_sub = self._rule_engines["forex"]
            if forex_sub.swap_enabled:
                swap = calc_forex_swap(
                    symbol, timestamp, self.positions,
                    forex_sub.lot_size, self._last_swap_dates,
                )
                self.capital += swap
