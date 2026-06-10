"""中国期货回测引擎。

市场规则（交易所层面，CFFEX / SHFE / DCE / ZCE / INE / GFEX）：
  - T+0：可当日开平仓（允许日内交易）
  - 保证金交易：5%~15%（按品种，交易所最低标准）
  - 涨跌停：股指 ±10%，国债 ±2%，商品 ±3%~8%
  - 手续费：按手固定或按名义金额费率（因品种而异）
  - 合约乘数：因品种而异（IF=300, rb=10, au=1000, ...）
  - 最小交易单位：1 手
  - 夜盘：21:00-02:30（因品种而异，bar 级模拟中不强制）
"""

from __future__ import annotations

import re

import pandas as pd

from backtest.engines.futures_base import FuturesBaseEngine


# ── 合约乘数查找表 ──

_MULTIPLIER: dict[str, int] = {
    # 股指期货（CFFEX）
    "IF": 300, "IC": 200, "IH": 300, "IM": 200,
    # 国债期货（CFFEX）
    "T": 10000, "TF": 10000, "TS": 20000, "TL": 10000,
    # 有色金属（SHFE）
    "au": 1000, "ag": 15, "cu": 5, "al": 5, "zn": 5,
    "pb": 5, "ni": 1, "sn": 1, "ss": 5,
    # 黑色系（SHFE / DCE）
    "rb": 10, "hc": 10, "i": 100, "j": 100, "jm": 60,
    # 能源（SHFE / INE）
    "sc": 1000, "fu": 10, "lu": 10, "bu": 10, "nr": 10,
    # 农产品（DCE）
    "c": 10, "cs": 10, "m": 10, "y": 10, "a": 10,
    "p": 10, "jd": 10, "lh": 16, "rr": 10, "pg": 20,
    # 农产品（ZCE）
    "CF": 5, "SR": 10, "TA": 5, "MA": 10, "AP": 10,
    "RM": 10, "OI": 10, "CJ": 5, "PK": 5, "CY": 5,
    # 化工（DCE / ZCE）
    "pp": 5, "l": 5, "v": 5, "eg": 10, "eb": 5,
    "PF": 5, "SA": 20, "FG": 20, "UR": 20,
    # GFEX
    "si": 5, "lc": 1,
}

# ── 保证金率（交易所最低标准） ──

_MARGIN_RATE: dict[str, float] = {
    # CFFEX 股指
    "IF": 0.12, "IC": 0.12, "IH": 0.12, "IM": 0.12,
    # CFFEX 国债
    "T": 0.03, "TF": 0.02, "TS": 0.015, "TL": 0.035,
    # SHFE 有色金属
    "au": 0.08, "ag": 0.09, "cu": 0.08, "al": 0.07,
    "zn": 0.08, "pb": 0.08, "ni": 0.12, "sn": 0.10, "ss": 0.08,
    # 黑色系
    "rb": 0.10, "hc": 0.10, "i": 0.12, "j": 0.12, "jm": 0.12,
    # 能源
    "sc": 0.10, "fu": 0.10, "lu": 0.10, "bu": 0.10,
    # 农产品
    "c": 0.07, "cs": 0.07, "m": 0.08, "y": 0.08, "a": 0.08,
    "p": 0.08, "jd": 0.08, "lh": 0.12,
    # 纺织/化工
    "CF": 0.07, "SR": 0.07, "TA": 0.07, "MA": 0.07,
    "pp": 0.07, "l": 0.07, "v": 0.07, "eg": 0.08,
    "SA": 0.08, "FG": 0.08, "UR": 0.08,
}

# ── 涨跌停（涨跌幅比例，相对结算价 ±） ──

_PRICE_LIMIT: dict[str, float] = {
    # CFFEX 股指 ±10%
    "IF": 0.10, "IC": 0.10, "IH": 0.10, "IM": 0.10,
    # CFFEX 国债 ±2%（简化）
    "T": 0.02, "TF": 0.012, "TS": 0.005, "TL": 0.035,
}
_DEFAULT_PRICE_LIMIT = 0.05  # 大多数商品 ±4%~7%，使用 5% 作为默认

