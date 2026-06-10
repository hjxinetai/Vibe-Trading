---
name: candlestick
description: K线形态识别引擎，纯pandas向量化实现15种经典K线形态（5种单K + 5种双K + 4种三K + 1种趋势确认），由看多/看空形态得分生成综合信号。
category: strategy
---
# K线形态识别

## 用途

识别15种经典K线形态并生成交易信号：

### 单K形态（5种）
| 形态 | 信号 | 描述 |
|------|------|------|
| 锤子线（Hammer） | 看多 | 长下影线，小实体在顶部 |
| 倒锤子线（Inverted Hammer） | 看多 | 长上影线，小实体在底部 |
| 射击之星（Shooting Star） | 看空 | 长上影线，小实体在底部（出现在上涨趋势后） |
| 十字星（Doji） | 中性 | 开盘价和收盘价几乎相等 |
| 纺锤线（Spinning Top） | 中性 | 小实体，上下影线大致相等 |

### 双K形态（5种）
| 形态 | 信号 |
|------|------|
| 看多吞没（Bullish Engulfing） | 看多 |
| 看空吞没（Bearish Engulfing） | 看空 |
| 看多孕线（Bullish Harami） | 看多 |
| 看空孕线（Bearish Harami） | 看空 |
| 刺透形态（Piercing Line） | 看多 |
| 乌云盖顶（Dark Cloud Cover） | 看空 |

### 三K形态（4种）
| 形态 | 信号 |
|------|------|
| 启明星（Morning Star） | 看多 |
| 黄昏星（Evening Star） | 看空 |
| 三白兵（Three White Soldiers） | 看多 |
| 三黑鸦（Three Black Crows） | 看空 |

## 信号逻辑

看多形态得分+1，看空形态得分-1。总分>0时做多，<0时做空，等于0时观望。

## 参数

| 参数 | 默认值 | 描述 |
|------|--------|------|
| body_pct | 0.1 | 十字星实体与振幅比值的阈值 |
| shadow_ratio | 2.0 | 影线长度与实体长度的比值 |

## 依赖

```bash
pip install pandas numpy requests
```

## 信号约定

- `1` = 做多，`-1` = 做空，`0` = 观望
