---
name: technical-basic
description: 核心技术指标集合（趋势 EMA/ADX + 均值回归 BB/RSI + 量价 OBV/量比），通过三维投票生成复合信号。纯 pandas 实现，适用于任意 OHLCV 数据。
category: strategy
---
# 核心技术指标集合

## 目的

将三种经典西方技术分析方法组合为一个复合信号引擎：

| 维度 | 指标 | 用途 |
|------|------|------|
| 趋势 | EMA(12/26) + ADX(14) | 判断方向和趋势强度 |
| 均值回归 | 布林带(20,2) + RSI(14) | 检测超买和超卖状态 |
| 量价 | OBV + 量比 | 确认成交量参与度 |

## 信号逻辑

三维投票机制：
- **做多**：趋势看涨 + RSI 未超买 + OBV 上升
- **做空**：趋势看跌 + RSI 未超卖 + OBV 下降
- **观望**：信号混合

## 关键实现细节

- RSI 和 ADX 使用 **Wilder EWM**（`ewm(alpha=1/period)`），而非滚动均值
- 完整 ADX 链条：+DM/-DM → TR → +DI/-DI → DX → ADX
- OBV = `(volume * sign(close.diff())).cumsum()`

## 参数

所有参数均有默认值，可在实例化时覆盖：

| 参数 | 默认值 | 说明 |
|------|--------|------|
| ema_fast | 12 | 快速 EMA 周期 |
| ema_slow | 26 | 慢速 EMA 周期 |
| adx_period | 14 | ADX 计算周期 |
| adx_threshold | 25.0 | ADX 趋势强度阈值 |
| bb_window | 20 | 布林带窗口 |
| bb_std | 2.0 | 布林带标准差倍数 |
| rsi_period | 14 | RSI 周期 |
| rsi_oversold | 30 | RSI 超卖阈值 |
| rsi_overbought | 70 | RSI 超买阈值 |
| vol_ma_period | 20 | 成交量移动平均周期 |
| obv_ma_period | 20 | OBV 移动平均周期 |

## 依赖

```bash
pip install pandas numpy requests
```

## 信号约定

- `1` = 做多，`-1` = 做空，`0` = 观望