# ── 手续费结构 ──
# ("rate", pct) = 按名义金额  |  ("fixed", amount_per_lot) = 按手

_COMMISSION: dict[str, tuple[str, float]] = {
    # CFFEX 股指：约名义金额的 0.0023%
    "IF": ("rate", 0.000023), "IC": ("rate", 0.000023),
    "IH": ("rate", 0.000023), "IM": ("rate", 0.000023),
    # CFFEX 国债
    "T": ("fixed", 3.0), "TF": ("fixed", 3.0), "TS": ("fixed", 3.0),
    # 有色金属
    "au": ("fixed", 10.0), "ag": ("fixed", 3.0), "cu": ("fixed", 5.0),
    "al": ("fixed", 3.0), "zn": ("fixed", 3.0), "ni": ("fixed", 3.0),
    # 黑色系
    "rb": ("rate", 0.0001), "hc": ("rate", 0.0001), "i": ("rate", 0.0001),
    "j": ("rate", 0.0001), "jm": ("rate", 0.0001),
    # 能源
    "sc": ("fixed", 20.0), "fu": ("rate", 0.00005),
    # 农产品
    "c": ("fixed", 1.2), "cs": ("fixed", 1.5), "m": ("fixed", 1.5),
    "y": ("fixed", 2.5), "a": ("fixed", 2.0), "p": ("fixed", 2.5),
    "jd": ("rate", 0.00015), "lh": ("rate", 0.0002),
    # 纺织/化工
    "CF": ("fixed", 4.3), "SR": ("fixed", 3.0), "TA": ("fixed", 3.0),
    "MA": ("fixed", 2.0), "pp": ("fixed", 1.0), "l": ("fixed", 1.0),
    "v": ("fixed", 1.0), "SA": ("fixed", 3.5), "FG": ("fixed", 3.0),
}
_DEFAULT_COMMISSION: tuple[str, float] = ("fixed", 5.0)


def _extract_product(symbol: str) -> str:
    """从期货代码中提取品种代码。

    示例：
        'IF2406.CFFEX' -> 'IF'
        'rb2410.SHFE'  -> 'rb'
        'au2412'       -> 'au'

    Args:
        symbol: 期货代码字符串。

    Returns:
        品种代码（如 'IF'、'rb'、'au'）。
    """
    code = symbol.split(".")[0]
    m = re.match(r"([A-Za-z]+)", code)
    return m.group(1) if m else code


