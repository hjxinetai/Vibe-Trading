---
name: options-payoff
description: "期权盈亏分析方法论：收益图、盈亏平衡点计算、多腿策略可视化及基于Greeks的情景分析。"
category: asset-class
---

# Options Payoff — 期权盈亏分析方法论

## 概述

本技能专为 Vibe-Trading 量化框架内的期权策略分析场景设计，涵盖：
- 单腿和多腿期权组合的盈亏曲线生成
- Black-Scholes 定价和 Greeks 计算
- 隐含波动率反推
- 策略选择决策支持

**约束**：仅供研究和回测使用。不输出实盘交易指令，符合项目的安全护栏。

---

## 1. 支持的策略类型

### 1.1 单腿策略

| 策略 | 方向 | 权利金 | 最大盈利 | 最大亏损 |
|------|------|--------|----------|----------|
| 买入看涨（Long Call） | 看涨 | 支付 | 无限 | 权利金 |
| 买入看跌（Long Put） | 看跌 | 支付 | 行权价 - 权利金 | 权利金 |
| 卖出看涨（Short Call） | 中性/温和看跌 | 收取 | 权利金 | 无限 |
| 卖出看跌（Short Put） | 中性/温和看涨 | 收取 | 权利金 | 行权价 - 权利金 |

### 1.2 垂直价差

| 策略 | 结构 | 市场观点 | 净权利金 |
|------|------|----------|----------|
| 牛市看涨价差（Bull Call Spread） | 买入看涨（低K）+ 卖出看涨（高K） | 温和看涨 | 净支出 |
| 熊市看跌价差（Bear Put Spread） | 买入看跌（高K）+ 卖出看跌（低K） | 温和看跌 | 净支出 |
| 牛市看跌价差（Bull Put Spread） | 卖出看跌（高K）+ 买入看跌（低K） | 温和看涨 | 净收入 |
| 熊市看涨价差（Bear Call Spread） | 卖出看涨（低K）+ 买入看涨（高K） | 温和看跌 | 净收入 |

### 1.3 跨式 / 宽跨式（波动率策略）

| 策略 | 结构 | 市场观点 |
|------|------|----------|
| 买入跨式（Long Straddle） | 买入看涨（ATM）+ 买入看跌（ATM） | 大幅波动（上下均可），低波动率环境 |
| 卖出跨式（Short Straddle） | 卖出看涨（ATM）+ 卖出看跌（ATM） | 震荡市，高波动率环境 |
| 买入宽跨式（Long Strangle） | 买入看涨（OTM）+ 买入看跌（OTM） | 大幅波动，成本低于跨式 |
| 卖出宽跨式（Short Strangle） | 卖出看涨（OTM）+ 卖出看跌（OTM） | 窄幅震荡，收取双侧权利金 |

### 1.4 蝶式 / 铁蝶式

| 策略 | 结构 | 特点 |
|------|------|------|
| 买入蝶式（看涨）（Long Butterfly） | 买入看涨（K1）+ 2× 卖出看涨（K2）+ 买入看涨（K3） | 低成本押注标的到期在K2附近 |
| 买入蝶式（看跌）（Long Butterfly） | 买入看跌（K3）+ 2× 卖出看跌（K2）+ 买入看跌（K1） | 同理，用看跌期权构建 |
| 铁蝶式（Iron Butterfly） | 卖出看涨（K2）+ 卖出看跌（K2）+ 买入看涨（K3）+ 买入看跌（K1） | 净收入，在K2处盈利最大 |

### 1.5 秃鹰 / 铁鹰

| 策略 | 结构 | 特点 |
|------|------|------|
| 买入秃鹰（看涨）（Long Condor） | 买入看涨（K1）+ 卖出看涨（K2）+ 卖出看涨（K3）+ 买入看涨（K4） | 押注标的停留在K2和K3之间 |
| 铁鹰（Iron Condor） | 卖出看跌（K2）+ 买入看跌（K1）+ 卖出看涨（K3）+ 买入看涨（K4） | 最常见的中性策略，两侧风险封顶 |

其中 K1 < K2 < K3 < K4，K2/K3 通常为虚值。

### 1.6 日历价差（时间价差）

