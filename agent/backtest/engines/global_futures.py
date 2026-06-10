"""全球期货回测引擎（CME / ICE / Eurex）。

市场规则：
  - 近乎 5x24（CME Globex：周日 17:00 - 周五 16:00 CT，每日暂停 16:00-17:00）
  - 保证金：初始 + 维持（交易所按合约设定）
  - 涨跌停：股指动态，商品固定
  - 合约乘数：按品种（ES=$50/点, CL=$1000/桶, GC=$100/盎司）
  - 佣金：按合约（典型每侧 $1-3）
  - 最小单位：1 手
  - 展期/到期：未建模（假设连续近月数据）
"""

from __future__ import annotations

import re

import pandas as pd

from backtest.engines.futures_base import FuturesBaseEngine


# ── 合约乘数（每点/每单位美元） ──

_MULTIPLIER: dict[str, float] = {
    # 股指（CME）
    "ES": 50, "NQ": 20, "YM": 5, "RTY": 50,
    # 微型股指
    "MES": 5, "MNQ": 2, "MYM": 0.5, "M2K": 5,
    # 能源（NYMEX）
    "CL": 1000, "NG": 10000, "RB": 42000, "HO": 42000,
    # 金属（COMEX）
    "GC": 100, "SI": 5000, "HG": 25000, "PL": 50, "PA": 100,
    # 微型金属
    "MGC": 10, "SIL": 1000,
    # 谷物（CBOT）
    "ZC": 50, "ZS": 50, "ZW": 50, "ZM": 100, "ZL": 600,
    # 债券（CBOT）
    "ZB": 1000, "ZN": 1000, "ZF": 1000, "ZT": 2000,
    # 货币（CME）
    "6E": 125000, "6J": 12500000, "6B": 62500, "6A": 100000, "6C": 100000,
    # 软商品（ICE）
    "KC": 37500, "SB": 112000, "CC": 10, "CT": 50000,
    # 畜牧（CME）
    "LE": 400, "HE": 400, "GF": 500,
    # Eurex
    "FESX": 10, "FDAX": 25, "FGBL": 1000,
}

# ── 每手保证金（近似美元，初始保证金） ──
# 参考表 — 未来用于追加保证金检查。尚未使用。

_MARGIN_PER_CONTRACT: dict[str, float] = {
    # 股指
    "ES": 12650, "NQ": 17600, "YM": 8800, "RTY": 6600,
    "MES": 1265, "MNQ": 1760,
    # 能源
    "CL": 6270, "NG": 3300,
    # 金属
    "GC": 9950, "SI": 11000, "HG": 4400, "PL": 3300,
    "MGC": 995,
    # 谷物
    "ZC": 1650, "ZS": 2200, "ZW": 1925,
    # 债券
    "ZB": 4400, "ZN": 2200, "ZF": 1375,
    # 货币
    "6E": 2475, "6J": 3300, "6B": 2750,
}

# ── 涨跌停（前结算价的比例） ──

_PRICE_LIMIT: dict[str, float] = {
    # 股指：7%（第一级），简化为单一级别
    "ES": 0.07, "NQ": 0.07, "YM": 0.07, "RTY": 0.07,
    "MES": 0.07, "MNQ": 0.07,
    # 能源：各异，CL 典型约 $10-15
    # 不易用百分比表示，大多数商品跳过
}

# ── 每手佣金（美元，单侧） ──

_COMMISSION_PER_CONTRACT: dict[str, float] = {
    "ES": 2.25, "NQ": 2.25, "YM": 2.25, "RTY": 2.25,
    "MES": 0.62, "MNQ": 0.62,
    "CL": 2.25, "NG": 2.25,
    "GC": 2.25, "SI": 2.25, "HG": 2.25,
    "MGC": 0.62,
    "ZC": 2.25, "ZS": 2.25, "ZW": 2.25,
    "ZB": 1.52, "ZN": 1.52, "ZF": 1.02,
    "6E": 2.25, "6J": 2.25, "6B": 2.25,
}
_DEFAULT_COMMISSION = 2.50


_MONTH_CODES = set("FGHJKMNQUVXZ")


def _extract_product(symbol: str) -> str:
    """从期货代码中提取品种代码。

    支持 CME 命名规范：
      - 品种 + 月份代码 + 年份：ESZ4, CLF25, GCM2025
      - 品种 + YYMM：CL2412, NQ2503
      - 品种.交易所：ES.CME
      - 裸品种：ES

    Args:
        symbol: 期货代码字符串。

    Returns:
        品种代码（如 'ES'、'CL'、'GC'）。
    """
    code = symbol.split(".")[0].upper()

    # 模式 1：品种 + 月份代码 + 年份（ESZ4, CLF25, GCM2025）
    m = re.match(r"([A-Z]{2,4})([FGHJKMNQUVXZ])(\d{1,4})$", code)
    if m:
        return m.group(1)

    # 模式 2：品种 + YYMM（NQ2503, CL2412）
    m = re.match(r"([A-Z]+)(\d{4})$", code)
    if m:
        return m.group(1)

    # 模式 3：裸品种或回退
    m = re.match(r"([A-Z]+)", code)
    return m.group(1) if m else code


