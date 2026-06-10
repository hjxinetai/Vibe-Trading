"""A股（中国内地）回测引擎。

市场规则：
  - T+1：当日买入的股票不能当日卖出
  - 散户不允许融券做空
  - 涨跌停：主板 ±10%，创业板/科创板 ±20%，ST ±5%
  - 最小手数：100 股（零股只能卖出，不能买入）
  - 佣金：最低 ¥5，双边万2.5
  - 印花税：仅卖出方万5
  - 过户费：双边万0.1
"""

from __future__ import annotations

import pandas as pd

from backtest.engines.base import BaseEngine


class ChinaAEngine(BaseEngine):
    """A股市场引擎。

    配置键：
      - commission_rate: 默认 0.00025（万2.5）
      - commission_min: 默认 5.0（人民币）
      - stamp_tax: 默认 0.0005（万5，仅卖出）
      - transfer_fee: 默认 0.00001（万0.1）
      - slippage: 默认 0.001
    """

    def __init__(self, config: dict):
        config = {**config, "leverage": 1.0}  # A股：无杠杆
        super().__init__(config)
        self.commission_rate: float = config.get("commission_rate", 0.00025)
        self.commission_min: float = config.get("commission_min", 5.0)
        self.stamp_tax: float = config.get("stamp_tax", 0.0005)
        self.transfer_fee: float = config.get("transfer_fee", 0.00001)
        self.slippage_rate: float = config.get("slippage", 0.001)

    def can_execute(self, symbol: str, direction: int, bar: pd.Series) -> bool:
        """A股执行规则。

        Args:
            symbol: 股票代码（如 000001.SZ）。
            direction: 1（买入），-1（做空 — 始终被阻止），0（卖出/平仓）。
            bar: 当前 bar（需要 'close'、'pre_close' 或 'pct_chg'）。

        Returns:
            如果交易被允许则返回 True。
        """
        # 1. 禁止做空
        if direction == -1:
            return False

        # 2. T+1：当日买入的股票不能当日卖出
        if direction == 0:
            pos = self.positions.get(symbol)
            if pos is not None:
                bar_date = _bar_date(bar)
                entry_date = pos.entry_time.date() if hasattr(pos.entry_time, "date") else None
                if bar_date is not None and entry_date is not None and bar_date == entry_date:
                    return False

        # 3. 涨跌停检查
        pct_chg = _calc_pct_change(bar)
        if pct_chg is not None:
            limit = _price_limit(symbol)
            if direction == 1 and pct_chg >= limit - 0.001:
                return False  # 涨停：无法买入
            if direction == 0 and pct_chg <= -limit + 0.001:
                return False  # 跌停：无法卖出

        return True

    def round_size(self, raw_size: float, price: float) -> float:
        """向下取整到 100 股的整数倍。"""
        return max(int(raw_size / 100) * 100, 0)

    def calc_commission(self, size: float, price: float, _direction: int, is_open: bool) -> float:
        """A股费用结构：佣金 + 印花税（卖出）+ 过户费。

        ``_direction`` 当前未使用 — 保留用于未来不对称
        多空费率表（融资融券）。
        """
        notional = size * price
        # 佣金：万2.5，最低 ¥5
        comm = max(notional * self.commission_rate, self.commission_min)
        # 过户费：双边万0.1
        comm += notional * self.transfer_fee
        # 印花税：仅卖出万5
        if not is_open:
            comm += notional * self.stamp_tax
        return comm

    def apply_slippage(self, price: float, direction: int) -> float:
        """A股滑点（由于最小变动价位较小，滑点相对较小）。"""
        return price * (1 + direction * self.slippage_rate)


# ── 辅助函数 ──


def _bar_date(bar: pd.Series):
    """从 bar 中提取日期，兼容各种列名。"""
    for col in ("trade_date", "date"):
        if col in bar.index:
            val = bar[col]
            if hasattr(val, "date"):
                return val.date()
            try:
                return pd.Timestamp(val).date()
            except Exception:
                pass
    # 回退到 bar 的 name 属性（索引时间戳）
    if hasattr(bar, "name") and hasattr(bar.name, "date"):
        return bar.name.date()
    return None


# 注意：china_futures 和 global_futures 有优先使用
# settle/pre_settle（期货原生）的变体；请参阅那些模块中
# 期货专用的逻辑。
def _calc_pct_change(bar: pd.Series):
    """从 bar 数据计算价格涨跌幅。"""
    if "pct_chg" in bar.index:
        val = bar["pct_chg"]
        if pd.notna(val):
            return float(val) / 100.0  # tushare 的 pct_chg 以百分点为单位

    close = bar.get("close")
    pre_close = bar.get("pre_close")
    if close is not None and pre_close is not None and pre_close > 0:
        return (float(close) - float(pre_close)) / float(pre_close)
    return None


def _price_limit(symbol: str) -> float:
    """根据板块判断涨跌停幅度。

    Args:
        symbol: 股票代码（如 300001.SZ、688001.SH、000001.SZ）。

    Returns:
        涨跌停幅度（0.10、0.20 或 0.05）。
    """
    code = symbol.split(".")[0] if "." in symbol else symbol
    # 创业板（300xxx）/ 科创板（688xxx）：±20%
    if code.startswith("300") or code.startswith("688"):
        return 0.20
    # ST 股票：±5%（启发式：无法仅从代码完全识别）
    # 北交所（8xxxxx）：±30% — 简化为 0.30
    if code.startswith("8") and len(code) == 6:
        return 0.30
    # 主板：±10%
    return 0.10
