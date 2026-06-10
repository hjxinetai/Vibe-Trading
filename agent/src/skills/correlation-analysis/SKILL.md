---
name: correlation-analysis
description: 相关性与协整分析——共动发现、深度收益相关性分析、行业聚类、已实现相关性、Engle-Granger / Johansen 协整、半衰期、Kalman 动态对冲比率、跨市场联动分析及配对交易信号生成
category: analysis
---

# 相关性与协整分析

## 概述

相关性分析是配对交易、组合构建和风险管理的基础工具。本技能涵盖四种分析模式（共动发现/收益相关性深度分析/行业聚类/已实现相关性）、完整的协整检验框架、跨市场联动分析，以及从分析到配对交易信号的完整工作流。

---

## 模式 1：共动发现

**使用场景**：给定目标资产，在资产池中扫描高相关资产，构建具有相似行业或因子敞口的候选池，用于配对交易或替代标的识别。

### 工作流

```
1. 获取目标资产和 N 个候选资产的日收益率序列
2. 计算目标资产与每个候选资产之间的 Pearson / Spearman 相关性
3. 按相关性降序排列，保留 Top-K（通常 K=10-20）
4. 对 Top-K 集合运行协整检验，保留具有真实长期均衡关系的配对
5. 输出候选池和相关性摘要
```

```python
import pandas as pd
import numpy as np
from scipy.stats import pearsonr, spearmanr

def scan_correlated_assets(
    target_returns: pd.Series,
    universe_returns: pd.DataFrame,
    top_k: int = 20,
    min_corr: float = 0.5,
    method: str = "pearson",
) -> pd.DataFrame:
    """扫描与目标资产高度相关的资产。

    Args:
        target_returns: 目标资产的日收益率序列
        universe_returns: 候选资产池收益率矩阵，列为代码
        top_k: 返回的顶级候选数量
        min_corr: 最小绝对相关性阈值
        method: "pearson" 或 "spearman"

    Returns:
        包含 symbol / corr / p_value / rank 的 DataFrame
    """
    aligned = universe_returns.dropna(axis=1, how="any")
    aligned, target_aligned = aligned.align(target_returns, join="inner", axis=0)

    results = []
    for col in aligned.columns:
        if method == "spearman":
            corr, p = spearmanr(target_aligned, aligned[col])
        else:
            corr, p = pearsonr(target_aligned, aligned[col])
        results.append({"symbol": col, "corr": corr, "p_value": p})

    df = pd.DataFrame(results)
    df = df[df["corr"].abs() >= min_corr].sort_values("corr", ascending=False)
    df["rank"] = range(1, len(df) + 1)
    return df.head(top_k).reset_index(drop=True)
```

**筛选指引：**

| 相关性 | 结论 | 后续操作 |
|---------|------|---------|
| > 0.8 | 强同向共动 | 送入协整检验队列 |
| 0.6 - 0.8 | 中度共动 | 协整前检查行业/因子一致性 |
| < 0.6 | 弱相关 | 通常不适合配对交易 |
| 负值且 < -0.6 | 强反向共动 | 可用于对冲组合，但需注意价差方向 |

---

## 模式 2：深度收益相关性分析

**使用场景**：对两个资产进行完整的双变量相关性研究，包括多种相关系数、Beta / R²、滚动相关性和价差 Z-Score。

### 核心指标

```python
import statsmodels.api as sm
from scipy.stats import pearsonr, spearmanr, kendalltau

def bivariate_correlation_analysis(
    y: pd.Series,
    x: pd.Series,
    rolling_window: int = 60,
) -> dict:
    """对两个资产进行深度相关性分析。

    Args:
        y: 资产 A 的日收益率序列
        x: 资产 B 的日收益率序列
        rolling_window: 滚动窗口长度（交易日）

    Returns:
        相关性统计字典
    """
    # 对齐两个序列
    df = pd.concat([y.rename("y"), x.rename("x")], axis=1).dropna()
    y_clean, x_clean = df["y"], df["x"]

    # 静态相关性
    pearson_r, pearson_p = pearsonr(y_clean, x_clean)
    spearman_r, spearman_p = spearmanr(y_clean, x_clean)
    kendall_r, kendall_p = kendalltau(y_clean, x_clean)

    # OLS：y = α + β·x
    x_const = sm.add_constant(x_clean)
    ols = sm.OLS(y_clean, x_const).fit()
    beta = ols.params["x"]
    alpha = ols.params["const"]
    r_squared = ols.rsquared

    # 滚动 Pearson 相关性
    rolling_corr = y_clean.rolling(rolling_window).corr(x_clean)

    # 使用对冲比率计算价差和 Z-Score
    spread = y_clean - beta * x_clean
    spread_mean = spread.rolling(rolling_window).mean()
    spread_std = spread.rolling(rolling_window).std()
    z_score = (spread - spread_mean) / spread_std

    return {
        "pearson": {"r": round(pearson_r, 4), "p": round(pearson_p, 6)},
        "spearman": {"r": round(spearman_r, 4), "p": round(spearman_p, 6)},
        "kendall": {"r": round(kendall_r, 4), "p": round(kendall_p, 6)},
        "beta": round(beta, 4),
        "alpha": round(alpha, 6),
        "r_squared": round(r_squared, 4),
        "rolling_corr": rolling_corr,
        "spread": spread,
        "z_score": z_score,
        "spread_mean": spread_mean,
        "spread_std": spread_std,
    }
```

