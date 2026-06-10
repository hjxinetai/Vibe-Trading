"""组合优化器的共享基类。

处理预处理、滚动协方差窗口和权重标准化；
子类实现 ``_calc_weights``。
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, List

import numpy as np
import pandas as pd


class BaseOptimizer(ABC):
    """抽象组合优化器。

    子类实现 ``_calc_weights``；基类处理：
    - 活跃资产选择
    - 滚动窗口切片与合理性检查
    - 协方差矩阵 + NaN 检查
    - 应用权重时保留信号符号

    Attributes:
        lookback: 协方差/均值计算的回溯天数。
        params: 子类的额外关键字参数。
    """

    def __init__(self, lookback: int = 60, **kwargs: Any) -> None:
        self.lookback = lookback
        self.params = kwargs

    # ------------------------------------------------------------------
    # 公共入口
    # ------------------------------------------------------------------

    def optimize(
        self,
        ret: pd.DataFrame,
        pos: pd.DataFrame,
        dates: pd.DatetimeIndex,
    ) -> pd.DataFrame:
        """将优化器应用于持仓权重。

        Args:
            ret: 收益率矩阵 (dates x codes)。
            pos: 原始信号持仓。
            dates: 与 ``pos`` 对齐的日期索引。

        Returns:
            调整后的持仓矩阵（未按金额标准化）。
        """
        codes = pos.columns.tolist()
        if len(codes) <= 1:
            return pos

        result = pos.copy()
        for i, dt in enumerate(dates):
            active = [c for c in codes if abs(pos.at[dt, c]) > 1e-9]
            if not active or i < self.lookback:
                continue

            window = ret.loc[:dt, active].tail(self.lookback)
            if len(window) < max(self.lookback // 2, 5):
                continue

            ctx = self._build_context(window, active)
            if ctx is None:
                continue

            weights = self._calc_weights(ctx)
            if weights is None or len(weights) != len(active):
                continue

            for j, c in enumerate(active):
                sign = np.sign(pos.at[dt, c])
                result.at[dt, c] = sign * weights[j]

        return result

    # ------------------------------------------------------------------
    # 钩子
    # ------------------------------------------------------------------

    def _build_context(
        self, window: pd.DataFrame, active: List[str]
    ) -> "Dict[str, Any] | None":
        """为 ``_calc_weights`` 构建上下文字典。

        默认：仅协方差。可重写以添加均值、波动率等。
        返回 None 以跳过该日期。

        Args:
            window: 活跃资产的收益率窗口。
            active: 活跃资产代码。

        Returns:
            至少包含 ``cov`` 的上下文字典，或 None。
        """
        cov = window.cov().values
        if np.isnan(cov).any():
            return None
        return {"cov": cov}

    # ------------------------------------------------------------------
    # 子类 API
    # ------------------------------------------------------------------

    @abstractmethod
    def _calc_weights(self, ctx: Dict[str, Any]) -> np.ndarray:
        """从上下文计算目标权重。

        Args:
            ctx: 来自 ``_build_context`` 的字典。

        Returns:
            权重向量 (n,)，总和为 1。
        """

    # ------------------------------------------------------------------
    # 工具方法
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize(w: np.ndarray) -> np.ndarray:
        """将非负权重标准化为总和为 1。"""
        w = np.maximum(w, 0.0)
        s = w.sum()
        if s > 1e-12:
            return w / s
        return np.ones(len(w)) / len(w)

    @staticmethod
    def _equal_weight(n: int) -> np.ndarray:
        """n 个资产的等权重。"""
        if n == 0:
            return np.array([])
        return np.ones(n) / n
