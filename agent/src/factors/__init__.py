"""Alpha 动物园：4 个动物园（alpha101 / gtja191 / qlib158 / academic）× 约 450 个 alpha 因子。

面板格式约定和算子语义请参见 `docs/alpha-zoo/spec.md`。
"""

from src.factors.base import (
    Alpha,
    AlphaCompute,
    Market,
    decay_linear,
    delta,
    rank,
    safe_div,
    scale,
    signed_power,
    ts_argmax,
    ts_argmin,
    ts_corr,
    ts_cov,
    ts_max,
    ts_mean,
    ts_min,
    ts_rank,
    ts_std,
    vwap,
)

__all__ = [
    "Alpha",
    "AlphaCompute",
    "Market",
    "decay_linear",
    "delta",
    "rank",
    "safe_div",
    "scale",
    "signed_power",
    "ts_argmax",
    "ts_argmin",
    "ts_corr",
    "ts_cov",
    "ts_max",
    "ts_mean",
    "ts_min",
    "ts_rank",
    "ts_std",
    "vwap",
]