### 相关系数选择指南

| 系数 | 假设 | 最佳使用场景 | 不适用情况 |
|------|------|---------|--------|
| Pearson | 线性、近似正态 | 收益率序列 | 重尾/大量异常值 |
| Spearman | 单调关系 | 排名/分位数分析，大量异常值 | 当数值大小信息重要时 |
| Kendall | 顺序一致性 | 小样本，未知分布 | 大样本因计算较慢 |

**金融实践规则**：通常报告三个系数。如果 Pearson 和 Spearman 差异超过 0.1，关系可能是非线性或重尾的，Spearman 应赋予更多权重。

---

## 模式 3：行业聚类

**使用场景**：对 N 个资产的相关性矩阵进行层次聚类，发现行业结构，检查组合分散化，识别相似资产。

```python
import numpy as np
import pandas as pd
from scipy.cluster.hierarchy import linkage, dendrogram, fcluster
from scipy.spatial.distance import squareform
import matplotlib.pyplot as plt
import seaborn as sns

def sector_clustering(
    returns: pd.DataFrame,
    method: str = "ward",
    n_clusters: int = 5,
    figsize: tuple = (12, 10),
) -> dict:
    """运行行业聚类分析。

    Args:
        returns: 多资产日收益率矩阵，列为代码
        method: 联结方法："ward" / "complete" / "average"
        n_clusters: 目标聚类数
        figsize: 热力图大小

    Returns:
        包含相关性矩阵、聚类标签和图形对象的字典
    """
    # 1. 相关性矩阵
    corr_matrix = returns.corr(method="pearson")

    # 2. 距离矩阵，距离 = 1 - |相关性|
    distance_matrix = 1 - corr_matrix.abs()
    condensed = squareform(distance_matrix.values, checks=False)

    # 3. 层次聚类
    linkage_matrix = linkage(condensed, method=method)
    labels = fcluster(linkage_matrix, n_clusters, criterion="maxclust")
    cluster_df = pd.DataFrame({"symbol": corr_matrix.columns, "cluster": labels})

    # 4. 按聚类排序的热力图
    order = cluster_df.sort_values("cluster").index
    sorted_corr = corr_matrix.iloc[order, order]

    fig_heatmap, ax = plt.subplots(figsize=figsize)
    sns.heatmap(
        sorted_corr,
        cmap="RdYlGn",
        center=0,
        vmin=-1,
        vmax=1,
        annot=len(corr_matrix) <= 20,
        fmt=".2f",
        ax=ax,
        cbar_kws={"label": "Pearson 相关性"},
    )
    ax.set_title(f"相关性热力图（{method.upper()} 聚类排序）")

    # 5. 树状图
    fig_dendro, ax2 = plt.subplots(figsize=(figsize[0], 6))
    dendrogram(
        linkage_matrix,
        labels=list(corr_matrix.columns),
        ax=ax2,
        leaf_rotation=90,
        color_threshold=0,
    )
    ax2.set_title(f"层次树状图（{method.upper()} 联结）")
    ax2.set_ylabel("距离")

    return {
        "corr_matrix": corr_matrix,
        "cluster_labels": cluster_df,
        "linkage_matrix": linkage_matrix,
        "fig_heatmap": fig_heatmap,
        "fig_dendrogram": fig_dendro,
        "n_clusters": n_clusters,
    }
```

### 三种联结方法比较

| 方法 | 特点 | 最佳使用场景 | 弱点 |
|------|------|---------|------|
| Ward | 最小化簇内方差，产生紧凑聚类 | **默认推荐**，股票行业发现 | 对球形聚类效果最好，不规则形状较弱 |
| Complete | 使用最大成对距离，保守 | 需要高簇内相似性时 | 可能产生细长聚类 |
| Average | 使用平均距离，折中方案 | 紧凑性非首要优先的一般分析 | 对噪声敏感 |

---

## 模式 4：已实现相关性

**使用场景**：计算滚动相关性时间序列，按市场体制（牛市/熊市/高波动率）分析条件相关性，发现相关性的动态演变。