| 策略 | 结构 | 市场观点 |
|------|------|----------|
| 日历价差（Calendar Spread） | 卖出近月看涨/看跌（K）+ 买入远月看涨/看跌（K） | 短期震荡 + 远期波动率上升 |
| 对角价差（Diagonal Spread） | 卖出近月看涨/看跌（K1）+ 买入远月看涨/看跌（K2） | 带有温和方向倾向的日历价差 |

日历价差盈利的原因是近月Theta衰减快于远月Theta衰减。

### 1.7 比率价差

| 策略 | 结构 | 特点 |
|------|------|------|
| 看涨比率价差（Ratio Call Spread） | 买入1×看涨（K1）+ 卖出N×看涨（K2），N>1 | 上行盈利有限，若大幅上涨则亏损 |
| 看跌比率价差（Ratio Put Spread） | 买入1×看跌（K2）+ 卖出N×看跌（K1） | 下行盈利有限，若大幅下跌则亏损 |
| 看涨反向比率（Call Back Spread） | 卖出1×看涨（K1）+ 买入N×看涨（K2），N>1 | 大幅上涨时盈利，温和上涨时亏损 |
| 看跌反向比率（Put Back Spread） | 卖出1×看跌（K2）+ 买入N×看跌（K1），N>1 | 大幅下跌时盈利，温和下跌时亏损 |

### 1.8 保护 / 对冲策略

| 策略 | 结构 | 使用场景 |
|------|------|----------|
| 备兑看涨（Covered Call） | 持有标的 + 卖出看涨（K） | 为现有持仓增收，放弃K以上收益 |
| 保护性看跌（Protective Put） | 持有标的 + 买入看跌（K） | 为现有持仓提供下行保护，支付保险费 |
| 领口（Collar） | 持有标的 + 买入看跌（K1）+ 卖出看涨（K2） | 将持仓锁定在零成本/低成本区间 |

---

## 2. Black-Scholes 定价模型

### 2.1 核心假设

- 标的价格服从几何布朗运动（对数正态分布）
- 无风险利率 `r` 恒定
- 波动率 `σ` 恒定（历史或隐含）
- 无股息，或用连续股息率 `q` 调整
- 仅支持欧式期权（到期行权）

### 2.2 完整公式

```
S  = 当前标的价格
K  = 行权价
T  = 距到期时间（年）
r  = 无风险利率（年化连续复利）
q  = 连续股息率（常用于A股/指数期权）
σ  = 年化波动率
N  = 标准正态累积分布函数

d1 = [ln(S/K) + (r - q + σ²/2) × T] / (σ × √T)
d2 = d1 - σ × √T

Call = S × e^(-qT) × N(d1) - K × e^(-rT) × N(d2)
Put  = K × e^(-rT) × N(-d2) - S × e^(-qT) × N(-d1)
```

### 2.3 买卖权平价

```
Call - Put = S × e^(-qT) - K × e^(-rT)
```

用于验证定价一致性及检测套利机会。存在股息时，用 `S × e^(-qT)` 替代 `S`。

### 2.4 Greeks 计算

#### Delta（价格敏感性）
```
Delta(Call) = e^(-qT) × N(d1)
Delta(Put)  = e^(-qT) × (N(d1) - 1)
```
- 范围：看涨 [0, 1]，看跌 [-1, 0]
- ATM ≈ ±0.5，深度实值 → ±1，深度虚值 → 0

#### Gamma（Delta的变化率）
```
Gamma = e^(-qT) × N'(d1) / (S × σ × √T)

N'(x) = (1/√(2π)) × e^(-x²/2)  [标准正态概率密度函数]
```
- 看涨和看跌的Gamma相同
- Gamma在ATM附近最大，临近到期时急剧增大

#### Theta（时间衰减，每日）
```
Theta(Call) = [-S × e^(-qT) × N'(d1) × σ / (2√T)
               - r × K × e^(-rT) × N(d2)
               + q × S × e^(-qT) × N(d1)] / 365

Theta(Put)  = [-S × e^(-qT) × N'(d1) × σ / (2√T)
               + r × K × e^(-rT) × N(-d2)
               - q × S × e^(-qT) × N(-d1)] / 365
```
- 对期权持有者通常为负
- ATM期权临近到期时Theta绝对值最大，对期权卖方最有利

