---
name: defi-yield
description: DeFi 收益率分析与优化——借贷利率、LP 收益、质押回报、收益耕作策略、风险调整收益比较及协议层面可持续性评估。
category: crypto
---
# DeFi 收益率分析与优化

## 概述

分析和比较 DeFi 协议间的收益率——借贷、流动性提供、质押和收益耕作——以识别最佳风险调整机会并评估可持续性。DeFi 收益率是加密市场杠杆需求、资本配置和协议健康的实时代理指标。

## 核心概念

### 1. DeFi 收益来源

| 收益来源 | 机制 | 典型 APY 范围 | 风险等级 |
|-------------|-----------|-------------------|------------|
| 借贷（供给） | 从借款人赚取利息 | 1-15%（稳定币 3-8%） | 低-中 |
| 借贷成本 | 借款人支付的利息 | 3-20% | 不适用（成本端） |
| LP 手续费（AMM） | DEX 交易费分成 | 5-50%（因交易对而异） | 中-高 |
| 质押 | 验证者/委托奖励 | 3-15% | 低-中 |
| 流动性挖矿 | 协议代币激励 | 10-500%（不可持续） | 高 |
| 再质押 | 再质押的质押收益 | 5-20%（ETH + AVS 奖励） | 中-高 |
| 积分耕作 | 链下积分 → 未来空投 | 未知（投机性） | 极高 |

### 2. 借贷利率分析

**借贷利率作为市场信号：**

```python
# 高借款利率 = 高杠杆需求 = 看涨情绪
# 低借款利率 = 低杠杆需求 = 看跌/观望

def lending_rate_signal(borrow_rate_stable, borrow_rate_eth):
    """分析 DeFi 借贷利率以判断市场情绪。"""
    if borrow_rate_stable > 15:
        stable_signal = "extreme_demand"    # 通过稳定币借款加杠杆做多
    elif borrow_rate_stable > 8:
        stable_signal = "elevated_demand"
    elif borrow_rate_stable > 3:
        stable_signal = "normal"
    else:
        stable_signal = "low_demand"        # 熊市，无人借款

    if borrow_rate_eth > 10:
        eth_signal = "extreme_demand"       # 做空或杠杆策略
    elif borrow_rate_eth > 5:
        eth_signal = "elevated"
    else:
        eth_signal = "low_demand"

    return stable_signal, eth_signal
```

**主要借贷协议：**

| 协议 | 链 | 专长 | TVL 范围 |
|----------|-------|---------------|-----------|
| Aave V3 | 多链 | 蓝筹借贷，机构级 | $10-20B |
| Compound V3 | Ethereum, Base | 保守，以 USDC 为主 | $3-5B |
| MakerDAO/Sky | Ethereum | 基于 CDP 的 DAI/USDS 铸造 | $8-15B |
| Morpho | Ethereum | 利率优化，P2P 匹配 | $3-8B |
| Spark | Ethereum | MakerDAO 借贷分支 | $2-5B |
| Kamino | Solana | 集中流动性 + 借贷 | $1-3B |

### 3. LP 收益分析

**无常损失（IL）—— LP 仓位的核心风险：**

```python
def impermanent_loss(price_ratio_change):
    """
    计算 50/50 AMM 池的无常损失。
    price_ratio_change: 波动资产的新价格 / 旧价格。
    """
    r = price_ratio_change
    il = 2 * (r ** 0.5) / (1 + r) - 1
    return il * 100  # 以百分比返回

# 示例：
# 价格 +25% → IL = -0.6%
# 价格 +50% → IL = -2.0%
# 价格 +100%（2倍） → IL = -5.7%
# 价格 +200%（3倍） → IL = -13.4%
# 价格 -50% → IL = -5.7%
# 价格 -75% → IL = -20.0%
```

**LP 收益 = 手续费收入 + 代币激励 - 无常损失**

```python
def net_lp_yield(fee_apy, incentive_apy, estimated_il_annualized):
    """计算风险调整后的 LP 收益。"""
    gross_yield = fee_apy + incentive_apy
    net_yield = gross_yield - abs(estimated_il_annualized)
    return net_yield

# 示例：ETH/USDC 池
# 手续费 APY：15%，激励 APY：20%，预估 IL：8%
# 净收益：15% + 20% - 8% = 27%
```

**LP 池评估标准：**

| 指标 | 良好 | 一般 | 避免 |
|--------|------|----------|-------|
| 手续费 APY / TVL | > 10% | 5-10% | < 5% |
| IL 风险（基于交易对波动率） | < 5% 年化 | 5-15% | > 15% |
| TVL 稳定性（30 天变化） | 增长或稳定 | 下降 < 10% | 下降 > 30% |
| 成交量/TVL 比率 | > 0.5 倍日频 | 0.1-0.5 倍 | < 0.1 倍 |
| 激励依赖度 | < 收益的 30% | 30-70% | > 70%（不可持续） |

### 4. 质押收益分析

**ETH 质押生态：**

| 方式 | APY | 风险 | 流动性 |
|--------|-----|------|-----------|
| 独立验证者 | ~3.5% | 罚没、宕机 | 锁定（退出队列） |
| Lido（stETH） | ~3.3% | 智能合约、治理 | 流动（stETH 可交易） |
| Rocket Pool（rETH） | ~3.2% | 智能合约，更去中心化 | 流动 |
| Coinbase（cbETH） | ~3.0% | 托管、监管 | 流动 |
| EigenLayer 再质押 | ~3.5% + AVS 奖励 | 智能合约、罚没风险 | 半流动 |