```python
def realized_correlation(
    y: pd.Series,
    x: pd.Series,
    benchmark: pd.Series,
    windows: list = [20, 60, 120],
    vol_window: int = 20,
    vol_threshold: float = 1.5,
) -> dict:
    """滚动已实现相关性加体制条件相关性。

    Args:
        y, x: 两个资产的日收益率序列
        benchmark: 用于体制标记的基准指数日收益率序列
        windows: 滚动窗口列表（交易日）
        vol_window: 波动率窗口
        vol_threshold: 高波动阈值，为平均波动率的倍数

    Returns:
        滚动相关性序列和条件相关性摘要
    """
    df = pd.concat([y.rename("y"), x.rename("x"),
                    benchmark.rename("bm")], axis=1).dropna()

    # 滚动相关性时间序列
    rolling_corrs = {}
    for w in windows:
        rolling_corrs[f"roll_{w}d"] = df["y"].rolling(w).corr(df["x"])

    # 体制标签
    bm_ret_252 = df["bm"].rolling(252).mean()
    bm_vol = df["bm"].rolling(vol_window).std()
    bm_vol_mean = bm_vol.rolling(252).mean()

    df["regime"] = "sideways"
    df.loc[df["bm"] > bm_ret_252, "regime"] = "bull"
    df.loc[df["bm"] < -bm_ret_252.abs(), "regime"] = "bear"
    df.loc[bm_vol > bm_vol_mean * vol_threshold, "regime"] = "high_vol"

    # 条件相关性
    cond_corr = {}
    for regime in ["bull", "bear", "sideways", "high_vol"]:
        mask = df["regime"] == regime
        if mask.sum() >= 30:
            r, p = pearsonr(df.loc[mask, "y"], df.loc[mask, "x"])
            cond_corr[regime] = {"corr": round(r, 4), "p": round(p, 6), "n": int(mask.sum())}
        else:
            cond_corr[regime] = {"corr": None, "p": None, "n": int(mask.sum())}

    return {
        "rolling_corrs": pd.DataFrame(rolling_corrs),
        "regime_labels": df["regime"],
        "conditional_corr": cond_corr,
    }
```

### 不同市场体制下的典型相关性表现

| 市场体制 | 股票-股票相关性 | 股票-债券相关性 | A 股特征 |
|---------|---------|---------|--------|
| 牛市 | 中等（0.4-0.6） | 低或负 | 小盘股倾向于同向强联动 |
| 熊市 | **高（0.7-0.9）** | 负（避险效应） | 普遍抛售，相关性急升 |
| 高波动率 | **极高（0.8+）** | 负 | 危机中相关性常趋近 1 |
| 横盘 | 低（0.2-0.4） | 接近零 | 个股分化加大，配对交易理想 |

---

## 协整分析

相关性衡量共动程度。协整衡量是否存在**长期均衡关系**。高相关性不保证协整，低相关性也不排除协整。

### Engle-Granger 两步法

适用于双变量配对，快速直观。

```python
from statsmodels.tsa.stattools import coint, adfuller
import statsmodels.api as sm
import numpy as np

def engle_granger_coint(
    y: pd.Series,
    x: pd.Series,
    significance: float = 0.05,
) -> dict:
    """运行 Engle-Granger 两步法协整检验。

    H0：不存在协整关系（残差包含单位根）。

    Args:
        y, x: 两个价格序列。必须是非平稳序列，
            通常是价格而非收益率。
        significance: 显著性水平

    Returns:
        检验结果和价差序列
    """
    # 步骤 1：用 OLS 估计协整向量
    x_const = sm.add_constant(x)
    ols = sm.OLS(y, x_const).fit()
    hedge_ratio = ols.params[x.name if x.name else "x"]
    intercept = ols.params["const"]
    residuals = ols.resid

    # 步骤 2：用 ADF 检验残差平稳性
    adf_res = adfuller(residuals, autolag="AIC")
    adf_stat, adf_p = adf_res[0], adf_res[1]

    # statsmodels coint 封装
    coint_stat, coint_p, crit_vals = coint(y, x)

    return {
        "method": "Engle-Granger",
        "is_cointegrated": coint_p < significance,
        "coint_p": round(coint_p, 6),
        "coint_stat": round(coint_stat, 4),
        "critical_values": {"1%": crit_vals[0], "5%": crit_vals[1], "10%": crit_vals[2]},
        "hedge_ratio": round(hedge_ratio, 6),
        "intercept": round(intercept, 6),
        "spread": residuals,
        "adf_on_spread": {"stat": round(adf_stat, 4), "p": round(adf_p, 6)},
    }
```

**注意**：Engle-Granger 只能检测一个协整向量，且检验结果依赖于 `y` 和 `x` 的顺序。实践中应双向检验，保留 p 值较小的方向。

### Johansen 多变量协整检验

适用于三个或更多资产，以及估计协整向量数量（秩）。