#### Vega（波动率敏感性，每1%波动率变化）
```
Vega = S × e^(-qT) × N'(d1) × √T / 100
```
- 看涨和看跌的Vega相同
- ATM的Vega最大，到期时趋近0

#### Rho（利率敏感性，每1%利率变化）
```
Rho(Call) = K × T × e^(-rT) × N(d2) / 100
Rho(Put)  = -K × T × e^(-rT) × N(-d2) / 100
```
- 利率影响通常很小，短期期权中常可忽略

### 2.5 隐含波动率反推（Newton-Raphson）

给定市场价格 `P_market`，求解 `σ` 使得 `BS(σ) = P_market`：

```
迭代：
σ_{n+1} = σ_n - [BS(σ_n) - P_market] / Vega(σ_n)

停止条件：|BS(σ_n) - P_market| < 1e-6

初始猜测：
σ_0 = √(2π/T) × P_market/S  (Brenner-Subrahmanyam近似)

注意：
- 若Vega接近0（深度虚值/实值），切换为二分法
- 若迭代不收敛（>100轮），返回NaN并发出警告
- IV > 500% 通常是异常值，应过滤
```

---

## 3. 收益图分析

### 3.1 到期收益曲线

**计算逻辑**：
```
对于每个腿i（看涨/看跌，多头/空头，行权价K_i，数量n_i）：
  Payoff_i(S_T) = n_i × direction_i × max(0, S_T - K_i)  # 看涨
  Payoff_i(S_T) = n_i × direction_i × max(0, K_i - S_T)  # 看跌

其中 direction = +1（多头） / -1（空头）

组合收益 = Σ Payoff_i - 净权利金成本
  （支付权利金为正，收取权利金为负）
```

**X轴范围**：`[min(K) × 0.7, max(K) × 1.3]`，步长0.5或1

### 3.2 理论价值曲线（当前Black-Scholes定价）

对于每个标的价格 `S`，保持 `T`、`r`、`σ` 不变，使用Black-Scholes公式计算当前理论盈亏：
```
TheoValue(S) = Σ n_i × direction_i × BS_price(S, K_i, T, r, σ, type_i) - 净权利金成本
```

理论价值曲线与到期曲线之间的差距等于剩余时间价值。

### 3.3 盈亏平衡点

数值求解 `Payoff(S_T) = 0` 的根：
- 使用 `scipy.optimize.brentq` 在符号变化的相邻区间内求解
- 单腿策略：
  - 买入看涨 BEP = K + 权利金
  - 买入看跌 BEP = K - 权利金
  - 卖出看涨 BEP = K + 收取的权利金
  - 卖出看跌 BEP = K - 收取的权利金
- 多腿策略：数值求解，可能有0到2个BEP

### 3.4 最大盈利 / 最大亏损

```python
max_profit = max(payoff_curve)    # 若为inf，标记为"无限"
max_loss   = min(payoff_curve)    # 若为-inf，标记为"无限"

# 对应的标的价格区间
profit_range = S_range[payoff_curve > 0]
```

### 3.5 不同波动率情景下的盈亏

使用 `当前IV × [0.5, 0.75, 1.0, 1.25, 1.5]` 生成 `σ` 情景矩阵。
为每个 `σ` 绘制一条理论价值曲线，用颜色区分以观察Vega敏感性。

---

## 4. Python 代码模板

### 4.1 Black-Scholes 定价函数

