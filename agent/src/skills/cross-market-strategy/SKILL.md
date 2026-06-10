---
name: cross-market-strategy
description: 为跨市场组合（A 股 + 加密货币、股票 + 外汇等）编写 signal_engine.py
category: strategy
---

## 使用场景

当用户请求回测时涉及**不同市场**的代码——例如 `["000001.SZ", "BTC-USDT"]` 或 `["AAPL.US", "EUR/USD", "600519.SH"]`。

`CompositeEngine` 自动处理日历对齐、共享资金和市场规则。策略只需输出每个代码的信号。

## 核心概念

### 1. generate() 中的市场分类

按市场类型对代码分组，并应用市场特定的指标参数：

```python
def generate(self, data_map):
    groups = {}
    for code, df in data_map.items():
        market = self._detect_market(code)
        groups.setdefault(market, {})[code] = df

    signals = {}
    for market, market_data in groups.items():
        params = MARKET_PARAMS[market]
        for code, df in market_data.items():
            signals[code] = self._market_signal(df, params)
    return signals
```

### 2. 各市场参数表

不同市场的动态差异很大。到处使用相同参数会产生差结果。

| 参数 | A 股 | 加密货币 | 美股 | 外汇 |
|-----------|---------|--------|-----------|-------|
| 快速均线 | 5 | 7 | 10 | 10 |
| 慢速均线 | 20 | 25 | 50 | 30 |
| RSI 周期 | 14 | 10 | 14 | 14 |
| 波动率回溯 | 20 | 14 | 20 | 20 |
| 典型日波动率 | 1-2% | 3-8% | 1-2% | 0.3-0.8% |

### 3. 波动率调整权重（关键）

BTC 日波动率约 5%，A 股日波动率约 1.5%。不做波动率调整，加密货币会吃掉全部风险预算。

```python
def _vol_adjust(self, signals, data_map):
    vols = {}
    for code, df in data_map.items():
        ret = df["close"].pct_change().dropna()
        vols[code] = ret.rolling(20).std().iloc[-1] if len(ret) > 20 else ret.std()

    inv_vols = {c: 1.0 / (v + 1e-10) for c, v in vols.items()}
    total_inv = sum(inv_vols.values())

    adjusted = {}
    for code, sig in signals.items():
        weight = inv_vols[code] / total_inv * len(signals)
        adjusted[code] = (sig * weight).clip(-1.0, 1.0)
    return adjusted
```

### 4. 跨市场信号模式

1. **动量溢出**：BTC 7 天动量作为 A 股科技板块的叠加信号
2. **风险偏好切换（Risk-on/Risk-off）**：USD/CNH 汇率 + VIX 代理指标来降低股票敞口
3. **对冲**：做多 A 股 + 做空加密货币 Delta 作为尾部对冲
4. **相关性体制**：当滚动相关性 > 0.6 时，降至单一市场敞口；当 < 0.2 时，最大化分散化

### 5. 引擎自动处理的事项（无需担心）

- **交易日历对齐**：信号在每个代码各自的日历上偏移，然后前向填充到统一日期
- **市场规则**：A 股 T+1、加密货币资金费率、外汇掉期——每个代码独立处理
- **资金分配**：共享资金池，策略只需通过信号设置目标权重
- **佣金/滑点**：按代码分派到正确的子引擎

## 跨市场 config.json

```json
{
  "source": "auto",
  "codes": ["000001.SZ", "BTC-USDT"],
  "start_date": "2024-01-01",
  "end_date": "2025-03-31",
  "interval": "1D",
  "initial_cash": 1000000,
  "engine": "daily"
}
```

- 跨市场 `source` **必须**为 `"auto"`（将每个代码路由到其加载器）
- `extra_fields` 应为 `null`（并非所有市场都支持基本面）
- `leverage` 默认为 1.0（CompositeEngine 继承自 config）

## 市场检测启发式规则

| 模式 | 市场 |
|---------|--------|
| `000001.SZ`, `600519.SH` | A 股 |
| `AAPL.US` | 美股 |
| `700.HK` | 港股 |
| `BTC-USDT` | 加密货币 |
| `IF2406.CFFEX` | 中国期货 |
| `ESZ4` | 全球期货 |
| `EUR/USD` | 外汇 |

## 支持文件

- [example_signal_engine.py](example_signal_engine.py) — 完整的跨市场策略示例