```python
from statsmodels.tsa.vector_ar.vecm import coint_johansen

def johansen_coint(
    prices: pd.DataFrame,
    det_order: int = 0,
    k_ar_diff: int = 1,
) -> dict:
    """运行 Johansen 协整检验。

    Args:
        prices: 多资产价格矩阵，列为代码。
            序列必须是非平稳的。
        det_order: 确定性项。-1=无截距，0=截距，1=趋势
        k_ar_diff: VAR 中的滞后差分阶数，通常 1-5，由 AIC 选择

    Returns:
        迹检验和最大特征值检验结果
    """
    result = coint_johansen(prices.dropna(), det_order=det_order, k_ar_diff=k_ar_diff)
    n = prices.shape[1]

    # 迹检验
    trace_results = []
    for i in range(n):
        trace_results.append({
            "H0_rank_leq": i,
            "trace_stat": round(result.lr1[i], 4),
            "crit_10pct": result.cvt[i, 0],
            "crit_5pct": result.cvt[i, 1],
            "crit_1pct": result.cvt[i, 2],
            "reject_5pct": result.lr1[i] > result.cvt[i, 1],
        })

    # 最大特征值检验
    maxeig_results = []
    for i in range(n):
        maxeig_results.append({
            "H0_rank_eq": i,
            "maxeig_stat": round(result.lr2[i], 4),
            "crit_10pct": result.cvm[i, 0],
            "crit_5pct": result.cvm[i, 1],
            "crit_1pct": result.cvm[i, 2],
            "reject_5pct": result.lr2[i] > result.cvm[i, 1],
        })

    # 协整向量，标准化
    coint_vectors = pd.DataFrame(
        result.evec[:, :sum(r["reject_5pct"] for r in trace_results)],
        index=prices.columns,
    )

    return {
        "method": "Johansen",
        "n_coint_vectors_trace": sum(r["reject_5pct"] for r in trace_results),
        "trace_test": pd.DataFrame(trace_results),
        "maxeig_test": pd.DataFrame(maxeig_results),
        "coint_vectors": coint_vectors,
        "eigenvalues": result.eig,
    }
```

**Johansen 秩解读规则：**

```
从 H0：rank=0 开始迹检验，逐步向上。
第一个无法拒绝的秩即为估计的协整秩。

rank = 0   → 无协整
rank = 1   → 一个协整向量（最常见，配对的长期均衡）
rank = k-1 → k-1 个协整向量（系统紧密关联）
rank = k   → 序列本身是平稳的，不需要协整
```

### 半衰期计算

半衰期衡量价差偏离均衡后回归均值所需的时间。是配对交易预期持仓期的实用参考。

```python
def compute_half_life(spread: pd.Series) -> float:
    """用 OLS 估计均值回归半衰期，单位为天。

    原理：
        估计 ΔSpread_t = λ·Spread_{t-1} + ε
        半衰期 = -ln(2) / λ，其中 λ 必须为负才表示均值回归

    Args:
        spread: 价差序列，应为平稳的

    Returns:
        以交易日为单位的半衰期。负值或无穷大意味着发散。
    """
    spread_lag = spread.shift(1)
    delta = spread.diff()
    df = pd.concat([delta, spread_lag], axis=1).dropna()
    df.columns = ["delta", "lag"]

    x_const = sm.add_constant(df["lag"])
    ols = sm.OLS(df["delta"], x_const).fit()
    lam = ols.params["lag"]

    if lam >= 0:
        return float("inf")  # 无均值回归

    half_life = -np.log(2) / lam
    return round(half_life, 1)
```

**半衰期参考范围：**

| 半衰期 | 含义 | 交易指引 |
|-------|------|---------|
| < 5 天 | 极快回归 | 日内或隔夜交易，摩擦成本重要 |
| 5-20 天 | 快速回归 | 短期配对交易理想范围 |
| 20-60 天 | 中速回归 | 中期持仓，滚动窗口 60-120 天 |
| 60-180 天 | 慢速回归 | 长持仓期，监控协整稳定性 |
| > 180 天 | 接近随机游走 | 配对交易风险高，谨慎使用 |

### Kalman 滤波动态对冲比率

静态 OLS 对冲比率无法捕捉协整关系的渐变漂移。Kalman 滤波提供持续更新的动态对冲比率。

```python
import numpy as np

def kalman_hedge_ratio(
    y: pd.Series,
    x: pd.Series,
    delta: float = 1e-4,
    vt: float = 1.0,
) -> pd.DataFrame:
    """用 Kalman 滤波估计动态对冲比率。

    状态方程：
        β_t = β_{t-1} + w_t,  w ~ N(0, Q)
    观测方程：
        y_t = β_t · x_t + v_t,  v ~ N(0, R)

    Args:
        y: 资产 A 的价格序列
        x: 资产 B 的价格序列
        delta: 状态噪声强度。越大意味着对冲比率适应越快
        vt: 观测噪声方差

    Returns:
        包含动态对冲比率和价差的 DataFrame
    """
    n = len(y)
    # 状态：[β, α] = 对冲比率 + 截距
    Wt = delta / (1 - delta) * np.eye(2)
    Vt = vt

    # 初始化
    theta = np.zeros((n, 2))
    P = np.zeros((n, 2, 2))
    P[0] = np.eye(2)

    spread = np.zeros(n)
    spread[0] = float("nan")

    for t in range(1, n):
        F = np.array([x.iloc[t], 1.0])

        # 预测
        theta_pred = theta[t - 1]
        P_pred = P[t - 1] + Wt

        # 新息
        innovation = y.iloc[t] - F @ theta_pred
        S = F @ P_pred @ F.T + Vt

        # Kalman 增益
        K = P_pred @ F.T / S

        # 更新
        theta[t] = theta_pred + K * innovation
        P[t] = (np.eye(2) - np.outer(K, F)) @ P_pred

        spread[t] = y.iloc[t] - theta[t, 0] * x.iloc[t] - theta[t, 1]

    return pd.DataFrame({
        "hedge_ratio": theta[:, 0],
        "intercept": theta[:, 1],
        "spread": spread,
    }, index=y.index)
```