```python
import numpy as np
from scipy.stats import norm
from scipy.optimize import brentq
from typing import Literal

def bs_price(
    S: float,
    K: float,
    T: float,
    r: float,
    sigma: float,
    option_type: Literal["call", "put"],
    q: float = 0.0,
) -> float:
    """Black-Scholes option pricing.

    Args:
        S: Current underlying price
        K: Strike price
        T: Time to expiration in years
        r: Risk-free rate in annualized continuous compounding, e.g. 0.03
        sigma: Annualized volatility, e.g. 0.20
        option_type: "call" or "put"
        q: Continuous dividend yield, defaults to 0

    Returns:
        Theoretical option price

    Raises:
        ValueError: If sigma <= 0
    """
    if T <= 0:
        # After expiration, return intrinsic value directly.
        if option_type == "call":
            return max(0.0, S - K)
        return max(0.0, K - S)
    if sigma <= 0:
        raise ValueError(f"sigma must be > 0, got {sigma}")

    d1 = (np.log(S / K) + (r - q + 0.5 * sigma**2) * T) / (sigma * np.sqrt(T))
    d2 = d1 - sigma * np.sqrt(T)

    if option_type == "call":
        price = S * np.exp(-q * T) * norm.cdf(d1) - K * np.exp(-r * T) * norm.cdf(d2)
    else:
        price = K * np.exp(-r * T) * norm.cdf(-d2) - S * np.exp(-q * T) * norm.cdf(-d1)

    return float(price)


def bs_greeks(
    S: float,
    K: float,
    T: float,
    r: float,
    sigma: float,
    option_type: Literal["call", "put"],
    q: float = 0.0,
) -> dict:
    """Calculate the five major Greeks under the Black-Scholes model.

    Returns:
        A dict with keys: delta, gamma, theta, vega, rho.
        Theta and Vega are already converted to per-day and per-1% units.
    """
    if T <= 1e-6:
        return {"delta": 0.0, "gamma": 0.0, "theta": 0.0, "vega": 0.0, "rho": 0.0}

    d1 = (np.log(S / K) + (r - q + 0.5 * sigma**2) * T) / (sigma * np.sqrt(T))
    d2 = d1 - sigma * np.sqrt(T)
    n_prime_d1 = norm.pdf(d1)
    exp_qt = np.exp(-q * T)
    exp_rt = np.exp(-r * T)

    if option_type == "call":
        delta = exp_qt * norm.cdf(d1)
        rho = K * T * exp_rt * norm.cdf(d2) / 100
        theta = (
            -S * exp_qt * n_prime_d1 * sigma / (2 * np.sqrt(T))
            - r * K * exp_rt * norm.cdf(d2)
            + q * S * exp_qt * norm.cdf(d1)
        ) / 365
    else:
        delta = exp_qt * (norm.cdf(d1) - 1)
        rho = -K * T * exp_rt * norm.cdf(-d2) / 100
        theta = (
            -S * exp_qt * n_prime_d1 * sigma / (2 * np.sqrt(T))
            + r * K * exp_rt * norm.cdf(-d2)
            - q * S * exp_qt * norm.cdf(-d1)
        ) / 365

    gamma = exp_qt * n_prime_d1 / (S * sigma * np.sqrt(T))
    vega = S * exp_qt * n_prime_d1 * np.sqrt(T) / 100

    return {
        "delta": round(delta, 6),
        "gamma": round(gamma, 6),
        "theta": round(theta, 6),
        "vega": round(vega, 6),
        "rho": round(rho, 6),
    }


def implied_volatility(
    market_price: float,
    S: float,
    K: float,
    T: float,
    r: float,
    option_type: Literal["call", "put"],
    q: float = 0.0,
    tol: float = 1e-6,
    max_iter: int = 200,
) -> float:
    """Solve implied volatility with Newton-Raphson.

    Args:
        market_price: Observed market price
        tol: Convergence tolerance
        max_iter: Maximum number of iterations

    Returns:
        Annualized implied volatility. Returns np.nan on failure.

    Raises:
        ValueError: If the market price is below intrinsic value
    """
    # Check intrinsic value first.
    intrinsic = max(0.0, S - K if option_type == "call" else K - S)
    if market_price < intrinsic - 1e-6:
        raise ValueError(f"Market price {market_price} is below intrinsic value {intrinsic}")

    # Brenner-Subrahmanyam initial approximation.
    sigma = np.sqrt(2 * np.pi / T) * market_price / S
    sigma = max(0.001, min(sigma, 5.0))

    for _ in range(max_iter):
        price = bs_price(S, K, T, r, sigma, option_type, q)
        vega = bs_greeks(S, K, T, r, sigma, option_type, q)["vega"] * 100  # restore per-1.0 unit

        diff = price - market_price
        if abs(diff) < tol:
            return round(sigma, 6)

        if abs(vega) < 1e-10:
            # Vega is near zero, fall back to bisection.
            try:
                return float(brentq(
                    lambda v: bs_price(S, K, T, r, v, option_type, q) - market_price,
                    1e-4, 10.0, xtol=tol, maxiter=200
                ))
            except ValueError:
                return np.nan

        sigma -= diff / vega
        sigma = max(1e-4, min(sigma, 10.0))  # clamp to a reasonable range

    return np.nan  # did not converge
```

