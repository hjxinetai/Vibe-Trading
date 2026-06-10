---
name: smc
description: Smart Money Concepts (ICT) 信号引擎。使用 smartmoneyconcepts 库实现机构交易学派的 BOS、ChoCH、FVG 和 Order Blocks (OB) 分析。
category: strategy
---
# Smart Money Concepts

## 目的

现代机构交易学派（ICT / Inner Circle Trader），围绕追踪"聪明钱"（机构资金）行为的核心思想：

| 概念 | 英文 | 含义 |
|------|------|------|
| 结构突破 | BOS (Break of Structure) | 趋势延续信号 |
| 特征变化 | ChoCH (Change of Character) | 趋势反转信号 |
| 公允价值缺口 | FVG (Fair Value Gap) | 价格回补目标 |
| 订单块 | Order Blocks | 机构订单集中区域 |
| 流动性 | Liquidity | 猎杀止损目标区域 |

## 信号逻辑

ChoCH 定方向 + BOS 确认 + FVG 过滤：
- **做多**：看涨 ChoCH/BOS + 存在看涨 FVG
- **做空**：看跌 ChoCH/BOS + 存在看跌 FVG
- **观望**：无结构性信号或方向冲突

## 依赖

```bash
pip install smartmoneyconcepts pandas numpy requests
```

## 参数

| 参数 | 默认值 | 说明 |
|------|--------|------|
| swing_length | 10 | 摆动高低点检测窗口 |
| close_break | True | BOS/ChoCH 是否需要收盘价突破 |

## 信号约定

- `1` = 做多，`-1` = 做空，`0` = 观望