**静态 vs 动态对冲比率比较：**

| 方法 | 优势 | 劣势 | 最佳使用场景 |
|------|------|------|------|
| OLS | 简单、稳定 | 无法捕捉时变特征 | 短期稳定配对 |
| 滚动 OLS | 时变、直观 | 对窗口敏感、端点效应 | 中期配对 |
| Kalman 滤波 | 实时、持续更新 | `delta` 较难调优 | 长期或结构性漂移的配对 |

---

## 跨市场相关性

### 中国 A 股行业间相关性

```python
# 典型中国 A 股行业相关性模式
ASHARE_SECTOR_PATTERNS = {
    "strong_pairs_gt_0_7": [
        "银行与保险",
        "白酒与必选消费",
        "新能源与光伏",
        "军工与航天",
    ],
    "medium_pairs_0_4_to_0_7": [
        "医药与消费",
        "科技与半导体",
        "地产与建材",
    ],
    "low_or_negative_lt_0_3": [
        "黄金与科技",
        "公用事业与周期",
        "消费与周期",
    ],
}
```

### 跨市场联动分析

```python
def cross_market_correlation(
    markets: dict,  # {"中国A股": series, "港股": series, "加密货币": series, "美股": series}
    rolling_window: int = 60,
    lag_days: list = [0, 1, 2, 3],
) -> dict:
    """跨市场相关性加领先-滞后分析。

    Args:
        markets: 各市场的日收益率序列
        rolling_window: 滚动窗口
        lag_days: 要测试的滞后天数列表

    Returns:
        相关性矩阵、领先-滞后分析和滚动相关性
    """
    df = pd.DataFrame(markets).dropna()

    # 静态相关性矩阵
    static_corr = df.corr()

    # 领先-滞后相关性以检测跨市场传导
    lead_lag = {}
    mkt_names = list(markets.keys())
    for i, m1 in enumerate(mkt_names):
        for m2 in mkt_names[i + 1:]:
            pair_key = f"{m1}_{m2}"
            lead_lag[pair_key] = {}
            for lag in lag_days:
                if lag == 0:
                    r, _ = pearsonr(df[m1], df[m2])
                else:
                    r, _ = pearsonr(df[m1].iloc[lag:], df[m2].iloc[:-lag])
                lead_lag[pair_key][f"lag_{lag}d"] = round(r, 4)

    # 滚动相关性
    rolling_corrs = {}
    for i, m1 in enumerate(mkt_names):
        for m2 in mkt_names[i + 1:]:
            key = f"{m1}_{m2}"
            rolling_corrs[key] = df[m1].rolling(rolling_window).corr(df[m2])

    return {
        "static_corr": static_corr,
        "lead_lag": pd.DataFrame(lead_lag).T,
        "rolling_corrs": pd.DataFrame(rolling_corrs),
    }
```

### 经验跨市场联动模式

| 市场对 | 平均相关性 | 传导方向 | 滞后 |
|-------|---------|---------|------|
| 中国 A 股 ↔ 港股 | 0.5-0.7 | 双向，港股略领先 | 0-1 天 |
| 中国 A 股 ↔ 美股 | 0.2-0.4 | 美股隔夜领先 | 1 天 |
| BTC ↔ ETH | 0.7-0.9 | 高度同步 | < 1 小时 |
| 中国 A 股 ↔ BTC | 0.0-0.2 | 大部分独立，危机时相关性飙升 | 不稳定 |
| 美股 ↔ BTC | 0.1-0.4 | 美股通过机构资金流领先 | 1 天内 |
| 人民币汇率 ↔ 中国 A 股 | -0.2 - 0.3 | 人民币贬值 → 外资流出 → A 股走弱 | 0-2 天 |

### 汇率因素对跨市场相关性的影响

跨市场相关性分析必须区分本币收益率和汇率调整后收益率。否则，汇率变动可能产生虚假相关性或掩盖真实相关性。

```python
def fx_adjusted_correlation(
    foreign_price: pd.Series,   # 外国市场价格，以外币计价
    domestic_price: pd.Series,  # 国内市场价格
    fx_rate: pd.Series,         # 外币 / 本币，例如 USD/CNY
) -> dict:
    """经汇率效应调整的跨市场相关性。

    Args:
        foreign_price: 以外币计价的外国市场价格序列
        domestic_price: 以本币计价的国内市场价格序列
        fx_rate: 外币/本币汇率序列

    Returns:
        原始相关性 vs 汇率调整后相关性
    """
    # 本币计价的外国收益 = 外国收益 + 汇率收益
    foreign_ret = foreign_price.pct_change()
    fx_ret = fx_rate.pct_change()
    foreign_ret_cny = (1 + foreign_ret) * (1 + fx_ret) - 1

    domestic_ret = domestic_price.pct_change()

    df = pd.concat([foreign_ret.rename("foreign_raw"),
                    foreign_ret_cny.rename("foreign_domestic"),
                    domestic_ret.rename("domestic"),
                    fx_ret.rename("fx")], axis=1).dropna()

    raw_corr, _ = pearsonr(df["foreign_raw"], df["domestic"])
    adj_corr, _ = pearsonr(df["foreign_domestic"], df["domestic"])
    fx_corr, _ = pearsonr(df["fx"], df["domestic"])

    return {
        "raw_corr_foreign_domestic": round(raw_corr, 4),
        "fx_adjusted_corr": round(adj_corr, 4),
        "fx_domestic_corr": round(fx_corr, 4),
        "fx_contribution": round(adj_corr - raw_corr, 4),
        "note": "fx_contribution > 0 表示汇率放大了跨市场相关性",
    }
```