### 4.2 多腿组合收益计算

```python
from dataclasses import dataclass
import numpy as np

@dataclass
class OptionLeg:
    """Single option leg definition.

    Attributes:
        option_type: "call" or "put"
        K: Strike price
        direction: +1 for Long / -1 for Short
        quantity: Number of contracts, defaults to 1
        premium: Actual traded premium, positive when paid and negative when received
        T: Time to expiration in years, used for theoretical Black-Scholes pricing
        sigma: Volatility used in pricing
    """
    option_type: Literal["call", "put"]
    K: float
    direction: int  # +1 or -1
    quantity: float = 1.0
    premium: float = 0.0
    T: float = 0.25
    sigma: float = 0.20


def compute_expiry_payoff(
    legs: list[OptionLeg],
    S_range: np.ndarray,
) -> np.ndarray:
    """Calculate the expiry payoff curve.

    Args:
        legs: Option legs
        S_range: Array of underlying prices

    Returns:
        Payoff array aligned with S_range, including premium cost
    """
    total_payoff = np.zeros(len(S_range))
    net_premium = sum(leg.direction * leg.quantity * leg.premium for leg in legs)

    for leg in legs:
        if leg.option_type == "call":
            intrinsic = np.maximum(S_range - leg.K, 0)
        else:
            intrinsic = np.maximum(leg.K - S_range, 0)
        total_payoff += leg.direction * leg.quantity * intrinsic

    return total_payoff - net_premium


def compute_theo_value(
    legs: list[OptionLeg],
    S_range: np.ndarray,
    r: float = 0.03,
    q: float = 0.0,
) -> np.ndarray:
    """Calculate the theoretical value curve under current Black-Scholes pricing.

    Args:
        legs: Option legs, each carrying T and sigma
        S_range: Array of underlying prices
        r: Risk-free rate
        q: Continuous dividend yield

    Returns:
        Theoretical PnL array
    """
    total_value = np.zeros(len(S_range))
    net_premium = sum(leg.direction * leg.quantity * leg.premium for leg in legs)

    for leg in legs:
        prices = np.array([
            bs_price(S, leg.K, leg.T, r, leg.sigma, leg.option_type, q)
            for S in S_range
        ])
        total_value += leg.direction * leg.quantity * prices

    return total_value - net_premium


def find_breakeven_points(
    S_range: np.ndarray,
    payoff: np.ndarray,
) -> list[float]:
    """Solve for break-even points numerically.

    Returns:
        A list of break-even points, from 0 to many depending on the structure
    """
    beps = []
    for i in range(len(S_range) - 1):
        if payoff[i] * payoff[i + 1] < 0:
            bep = brentq(
                lambda s: np.interp(s, S_range, payoff),
                S_range[i], S_range[i + 1],
                xtol=0.01
            )
            beps.append(round(bep, 2))
    return beps
```

### 4.3 Matplotlib 收益图