class ChinaFuturesEngine(FuturesBaseEngine):
    """覆盖 CFFEX / SHFE / DCE / ZCE / INE / GFEX 的中国期货引擎。

    配置键：
      - slippage: 默认 0.0005
      - margin_rate_override: 覆盖所有品种的保证金率
      - commission_override: 覆盖所有品种的手续费
    """

    def __init__(self, config: dict):
        # 从第一个代码的保证金率推导杠杆，或使用配置覆盖
        margin_override = config.get("margin_rate_override")
        if margin_override:
            leverage = 1.0 / margin_override
        else:
            codes = config.get("codes", [])
            if codes:
                product = _extract_product(codes[0])
                mr = _MARGIN_RATE.get(product, 0.10)
                leverage = 1.0 / mr
            else:
                leverage = 10.0  # 约 10% 保证金默认值
        config = {**config, "leverage": leverage}
        super().__init__(config)
        self.slippage_rate: float = config.get("slippage", 0.0005)
        self._commission_override = config.get("commission_override")

    def can_execute(self, symbol: str, direction: int, bar: pd.Series) -> bool:
        """中国期货：T+0，双向交易，执行涨跌停检查。

        Args:
            symbol: 期货代码。
            direction: 1（做多），-1（做空），0（平仓）。
            bar: 当前 bar 数据。

        Returns:
            如果允许则返回 True。
        """
        # T+0：无当日卖出限制
        # 多空均可

        # 涨跌停检查
        pct_chg = _calc_pct_change(bar)
        if pct_chg is not None:
            product = _extract_product(symbol)
            limit = _PRICE_LIMIT.get(product, _DEFAULT_PRICE_LIMIT)
            if direction == 1 and pct_chg >= limit - 0.001:
                return False  # 涨停：无法开多/买入
            if direction == -1 and pct_chg <= -limit + 0.001:
                return False  # 跌停：无法开空
            if direction == 0:
                pos = self.positions.get(symbol)
                if pos is not None:
                    # 跌停无法平多，涨停无法平空
                    if pos.direction == 1 and pct_chg <= -limit + 0.001:
                        return False
                    if pos.direction == -1 and pct_chg >= limit - 0.001:
                        return False
        return True

    def round_size(self, raw_size: float, price: float) -> float:
        """最小 1 手，仅整数手。"""
        return max(int(raw_size), 0)

    def calc_commission(self, size: float, price: float, _direction: int, is_open: bool) -> float:
        """手续费因品种而异：按手固定或按名义金额比例。

        ``_direction`` 未使用 — 保留用于未来开平仓费率
        不对称（部分品种平今费率不同）。
        """
        if self._commission_override is not None:
            return size * price * self._commission_override
        return self.calc_commission_for_symbol(self._active_symbol, size, price, is_open)

    def calc_commission_for_symbol(
        self, symbol: str, size: float, price: float, is_open: bool,
    ) -> float:
        """按品种计算手续费。

        Args:
            symbol: 期货代码。
            size: 合约数量。
            price: 成交价格。
            is_open: True 为开仓交易。

        Returns:
            人民币手续费金额。
        """
        product = _extract_product(symbol)
        mode, value = _COMMISSION.get(product, _DEFAULT_COMMISSION)
        cm = _MULTIPLIER.get(product, 10)
        if mode == "rate":
            return size * price * cm * value
        return size * value

    def apply_slippage(self, price: float, direction: int) -> float:
        """期货滑点。"""
        return price * (1 + direction * self.slippage_rate)

    def get_contract_multiplier(self, symbol: str) -> float:
        """从品种代码查找合约乘数。"""
        product = _extract_product(symbol)
        return float(_MULTIPLIER.get(product, 10))

    def get_margin_rate(self, symbol: str) -> float:
        """查找品种的交易所保证金率。

        Args:
            symbol: 期货代码。

        Returns:
            保证金率（如 0.10 表示 10%）。
        """
        product = _extract_product(symbol)
        return _MARGIN_RATE.get(product, 0.10)


# ── 辅助函数 ──


# 注意：china_a 仅使用 close/pre_close；global_futures 优先使用
# close/pre_close 再用 settle。此中国期货变体优先使用
# settle/pre_settle，因为 tushare 将结算价作为国内合约的
# 标准日价格。请参阅其他模块中的股票/全球期货等价实现。
def _calc_pct_change(bar: pd.Series):
    """计算 bar 价格涨跌幅。

    优先级：settle/pre_settle（期货原生）> close/pre_close > pct_chg。
    tushare 的 pct_chg 始终以百分点为单位（0.5 = 0.5%）。
    """
    # 优先使用结算价（对期货无歧义）
    settle = bar.get("settle")
    pre_settle = bar.get("pre_settle")
    if settle is not None and pre_settle is not None and pre_settle > 0:
        return (float(settle) - float(pre_settle)) / float(pre_settle)

    close = bar.get("close")
    pre_close = bar.get("pre_close")
    if close is not None and pre_close is not None and pre_close > 0:
        return (float(close) - float(pre_close)) / float(pre_close)

    # tushare 的 pct_chg 以百分点为单位（如 0.5 = 0.5%）
    if "pct_chg" in bar.index:
        val = bar["pct_chg"]
        if pd.notna(val):
            return float(val) / 100.0

    return None