### 危机期间的相关性崩溃

危机期间，股票相关性趋近 1，分散化失效。这是组合风险管理中的核心挑战之一。

```python
def correlation_breakdown_test(
    returns: pd.DataFrame,
    crisis_threshold: float = -0.02,  # 一日基准下跌阈值定义危机日
    benchmark_col: str = None,
    window: int = 20,
) -> dict:
    """检测危机期间的相关性跳升。

    Args:
        returns: 多资产日收益率矩阵
        crisis_threshold: 基准收益低于此水平定义为危机日
        benchmark_col: 基准列名。如为 None，使用截面平均收益
        window: 滚动平均相关性窗口

    Returns:
        正常时期 vs 危机时期的相关性比较
    """
    if benchmark_col:
        bm = returns[benchmark_col]
    else:
        bm = returns.mean(axis=1)

    crisis_mask = bm < crisis_threshold
    normal_mask = ~crisis_mask

    # 各时期的平均成对相关性
    def avg_corr(df_subset: pd.DataFrame) -> float:
        if len(df_subset) < 5:
            return float("nan")
        c = df_subset.corr()
        upper = c.where(np.triu(np.ones(c.shape), k=1).astype(bool))
        return float(upper.stack().mean())

    crisis_corr = avg_corr(returns[crisis_mask])
    normal_corr = avg_corr(returns[normal_mask])

    # 滚动平均相关性以检测结构性变化
    rolling_avg_corr = pd.Series(dtype=float, index=returns.index)
    for i in range(window, len(returns)):
        sub = returns.iloc[i - window:i]
        rolling_avg_corr.iloc[i] = avg_corr(sub)

    return {
        "normal_avg_corr": round(normal_corr, 4),
        "crisis_avg_corr": round(crisis_corr, 4),
        "corr_jump": round(crisis_corr - normal_corr, 4),
        "crisis_days": int(crisis_mask.sum()),
        "normal_days": int(normal_mask.sum()),
        "rolling_avg_corr": rolling_avg_corr,
    }
```

---

## 配对交易信号生成

### 从相关性到信号的完整工作流

```
步骤 1：资产筛选
  - 运行 scan_correlated_assets，保留 Pearson > 0.6 的候选配对
  - 运行 engle_granger_coint，保留 p < 0.05 的配对

步骤 2：价差质量评估
  - 运行 compute_half_life，保留半衰期在 5 到 60 天之间的配对
  - 用 ADF 检验价差平稳性，要求 p < 0.05
  - 衡量过去 12 个月绝对 Z-Score 超过 1.5 的频率
    以估计交易频率

步骤 3：对冲比率选择
  - 稳定配对使用静态 OLS
  - 长期或漂移配对使用 Kalman 滤波

步骤 4：信号生成
  - 使用 2-3 倍半衰期的回溯期计算滚动 Z-Score
  - 基于阈值生成长/短/退出信号

步骤 5：信号监控
  - 每日重新计算 Z-Score
  - 每月重新运行协整检验以避免关系破裂
  - 半衰期超过原始值 2 倍时发出警告
```

### Z-Score 信号生成

```python
def generate_pair_signals(
    y_price: pd.Series,
    x_price: pd.Series,
    lookback: int = 60,
    entry_z: float = 2.0,
    exit_z: float = 0.5,
    stop_z: float = 3.5,
    use_kalman: bool = False,
) -> pd.DataFrame:
    """生成配对交易信号。

    Args:
        y_price, x_price: 两个价格序列
        lookback: 滚动 Z-Score 回溯期，通常 2-3 倍半衰期
        entry_z: 入场阈值
        exit_z: 出场阈值，通常接近均值回归
        stop_z: 止损阈值。超过此值暗示协整可能已破裂
        use_kalman: 是否使用 Kalman 动态对冲比率

    Returns:
        包含信号、Z-Score 和仓位的 DataFrame
    """
    if use_kalman:
        kf = kalman_hedge_ratio(y_price, x_price)
        spread = kf["spread"]
    else:
        y_ret = y_price.pct_change()
        x_ret = x_price.pct_change()
        res = bivariate_correlation_analysis(y_ret, x_ret, lookback)
        hedge_ratio = abs(res["beta"])
        spread = np.log(y_price) - hedge_ratio * np.log(x_price)

    spread_mean = spread.rolling(lookback).mean()
    spread_std = spread.rolling(lookback).std()
    z_score = (spread - spread_mean) / spread_std

    # 信号状态机，避免重复入场
    signal_y = pd.Series(0.0, index=y_price.index)
    signal_x = pd.Series(0.0, index=x_price.index)
    position = 0  # 0=空仓, 1=做多价差, -1=做空价差

    for i in range(lookback, len(z_score)):
        z = z_score.iloc[i]
        if np.isnan(z):
            continue

        if position == 0:
            if z < -entry_z:
                position = 1   # 价差过低：买入 y，卖出 x
            elif z > entry_z:
                position = -1  # 价差过高：卖出 y，买入 x
        elif position == 1:
            if z > -exit_z or z > stop_z:
                position = 0
        elif position == -1:
            if z < exit_z or z < -stop_z:
                position = 0

        signal_y.iloc[i] = 0.5 * position
        signal_x.iloc[i] = -0.5 * position

    return pd.DataFrame({
        "spread": spread,
        "z_score": z_score,
        "spread_mean": spread_mean,
        "spread_std": spread_std,
        "signal_y": signal_y,
        "signal_x": signal_x,
        "position": signal_y * 2,  # 1=做多价差, -1=做空价差, 0=空仓
    })
```