```python
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker

def plot_payoff_diagram(
    legs: list[OptionLeg],
    S_current: float,
    r: float = 0.03,
    q: float = 0.0,
    title: str = "Option Payoff Diagram",
    figsize: tuple = (10, 6),
) -> plt.Figure:
    """Plot the payoff diagram for an option portfolio.

    Args:
        legs: Option legs
        S_current: Current underlying price
        r: Risk-free rate
        q: Continuous dividend yield
        title: Chart title
        figsize: Figure size

    Returns:
        A matplotlib Figure object
    """
    K_values = [leg.K for leg in legs]
    S_lo = min(K_values) * 0.70
    S_hi = max(K_values) * 1.30
    S_range = np.linspace(S_lo, S_hi, 500)

    expiry_pnl = compute_expiry_payoff(legs, S_range)
    theo_pnl = compute_theo_value(legs, S_range, r, q)
    beps = find_breakeven_points(S_range, expiry_pnl)

    fig, ax = plt.subplots(figsize=figsize)

    # Shade profit and loss regions.
    ax.fill_between(S_range, expiry_pnl, 0,
                    where=(expiry_pnl >= 0), alpha=0.15, color="green", label="_nolegend_")
    ax.fill_between(S_range, expiry_pnl, 0,
                    where=(expiry_pnl < 0), alpha=0.15, color="red", label="_nolegend_")

    # Expiry payoff curve.
    ax.plot(S_range, expiry_pnl, color="steelblue", linewidth=2.0, label="Expiry P&L")

    # Theoretical value curve.
    ax.plot(S_range, theo_pnl, color="darkorange", linewidth=1.5,
            linestyle="--", label="Current theoretical value")

    # Zero axis.
    ax.axhline(0, color="black", linewidth=0.8, linestyle="-")

    # Current price line.
    ax.axvline(S_current, color="gray", linewidth=1.0, linestyle=":",
               label=f"Spot {S_current:.2f}")

    # Strike annotations.
    for K in K_values:
        ax.axvline(K, color="purple", linewidth=0.6, linestyle="--", alpha=0.5)
        ax.text(K, ax.get_ylim()[0], f"K={K}", fontsize=8,
                rotation=90, va="bottom", color="purple")

    # Break-even points.
    for bep in beps:
        ax.scatter([bep], [0], color="red", zorder=5, s=50)
        ax.annotate(f"BEP\n{bep:.2f}", xy=(bep, 0),
                    xytext=(bep, max(expiry_pnl) * 0.15),
                    fontsize=8, ha="center", color="red",
                    arrowprops=dict(arrowstyle="->", color="red", lw=0.8))

    # Max profit / max loss summary.
    max_p = max(expiry_pnl)
    max_l = min(expiry_pnl)
    stats_text = (
        f"Max profit: {'Unlimited' if max_p > 1e6 else f'{max_p:.2f}'}\n"
        f"Max loss: {'Unlimited' if max_l < -1e6 else f'{max_l:.2f}'}\n"
        f"Break-even: {', '.join([str(b) for b in beps]) if beps else 'None'}"
    )
    ax.text(0.02, 0.97, stats_text, transform=ax.transAxes,
            fontsize=9, va="top", bbox=dict(boxstyle="round", fc="white", alpha=0.8))

    ax.set_xlabel("Underlying price")
    ax.set_ylabel("P&L")
    ax.set_title(title)
    ax.legend(loc="upper right")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
    ax.grid(True, alpha=0.3)
    plt.tight_layout()

    return fig
```

### 4.4 Plotly 交互式收益图（推荐用于前端展示）

