---
name: data-routing
category: data-source
description: 数据源选择决策树。在任何回测或数据获取任务之前加载此技能，以选择最佳可用数据源。
---

## 数据源概览

| 来源 | 市场 | 需要认证 | 网络 | 技能 |
|--------|---------|---------------|---------|-------|
| tushare | A 股、基金、期货、宏观 | 是（`TUSHARE_TOKEN`） | 中国网络 | tushare |
| akshare | A 股、美股、港股、期货、宏观、外汇 | 否 | 无限制 | akshare |
| yfinance | 美股、港股、ETF | 否 | 需要访问 Yahoo Finance | yfinance |
| okx | 加密货币（OKX 交易所） | 否 | 需要访问 okx.com | okx-market |
| ccxt | 加密货币（100+ 交易所） | 否 | 需要访问交易所 | ccxt |

## 决策树

### 回测场景（编写 config.json）

使用 `source: "auto"`——运行器根据代码模式自动路由，并在主数据源不可用时回退到备选数据源。

除非用户明确要求，否则不需要在 config.json 中指定具体数据源。

### 分析/研究场景（编写 Python 脚本）

1. 从用户请求中识别市场类型
2. 按优先级选择数据源：

**A 股**：tushare（如已设置 TUSHARE_TOKEN）> akshare（免费备选）
**美股**：yfinance > akshare
**港股**：yfinance > akshare
**加密货币**：okx（单一交易所）> ccxt（多交易所）
**期货**：tushare > akshare
**宏观/经济**：akshare > tushare
**外汇**：akshare > yfinance

3. 加载对应技能获取 API 详情：`load_skill("akshare")`

### 可用性检查

- **tushare**：检查 `TUSHARE_TOKEN` 环境变量是否存在
- **yfinance / okx / ccxt / akshare**：免费但可能有网络限制
- 如果用户报告"连接超时"或"无法访问"，切换到同市场的备选数据源

## 代码格式参考

| 市场 | 格式 | 示例 |
|--------|--------|---------|
| A 股 | `NNNNNN.SZ/SH/BJ` | 000001.SZ, 600000.SH |
| 美股 | `TICKER.US` | AAPL.US, MSFT.US |
| 港股 | `NNN(N).HK` | 700.HK, 9988.HK |
| 加密货币 | `SYMBOL-USDT` | BTC-USDT, ETH-USDT |
| 期货 | `XXNNNN.EXCHANGE` | CU2406.SHFE |
| 外汇 | `XXX/YYY` | USD/CNY, EUR/USD |

## 回退链（运行器层）

回测运行器在市场层面实现自动回退：

```
用户请求 000001.SZ（A 股）
  -> 检测市场：a_share
  -> 尝试 tushare：缺少 TUSHARE_TOKEN -> 跳过
  -> 尝试 akshare：可用 -> 使用 akshare
  -> 成功（零配置）
```

这对用户是透明的——他们只需看到结果。