class GlobalFuturesEngine(FuturesBaseEngine):
    """国际期货引擎（CME/CBOT/NYMEX/COMEX/ICE/Eurex）。

    配置键：
      - slippage: 默认 0.0003
      - commission_per_contract: 覆盖，默认因品种而异
    """

    def __init__(self, config: dict):
        # 杠杆：大多数期货保证金 5-15% → 7-20 倍杠杆。
        # 初始化时价格未知，因此使用合理的固定默认值。
        # 用户可通过 config["leverage"] 覆盖。
        leverage = config.get("leverage", 10.0)
        config = {**config, "leverage": leverage}
        super().__init__(config)
        self.slippage_rate: float = config.get("slippage", 0.0003)
        self._comm_override = config.get("commission_per_contract")

    def can_execute(self, symbol: str, direction: int, bar: pd.Series) -> bool:
        """全球期货：T+0，双向交易，股指执行涨跌停检查。

        Args:
            symbol: 期货代码。
            direction: 1（做多），-1（做空），0（平仓）。
            bar: 当前 bar 数据。

        Returns:
            如果允许则返回 True。
        """
        product = _extract_product(symbol)
        limit = _PRICE_LIMIT.get(product)
        if limit is None:
            return True  # 大多数商品无涨跌停

        pct_chg = _calc_pct_change(bar)
        if pct_chg is not None:
            if direction == 1 and pct_chg >= limit - 0.001:
                return False  # 涨停
            if direction == -1 and pct_chg <= -limit + 0.001:
                return False  # 跌停
            if direction == 0:
                pos = self.positions.get(symbol)
                if pos is not None:
                    if pos.direction == 1 and pct_chg <= -limit + 0.001:
                        return False
                    if pos.direction == -1 and pct_chg >= limit - 0.001:
                        return False
        return True

    def round_size(self, raw_size: float, price: float) -> float:
        """整数手，最小 1 手。"""
        return max(int(raw_size), 0)

    def calc_commission(self, size: float, price: float, _direction: int, is_open: bool) -> float:
        """按手固定佣金（使用 _active_symbol 查找品种）。

        ``_direction`` 未使用 — 保留用于未来做空头寸
        借券/融资不对称。
        """
        if self._comm_override is not None:
            return size * self._comm_override
        return self.calc_commission_for_symbol(self._active_symbol, size, price, is_open)

    def calc_commission_for_symbol(
        self, symbol: str, size: float, price: float, is_open: bool,
    ) -> float:
        """按品种计算佣金。

        Args:
            symbol: 期货代码。
            size: 合约数量。
            price: 成交价格（未使用 — 按手固定）。
            is_open: 开仓或平仓。

        Returns:
            美元佣金金额。
        """
        product = _extract_product(symbol)
        rate = _COMMISSION_PER_CONTRACT.get(product, _DEFAULT_COMMISSION)
        return size * rate

    def apply_slippage(self, price: float, direction: int) -> float:
        """流动性较好的全球期货滑点模型。"""
        return price * (1 + direction * self.slippage_rate)

    def get_contract_multiplier(self, symbol: str) -> float:
        """按品种的合约乘数。"""
        product = _extract_product(symbol)
        return float(_MULTIPLIER.get(product, 50))


# ── 辅助函数 ──


# 注意：china_a 仅使用 close/pre_close；china_futures 优先使用
# settle/pre_settle。此全球期货变体优先使用 close/pre_close，
# 因为 CME 数据源（yfinance/IB）提供的连续收盘价比结算价
# 更可靠。请参阅其他模块中的股票/中国期货等价实现。
def _calc_pct_change(bar: pd.Series):
    """计算 bar 价格涨跌幅。

    优先级：close/pre_close > settle/pre_settle > pct_chg。
    仅在价格字段缺失时回退到 pct_chg。
    """
    close = bar.get("close")
    pre_close = bar.get("pre_close")
    if close is not None and pre_close is not None and pre_close > 0:
        return (float(close) - float(pre_close)) / float(pre_close)

    settle = bar.get("settle")
    pre_settle = bar.get("pre_settle")
    if settle is not None and pre_settle is not None and pre_settle > 0:
        return (float(settle) - float(pre_settle)) / float(pre_settle)

    if "pct_chg" in bar.index:
        val = bar["pct_chg"]
        if pd.notna(val):
            raw = float(val)
            # 启发式：大于 1 的值可能是百分点
            return raw / 100.0 if abs(raw) > 1.0 else raw

    return None