```python
import plotly.graph_objects as go

def plot_payoff_plotly(
    legs: list[OptionLeg],
    S_current: float,
    r: float = 0.03,
    q: float = 0.0,
    title: str = "Option Payoff Diagram",
    sigma_scenarios: list[float] | None = None,
) -> go.Figure:
    """Generate a Plotly interactive payoff diagram with optional multi-sigma scenarios.

    Args:
        sigma_scenarios: For example [0.10, 0.15, 0.20, 0.25, 0.30].
            If None, use each leg's own sigma.
    """
    K_values = [leg.K for leg in legs]
    S_range = np.linspace(min(K_values) * 0.70, max(K_values) * 1.30, 500)
    expiry_pnl = compute_expiry_payoff(legs, S_range)

    fig = go.Figure()

    # Expiry payoff.
    fig.add_trace(go.Scatter(
        x=S_range, y=expiry_pnl,
        name="Expiry P&L", line=dict(color="steelblue", width=2),
        fill="tozeroy",
        fillcolor="rgba(70,130,180,0.1)",
    ))

    # Theoretical value under multiple volatility scenarios.
    if sigma_scenarios:
        colors = ["#FF6B6B", "#FFA500", "#4CAF50", "#2196F3", "#9C27B0"]
        for i, sigma in enumerate(sigma_scenarios):
            scenario_legs = [
                OptionLeg(
                    option_type=leg.option_type, K=leg.K,
                    direction=leg.direction, quantity=leg.quantity,
                    premium=leg.premium, T=leg.T, sigma=sigma
                )
                for leg in legs
            ]
            theo = compute_theo_value(scenario_legs, S_range, r, q)
            fig.add_trace(go.Scatter(
                x=S_range, y=theo,
                name=f"IV={sigma*100:.0f}%",
                line=dict(color=colors[i % len(colors)], width=1.5, dash="dash"),
            ))
    else:
        theo_pnl = compute_theo_value(legs, S_range, r, q)
        fig.add_trace(go.Scatter(
            x=S_range, y=theo_pnl,
            name="Current theoretical value",
            line=dict(color="darkorange", width=1.5, dash="dash"),
        ))

    # Zero line and current price line.
    fig.add_hline(y=0, line_dash="solid", line_color="black", line_width=0.8)
    fig.add_vline(x=S_current, line_dash="dot", line_color="gray",
                  annotation_text=f"Spot {S_current:.2f}", annotation_position="top right")

    # Strikes.
    for K in set(K_values):
        fig.add_vline(x=K, line_dash="dash", line_color="purple",
                      line_width=0.8, opacity=0.5)

    fig.update_layout(
        title=title,
        xaxis_title="Underlying price",
        yaxis_title="P&L",
        hovermode="x unified",
        template="plotly_white",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )

    return fig
```

### 4.5 Greeks 随标的价格变化曲线

```python
def plot_greeks_profile(
    legs: list[OptionLeg],
    S_current: float,
    r: float = 0.03,
    q: float = 0.0,
    greeks_to_plot: list[str] | None = None,
) -> go.Figure:
    """Plot portfolio Greeks as functions of the underlying price.

    Args:
        greeks_to_plot: Defaults to ["delta", "gamma", "vega", "theta"]
    """
    if greeks_to_plot is None:
        greeks_to_plot = ["delta", "gamma", "vega", "theta"]

    K_values = [leg.K for leg in legs]
    S_range = np.linspace(min(K_values) * 0.70, max(K_values) * 1.30, 300)

    # Compute portfolio Greeks.
    greek_values = {g: np.zeros(len(S_range)) for g in greeks_to_plot}
    for leg in legs:
        for j, S in enumerate(S_range):
            g = bs_greeks(S, leg.K, leg.T, r, leg.sigma, leg.option_type, q)
            for name in greeks_to_plot:
                greek_values[name][j] += leg.direction * leg.quantity * g[name]

    # Plot subplots.
    from plotly.subplots import make_subplots
    n = len(greeks_to_plot)
    fig = make_subplots(rows=n, cols=1, shared_xaxes=True,
                        subplot_titles=[g.capitalize() for g in greeks_to_plot])

    greek_colors = {"delta": "steelblue", "gamma": "green",
                    "theta": "red", "vega": "darkorange", "rho": "purple"}

    for i, name in enumerate(greeks_to_plot, start=1):
        fig.add_trace(
            go.Scatter(x=S_range, y=greek_values[name],
                       name=name.capitalize(),
                       line=dict(color=greek_colors.get(name, "gray"), width=2)),
            row=i, col=1
        )
        fig.add_hline(y=0, line_dash="dot", line_color="black",
                      line_width=0.5, row=i, col=1)
        fig.add_vline(x=S_current, line_dash="dash", line_color="gray",
                      line_width=0.8, row=i, col=1)

    fig.update_layout(
        title="Greeks Profile",
        height=200 * n,
        showlegend=False,
        template="plotly_white",
    )

    return fig
```

---

## 5. 实际使用

### 5.1 按市场观点的策略选择决策树