**质押收益信号：**
```python
# ETH 质押收益趋势
# 收益上升 = 更多交易/MEV = 网络活动增加（看涨）
# 收益下降 = 活动减少 = 网络降温

# 再质押收益溢价
restaking_premium = eigenlayer_yield - native_staking_yield
if restaking_premium > 3:
    signal = "high_restaking_demand"     # AVS 需求强劲
elif restaking_premium > 1:
    signal = "moderate_premium"
else:
    signal = "low_premium"               # 再质押风险未获补偿
```

### 5. 收益可持续性评估

**"真实收益"测试：**

```python
def yield_sustainability(protocol):
    """
    真实收益 = 由实际经济活动（手续费、收入）支撑的收益
    代币收益 = 由代币排放（通胀性，不可持续）支撑的收益
    """
    total_yield_usd = protocol.total_yield_distributed_per_year
    fee_revenue_usd = protocol.annual_fee_revenue
    token_emission_usd = protocol.annual_token_emissions_at_market_price

    real_yield_pct = fee_revenue_usd / total_yield_usd * 100
    token_yield_pct = token_emission_usd / total_yield_usd * 100

    if real_yield_pct > 80:
        sustainability = "highly_sustainable"   # 收入支撑
    elif real_yield_pct > 50:
        sustainability = "partially_sustainable"
    elif real_yield_pct > 20:
        sustainability = "emission_dependent"    # 主要依赖代币激励
    else:
        sustainability = "ponzi_risk"            # 几乎完全由代币支撑

    return sustainability, real_yield_pct
```

**不可持续收益的警示信号：**
1. APY > 100% 且无明确收入来源 → 代币排放将稀释至零
2. 协议 TVL 增长但代币价格下跌 → 游资追逐收益
3. 收益逐月下降而 TVL 稳定 → 排放正在削减
4. 协议治理投票增加排放 → 短期拉升，长期稀释
5. 多重收益来源叠加（借贷 + LP + 质押 + 积分） → 复杂性掩盖风险

### 6. 风险调整收益比较框架

```python
def risk_adjusted_yield(opportunities):
    """在风险调整基础上比较 DeFi 机会。"""
    scored = []
    for opp in opportunities:
        # 基础收益
        base = opp.apy

        # 风险扣减
        smart_contract_risk = -2 if opp.audit_status == "unaudited" else -0.5
        il_risk = -opp.estimated_il if opp.type == "LP" else 0
        protocol_risk = -1 if opp.tvl < 50_000_000 else 0  # 小协议风险
        chain_risk = -0.5 if opp.chain != "ethereum" else 0  # 非 ETH 链风险
        sustainability_risk = -(base * 0.3) if opp.real_yield_pct < 30 else 0

        # 调整后收益
        adjusted = base + smart_contract_risk + il_risk + protocol_risk + chain_risk + sustainability_risk

        scored.append({
            "protocol": opp.name,
            "base_apy": base,
            "adjusted_apy": adjusted,
            "risk_level": opp.risk_level,
        })

    return sorted(scored, key=lambda x: x["adjusted_apy"], reverse=True)
```

## 数据来源

| 来源 | 访问方式 | 可用数据 |
|--------|--------|---------------|
| DeFi Llama Yields | 免费 | 1000+ 池/协议的 APY |
| Aave/Compound 仪表板 | 免费 | 实时借贷利率 |
| Dune Analytics | 免费 | 自定义收益查询 |
| DeBank | 免费 | 投资组合收益追踪 |
| TokenTerminal | 免费/付费 | 协议收入和盈利 |
| EigenLayer 仪表板 | 免费 | 再质押利率和 AVS 收益 |

## 输出格式

```
## DeFi 收益分析 — [日期]

### 市场收益概览
- **稳定币借贷（Aave USDC）**：X.X% 供给 APY
- **ETH 质押**：X.X% 基础 + X.X% 再质押溢价
- **顶级 LP 收益**：[池1 X%，池2 X%]
- **收益趋势**：[上升 / 稳定 / 压缩]

### 最佳机会（风险调整后）
| 排名 | 协议 | 池/策略 | 基础 APY | 调整后 APY | 风险 |
|------|----------|--------------|----------|-------------|------|
| 1 | [协议] | [池] | X.X% | X.X% | 低 |
| 2 | [协议] | [池] | X.X% | X.X% | 中 |
| 3 | [协议] | [池] | X.X% | X.X% | 中 |

### 借贷市场信号
- **稳定币借款利率**：X.X% → [高杠杆需求 / 正常 / 低]
- **ETH 借款利率**：X.X% → [做空需求 / 正常]
- **利用率**：[高 / 正常 / 低]

### 可持续性评估
| 协议 | 真实收益 % | 代币收益 % | 结论 |
|----------|-------------|---------------|---------|
| [协议] | XX% | XX% | 可持续 |
| [协议] | XX% | XX% | 依赖排放 |

### 收益策略建议
- **保守型**：[Aave/Compound 稳定币借贷，X-X% APY]
- **均衡型**：[ETH 质押 + 再质押，X-X% APY]
- **激进型**：[DEX 上对冲 IL 的 LP，X-X% 净 APY]

### 风险警告
1. [智能合约风险：协议 X 未审计]
2. [IL 风险：波动交易对 X/Y 预估 IL X%]
3. [可持续性风险：协议 Y >80% 由代币支撑]
```

## 注意事项

- DeFi 收益率高度可变，可能在数小时内发生变化；引用的 APY 为时点快照
- DeFi 中的 "APY" 通常假设需要手动操作的复利（领取 + 再质押）；实际回报可能更低
- 智能合约风险是 DeFi 中的主要风险；即使经过审计的协议也曾被利用（多签、预言机操纵）
- DeFi 收益的税务影响因司法管辖区而异；收益耕作收入在大多数国家需纳税
- 本框架仅供研究目的，不构成投资建议
