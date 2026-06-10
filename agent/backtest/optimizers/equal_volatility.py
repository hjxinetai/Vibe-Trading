"""等波动率（逆波动率）加权。

对低波动率资产赋予更高权重，使每个资产贡献相似的波动率。
"""

from typing import Any, Dict, List

import numpy as np
import pandas as pd

from backtest.optimizers.base import BaseOptimizer


class EqualVolatilityOptimizer(BaseOptimizer):
    """无需完整协方差模型的逆波动率权重。"""

    def _build_context(
        self, window: pd.DataFrame, active: List[str]
    ) -> "Dict[str, Any] | None":
        """滚动单资产波动率。

        Args:
            window: 收益率窗口。
            active: 活跃资产代码。

        Returns:
            包含 ``vols`` 的上下文，或 None。
        """
        vols = window.std()
        if vols.isna().any() or (vols < 1e-12).any():
            return None
        return {"vols": vols}

    def _calc_weights(self, ctx: Dict[str, Any]) -> np.ndarray:
        """逆波动率权重。"""
        inv_vol = 1.0 / ctx["vols"]
        return (inv_vol / inv_vol.sum()).values


def optimize(
    ret: pd.DataFrame,
    pos: pd.DataFrame,
    dates: pd.DatetimeIndex,
    lookback: int = 60,
) -> pd.DataFrame:
    """模块级入口：逆波动率调整后的持仓。"""
    return EqualVolatilityOptimizer(lookback=lookback).optimize(ret, pos, dates)