### Z-Score 阈值配置指南

| 参数 | 保守型 | 标准型 | 激进型 | 备注 |
|------|------|------|------|------|
| entry_z | 2.5 | 2.0 | 1.5 | 阈值越高交易越少 |
| exit_z | 0.3 | 0.5 | 0.8 | 阈值越高持仓期越短 |
| stop_z | 3.0 | 3.5 | 4.0 | 超过此水平，协整可能已破裂 |
| lookback | 90 | 60 | 30 | 通常为 2-3 倍半衰期 |

### 价差稳定性监控

```python
def monitor_spread_health(
    spread: pd.Series,
    original_half_life: float,
    original_corr: float,
    warning_hl_multiple: float = 2.0,
    warning_corr_drop: float = 0.2,
) -> dict:
    """监控价差稳定性，判断协整是否仍然成立。

    Args:
        spread: 实时价差序列
        original_half_life: 入场时的半衰期（天）
        original_corr: 入场时的相关性
        warning_hl_multiple: 半衰期超过原始值此倍数时警告
        warning_corr_drop: 相关性下降超过此值时警告

    Returns:
        健康状态报告
    """
    recent = spread.iloc[-60:] if len(spread) > 60 else spread

    current_hl = compute_half_life(recent)
    current_adf = adfuller(recent.dropna())[1]

    hl_ratio = current_hl / original_half_life if original_half_life > 0 else float("inf")

    # 协整健康评分
    health_score = 100
    warnings = []

    if current_adf > 0.10:
        health_score -= 40
        warnings.append(f"价差 ADF p={current_adf:.3f} > 0.10，平稳性已减弱")

    if hl_ratio > warning_hl_multiple:
        health_score -= 30
        warnings.append(
            f"半衰期 {current_hl:.1f}天 是原始值 {original_half_life:.1f}天的 {hl_ratio:.1f}倍"
        )

    if current_adf > 0.20:
        health_score -= 20
        warnings.append("价差可能已不再平稳，请立即重新检验协整")

    status = "healthy" if health_score >= 70 else "warning" if health_score >= 40 else "danger"

    return {
        "health_score": health_score,
        "status": status,
        "current_half_life": round(current_hl, 1),
        "hl_ratio": round(hl_ratio, 2),
        "spread_adf_p": round(current_adf, 4),
        "warnings": warnings,
        "action": "hold" if status == "healthy" else "reduce" if status == "warning" else "exit_now",
    }
```

---

## 可视化模板

### 滚动相关性时间序列图

```python
import matplotlib.pyplot as plt

def plot_rolling_correlation(
    rolling_corrs: pd.DataFrame,
    title: str = "滚动相关性",
    figsize: tuple = (14, 5),
) -> plt.Figure:
    """绘制多窗口滚动相关性时间序列。"""
    fig, ax = plt.subplots(figsize=figsize)
    colors = ["#2196F3", "#FF9800", "#4CAF50"]
    for i, col in enumerate(rolling_corrs.columns):
        ax.plot(rolling_corrs.index, rolling_corrs[col],
                label=col, color=colors[i % len(colors)], alpha=0.8)
    ax.axhline(0, color="black", linestyle="--", linewidth=0.8)
    ax.axhline(0.6, color="green", linestyle=":", linewidth=0.8, label="高相关性阈值 (0.6)")
    ax.axhline(-0.6, color="red", linestyle=":", linewidth=0.8)
    ax.set_title(title)
    ax.set_ylabel("相关性")
    ax.legend(loc="best")
    ax.grid(True, alpha=0.3)
    plt.tight_layout()
    return fig
```

### Z-Score 信号图