```
市场观点
├── 强烈看涨
│   ├── 愿意支付权利金 → 买入看涨（Long Call）
│   └── 希望降低成本 → 牛市看涨价差（Bull Call Spread）
├── 温和看涨
│   ├── 已持有标的 → 备兑看涨（Covered Call，增收）
│   └── 无现有持仓 → 牛市看跌价差（Bull Put Spread，净收入）
├── 温和看跌
│   ├── 已持有标的 → 保护性看跌（Protective Put）或领口（Collar）
│   └── 无现有持仓 → 熊市看涨价差（Bear Call Spread，净收入）
├── 强烈看跌
│   ├── 愿意支付权利金 → 买入看跌（Long Put）
│   └── 希望降低成本 → 熊市看跌价差（Bear Put Spread）
├── 震荡市（低IV环境）
│   ├── 宽幅震荡 → 卖出宽跨式（Short Strangle）
│   ├── 窄幅震荡 → 卖出跨式（Short Straddle）
│   └── 希望限制风险 → 铁鹰（Iron Condor）/ 铁蝶式（Iron Butterfly）
└── 预期大幅波动（低IV环境）
    ├── 方向不明 → 买入跨式（Long Straddle）/ 买入宽跨式（Long Strangle）
    └── 略有方向倾向 → 看涨/看跌反向比率（Call / Put Back Spread）
```

### 5.2 波动率环境 → 策略映射

| IV区间 | 经验法则 | 适合的策略 | 应避免的策略 |
|---------|----------|----------|----------|
| 低IV（< 20%分位） | IV Rank < 20 | 买入跨式、买入宽跨式、反向比率 | 卖权策略，因为权利金太薄 |
| 正常IV（20%至80%分位） | IV Rank 20 至 80 | 垂直价差、日历价差、对角价差 | 风险不对称的单腿持仓 |
| 高IV（> 80%分位） | IV Rank > 80 | 卖出跨式、铁鹰、备兑看涨 | 买入单腿期权，因为权利金太贵 |

**IV Rank 公式**：
```python
iv_rank = (current_iv - iv_52w_low) / (iv_52w_high - iv_52w_low) * 100
```

**IV Percentile**：当前IV在过去252个交易日中的历史百分位排名。

### 5.3 何时移仓或调整

#### 移仓（Rolling）
- **触发条件**：期权Delta移出目标范围，或距到期 < 21天
- **向上/向下移仓**：平仓当前腿，在更高/更低行权价重新开仓，保持方向不变
- **向后移仓**：平仓近月腿，在更远的到期日重新开仓，获取额外时间价值
- **成本评估**：比较移仓的净支出/收入与持有到期的收益

#### 调整（Adjusting）
- **Delta中性再平衡**：当组合Delta偏离目标超过±0.10时，用标的或期权对冲
- **Gamma倒卖（Gamma Scalping）**：在多头Gamma组合下，标的大幅波动后对冲Delta锁定收益
- **止损规则**：亏损达到初始收取权利金的2倍时强制平仓，铁鹰常用规则

#### 常见调整示例

**铁鹰被突破**：
```
标的上涨突破卖出看涨的行权价：
1. 平仓看涨价差，确认亏损
2. 重新评估方向观点：
   - 仍然看涨 → 在更高行权价重新开仓看跌价差以保持中性
   - 不再看涨 → 平仓整个组合
```

**备兑看涨面临被行权风险**：
```
标的接近看涨行权价：
1. 评估是否愿意以该价格卖出标的
   - 是 → 允许行权，保留权利金 + 资本利得
   - 否 → 向上且向后移仓至更高行权价和/或更远到期日
```

---

## 快速使用示例

```python
# Example: Iron Condor payoff diagram
legs = [
    OptionLeg("put",  K=90,  direction=-1, premium=1.5, T=0.083, sigma=0.20),
    OptionLeg("put",  K=85,  direction=+1, premium=0.5, T=0.083, sigma=0.20),
    OptionLeg("call", K=110, direction=-1, premium=1.5, T=0.083, sigma=0.20),
    OptionLeg("call", K=115, direction=+1, premium=0.5, T=0.083, sigma=0.20),
]

fig = plot_payoff_plotly(
    legs, S_current=100.0,
    title="Iron Condor (85/90/110/115, 1 month)",
    sigma_scenarios=[0.15, 0.20, 0.25, 0.30],
)
fig.show()

# Implied volatility example
iv = implied_volatility(
    market_price=5.0, S=100, K=100,
    T=0.25, r=0.03, option_type="call"
)
print(f"Implied volatility: {iv:.2%}")  # about 0.20
```
