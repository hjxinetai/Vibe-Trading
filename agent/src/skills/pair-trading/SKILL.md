---
name: pair-trading
description: 配对交易策略。利用两个相关品种的价差/比率Z-score进行均值回归交易。至少需要两个品种。
category: strategy
---
# 配对交易策略

## 目的

选择两个高度相关的品种（如同行业股票或 BTC/ETH），监控它们的价格比率（或价差）偏离均值的程度，在极端偏离时反向交易，等待均值回归。

## 信号逻辑

1. **计算价格比率**：`ratio = close_A / close_B`
2. **滚动均值和标准差**：`mean = ratio.rolling(lookback).mean()`，`std = ratio.rolling(lookback).std()`
3. **Z-score**：`z = (ratio - mean) / std`
4. **信号生成**：
   - Z < -entry_z → 做多A，做空B（比率过低，预期回归）
   - Z > +entry_z → 做空A，做多B（比率过高，预期回归）
   - |Z| < exit_z → 平仓（已回归至均值附近）

## 实现说明

- 配对交易需要**恰好两个品种**（`codes` 数组长度 = 2）
- 第一个品种为A（`leg1`），第二个品种为B（`leg2`）
- A和B的信号方向相反：当A做多时，B做空，反之亦然
- **仅支持等权分配**：A和B各占50%资金，不做精确的对冲比率计算

## 参数

| 参数 | 默认值 | 说明 |
|------|--------|------|
| lookback | 60 | 计算均值和标准差的回溯窗口 |
| entry_z | 2.0 | 入场Z-score阈值 |
| exit_z | 0.5 | 出场Z-score阈值 |

## 示例 `config.json`

```json
{
  "source": "tushare",
  "codes": ["601318.SH", "601628.SH"],
  "start_date": "2023-01-01",
  "end_date": "2024-12-31",
  "initial_cash": 1000000,
  "commission": 0.001,
  "extra_fields": null
}
```

加密货币版本：
```json
{
  "source": "okx",
  "codes": ["BTC-USDT", "ETH-USDT"],
  "start_date": "2024-01-01",
  "end_date": "2024-12-31",
  "initial_cash": 1000000,
  "commission": 0.001,
  "extra_fields": null
}
```

## 常见陷阱

- `codes` 必须恰好包含2个品种，不能多也不能少
- 两个品种的日期索引必须对齐（使用内连接），否则比率计算会出错
- 在回溯窗口填满之前，Z-score 为 `NaN`，因此信号应填充为0
- 不要对A和B生成同方向信号；配对交易本质上是多空对冲

## 依赖

```bash
pip install pandas numpy
```

## 信号约定

- 品种A：`0.5` = 做多，`-0.5` = 做空，`0` = 空仓
- 品种B：方向与A相反