```python
def plot_zscore_signals(
    signal_df: pd.DataFrame,
    entry_z: float = 2.0,
    stop_z: float = 3.5,
    figsize: tuple = (14, 8),
) -> plt.Figure:
    """绘制价差 Z-Score 和配对交易信号。"""
    fig, axes = plt.subplots(2, 1, figsize=figsize, sharex=True)

    # 上图：价差
    axes[0].plot(signal_df["spread"], label="价差", color="#1565C0")
    axes[0].plot(signal_df["spread_mean"], label="均值", color="orange", linestyle="--")
    axes[0].fill_between(signal_df.index,
                         signal_df["spread_mean"] - signal_df["spread_std"],
                         signal_df["spread_mean"] + signal_df["spread_std"],
                         alpha=0.2, color="orange", label="±1σ")
    axes[0].set_title("价差与均值")
    axes[0].legend()
    axes[0].grid(True, alpha=0.3)

    # 下图：Z-Score + 信号
    axes[1].plot(signal_df["z_score"], label="Z-Score", color="#1565C0")
    axes[1].axhline(entry_z, color="red", linestyle="--", label=f"入场阈值 (±{entry_z})")
    axes[1].axhline(-entry_z, color="red", linestyle="--")
    axes[1].axhline(stop_z, color="darkred", linestyle=":", label=f"止损阈值 (±{stop_z})")
    axes[1].axhline(-stop_z, color="darkred", linestyle=":")
    axes[1].axhline(0, color="black", linestyle="-", linewidth=0.8)

    # 标注入场/出场点
    long_entry = signal_df["position"].diff() > 0
    short_entry = signal_df["position"].diff() < 0
    exit_pos = (signal_df["position"] == 0) & (signal_df["position"].shift(1) != 0)

    axes[1].scatter(signal_df.index[long_entry], signal_df["z_score"][long_entry],
                    color="green", marker="^", s=80, label="做多价差", zorder=5)
    axes[1].scatter(signal_df.index[short_entry], signal_df["z_score"][short_entry],
                    color="red", marker="v", s=80, label="做空价差", zorder=5)
    axes[1].scatter(signal_df.index[exit_pos], signal_df["z_score"][exit_pos],
                    color="gray", marker="o", s=40, label="出场", zorder=5)

    axes[1].set_title("Z-Score 与交易信号")
    axes[1].legend(loc="best")
    axes[1].grid(True, alpha=0.3)

    plt.tight_layout()
    return fig
```

---

## 依赖

```bash
pip install pandas numpy scipy statsmodels matplotlib seaborn
```

---

## 输出格式

```markdown
## 相关性与协整分析报告

### 配对：[资产 A] vs [资产 B]（[开始日期] - [结束日期]）

#### 相关性统计
| 指标 | 数值 | 解读 |
|------|------|------|
| Pearson r | 0.82 | 强线性正相关 |
| Spearman ρ | 0.80 | 一致的单调关系 |
| Beta (A/B) | 1.15 | A 对 B 的敏感度 |
| R² | 0.67 | B 解释了 A 收益方差的 67% |

#### 协整检验
| 方法 | 统计量 | p 值 | 结论 |
|------|--------|------|------|
| Engle-Granger | -4.12 | 0.008 | 协整 ** |
| Johansen 迹检验 | 28.3 | — | 1 个协整向量 |
| 价差 ADF | -3.95 | 0.002 | 价差平稳 ** |

#### 均值回归特征
| 指标 | 数值 |
|------|------|
| OLS 对冲比率 | 1.23 |
| 半衰期 | 18.5 天 |
| 建议持仓窗口 | 10-30 天 |
| 建议回溯窗口 | 40-60 天 |

#### 条件相关性（体制分析）
| 体制 | 相关性 | 样本量 |
|------|---------|--------|
| 牛市 | 0.76 | 312 天 |
| 熊市 | 0.88 | 198 天 |
| 高波动率 | 0.91 | 87 天 |
| 横盘 | 0.71 | 645 天 |

#### 推荐配对交易信号参数
| 参数 | 数值 |
|------|-----|
| entry_z | 2.0 |
| exit_z | 0.5 |
| stop_z | 3.5 |
| lookback | 60 天 |

#### 当前价差状态
| 指标 | 数值 | 警示 |
|------|-----|------|
| 当前 Z-Score | -2.3 | 接近入场区间 |
| 健康评分 | 85/100 | 健康 |
| 半衰期（近 60 天） | 21.2 天 | 正常 |
```

---

## 注意事项

1. **价格 vs 收益率**：协整检验使用非平稳的价格序列；相关性分析使用平稳的收益率序列。混淆两者是最常见的错误。
2. **数据对齐**：跨市场分析必须用内连接处理节假日不匹配。不要前向填充缺失交易日，否则会产生虚假相关性。
3. **协整不等于高相关**：两个序列的 Pearson 可以 < 0.3 但仍然协整，反之亦然。
4. **样本外验证**：如果使用前 N 年的协整选择配对，必须验证关系在后续样本外数据中是否仍然成立，以避免过拟合。
5. **危机期风险**：危机中相关性跳升，配对的两条腿可能同时暴跌。止损阈值应比正常时期更紧。
6. **中国 A 股特殊性**：A 股因节假日和停牌有许多非交易日。跨市场比较中日期对齐尤为重要。
7. **多重检验**：同时检验 N 个资产对时，应使用 Benjamini-Hochberg FDR 调整 p 值，否则假阳性过多。
8. **Kalman 调优**：通过网格搜索加样本外验证来调优 `delta`，不要盲目依赖默认值。
