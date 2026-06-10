---
name: options-strategy
description: 期权策略框架，支持 Black-Scholes 定价、Greeks 分析和多腿回测。适用于加密货币和股票期权。
category: asset-class
---

## 目的

期权组合策略的回测。从标的物价格出发，引擎使用 Black-Scholes 模型合成理论期权价格，然后模拟多腿期权组合的盈亏、Greeks 暴露和到期行权。

适用场景：
- 对冲策略（`covered call`、`protective put`）
- 波动率交易（`straddle`、`strangle`）
- 价差策略（`iron condor`、`butterfly`、`calendar spread`）
- 期权定价分析和 Greeks 敏感性研究

## 支持的策略类型

| 策略 | 结构 | 适用市场观点 |
|------|------|----------|
| Covered Call（备兑看涨） | 持有标的 + 卖出看涨期权 | 温和看涨，收取权利金 |
| Protective Put（保护性看跌） | 持有标的 + 买入看跌期权 | 看涨但需要下行保护 |
| Straddle（跨式） | 买入同行权价的看涨 + 看跌 | 预期大幅波动，方向不确定 |
| Strangle（宽跨式） | 买入不同行权价的看涨 + 看跌 | 预期大幅波动，成本更低 |
| Iron Condor（铁鹰） | 卖出看跌价差 + 卖出看涨价差 | 震荡市，收取权利金 |
| Butterfly（蝶式） | 买入低行权价看涨 + 卖出2个中间行权价看涨 + 买入高行权价看涨 | 预期窄幅波动 |
| Calendar Spread（日历价差） | 卖出近月 + 买入远月（同行权价） | 利用时间衰减差异获利 |

## `OptionsSignalEngine` 接口

在 `code/signal_engine.py` 中编写策略，类名为 `SignalEngine`，实现 `generate` 方法：

```python
class SignalEngine:
    """Option strategy signal engine."""

    def generate(self, data_map: dict) -> list:
        """Generate option trading instructions.

        Args:
            data_map: code -> DataFrame (columns: open, high, low, close, volume)

        Returns:
            List of trading instructions. Each instruction has the format:
            {
                "date": "2024-01-15",        # Trading date
                "action": "open" / "close",  # Open or close position
                "underlying": "BTC-USDT",    # Underlying code
                "legs": [                    # List of option legs
                    {
                        "type": "call" / "put",  # Option type
                        "strike": 50000,          # Strike price
                        "expiry": "2024-02-15",   # Expiration date
                        "qty": 1                  # Quantity (positive = long, negative = short)
                    }
                ]
            }
        """
```

### 多腿组合示例

Iron Condor 开仓信号：

```python
{
    "date": "2024-01-15",
    "action": "open",
    "underlying": "000300.SH",
    "legs": [
        {"type": "put",  "strike": 3800, "expiry": "2024-02-15", "qty": -1},  # Sell put
        {"type": "put",  "strike": 3700, "expiry": "2024-02-15", "qty":  1},  # Buy protective put
        {"type": "call", "strike": 4200, "expiry": "2024-02-15", "qty": -1},  # Sell call
        {"type": "call", "strike": 4300, "expiry": "2024-02-15", "qty":  1},  # Buy protective call
    ]
}
```

## `config.json` 格式

```json
{
    "codes": ["000300.SH"],
    "start_date": "2020-01-01",
    "end_date": "2024-12-31",
    "source": "tushare",
    "engine": "options",
    "initial_cash": 1000000,
    "commission": 0.001,
    "options_config": {
        "risk_free_rate": 0.05,
        "iv_source": "historical",
        "contract_multiplier": 1.0
    }
}
```

关键字段：
- `engine` 必须设置为 `"options"`，以便运行器选择期权回测引擎
- `options_config.risk_free_rate`：无风险利率，默认 `0.05`
- `options_config.iv_source`：波动率来源，目前支持 `"historical"`（从标的收盘价计算30日滚动历史波动率）
- `options_config.contract_multiplier`：合约乘数，默认 `1.0`

## BS 模型原理

Black-Scholes 公式（欧式期权）：

```
Call = S * N(d1) - K * e^(-rT) * N(d2)
Put  = K * e^(-rT) * N(-d2) - S * N(-d1)

d1 = [ln(S/K) + (r + sigma^2/2) * T] / (sigma * sqrt(T))
d2 = d1 - sigma * sqrt(T)
```

其中 `S` = 标的价格，`K` = 行权价，`T` = 距到期年数，`r` = 无风险利率，`sigma` = 波动率，`N()` = 标准正态累积分布函数。

本引擎从标的日价格序列出发，用历史波动率替代隐含波动率，通过BS公式计算理论期权价格。这是一种合成数据模式，不需要真实的期权市场数据。

## Greeks 含义与用途

| Greek | 含义 | 用途 |
|-------|------|------|
| Delta | 标的变动1单位时期权价格的变化 | 方向暴露管理、对冲比率计算 |
| Gamma | 标的变动1单位时Delta的变化 | 衡量对冲稳定性；高Gamma = 需频繁再平衡 |
| Theta | 期权价值每日的时间衰减（通常为负） | 时间价值管理，卖权策略的收益来源 |
| Vega | 波动率变动1%时期权价格的变化 | 波动率交易的核心指标，衡量波动率暴露 |

回测引擎在每个交易日计算组合级别的Greeks汇总值，并输出到 `greeks.csv`。

## 常见陷阱

### 波动率微笑

BS模型假设波动率恒定，但实际市场中不同行权价和到期日的隐含波动率不同（波动率微笑/偏斜）。本引擎使用历史波动率近似，因此深度虚值/深度实值期权的定价可能存在偏差。策略设计应避免过度依赖极端行权价的定价精度。

### 时间衰减（Theta衰减）

Theta衰减不是线性的——期权越接近到期，衰减越快。最后30天的衰减远快于之前30天。卖波动率策略从中受益，但到期前Gamma风险也急剧上升。

### 提前行权

本引擎仅支持欧式期权（仅在到期日行权），不支持美式期权。在具有显著提前行权价值的场景中（例如深度实值看跌期权或高股息标的的看涨期权），定价会存在偏差。

### 流动性与滑点

合成数据模式下没有买卖价差或流动性约束。实际交易中，深度虚值期权流动性差、价差大，因此回测结果会偏乐观。

### 合约乘数

不同市场的期权合约乘数不同（例如A股ETF期权通常使用10000乘数，而加密货币通常为1）。请确保 `options_config.contract_multiplier` 设置正确。

## 产物说明

回测后，在 `artifacts/` 目录中生成以下文件：

| 文件 | 内容 |
|------|------|
| `equity.csv` | 每日权益、现金、持仓市值 |
| `metrics.csv` | 收益率、Sharpe比率、最大回撤等指标 |
| `trades.csv` | 逐笔交易记录（开仓 / 平仓 / 行权 / 到期） |
| `greeks.csv` | 每日组合Greeks汇总（`delta/gamma/theta/vega`） |
| `ohlcv_{code}.csv` | 原始标的K线数据 |

## 定价工具

Agent 可以调用 `options_pricing` 工具进行一次性定价：

```
Call the options_pricing tool with:
  spot: 50000
  strike: 52000
  expiry_days: 30
  volatility: 0.6
  option_type: "call"
```

它返回理论价格和Greeks，适合交互式分析。
