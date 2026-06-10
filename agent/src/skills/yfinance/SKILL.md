---
name: yfinance
description: yfinance 全球市场数据接口 — 通过 Yahoo Finance 获取美股、港股、ETF 和指数的 OHLCV、财务报表、内部人交易和机构持仓数据。免费，无需 API Key。
category: data-source
---
# yfinance

## 概述

yfinance 是 Yahoo Finance 的开源 Python 封装库，提供全球市场数据（美股、港股、ETF、指数），包括历史行情和实时报价。**完全免费，无需注册或 API Key。**

项目内置了 yfinance DataLoader（`backtest/loaders/yfinance_loader.py`）。回测时设置 `source: "yfinance"` 或 `source: "auto"` 即可自动调用。

## 快速上手

```bash
pip install yfinance pandas
```

```python
import yfinance as yf

# 苹果过去一年的日线行情
df = yf.download("AAPL", start="2025-01-01", end="2026-01-01", progress=False)
print(df.head())

# 腾讯（港股上市）
df = yf.download("0700.HK", start="2025-01-01", end="2026-01-01", progress=False)
print(df.head())
```

## 代码格式转换

项目使用统一的代码格式。DataLoader 会自动转换为 yfinance 格式：

| 项目格式 | yfinance 格式 | 市场 |
|---------------|----------------|--------|
| `AAPL.US` | `AAPL` | 美股 |
| `MSFT.US` | `MSFT` | 美股 |
| `700.HK` | `0700.HK` | 港股 |
| `9988.HK` | `9988.HK` | 港股 |
| `SPY.US` | `SPY` | 美股 ETF |

**规则：**
- 美股：去掉 `.US` 后缀 → 使用原始代码
- 港股：保留 `.HK`，数字补齐至4位（`700` → `0700`）

## 支持的数据类型

### 1. 历史 OHLCV

```python
import yfinance as yf
import pandas as pd

# 单只股票
df = yf.download("AAPL", start="2025-01-01", end="2026-01-01", progress=False)

# 批量下载
df = yf.download(["AAPL", "MSFT", "GOOGL"], start="2025-01-01", end="2026-01-01", progress=False)

# 指定周期
df = yf.download("AAPL", start="2026-03-01", end="2026-03-30",
                 interval="1h", progress=False)  # 1m/5m/15m/30m/1h/1d/1wk/1mo
```

**支持的周期：**
- 分钟级：`1m`, `2m`, `5m`, `15m`, `30m`, `60m`, `90m`
- 小时级：`1h`
- 日级及以上：`1d`, `5d`, `1wk`, `1mo`, `3mo`

**分钟数据限制：**
- `1m`：最多7天历史
- `2m/5m/15m/30m/60m/90m`：最多60天
- `1h`：最多730天
- `1d` 及以上：无限制

### 2. 公司信息

```python
ticker = yf.Ticker("AAPL")

info = ticker.info
print(f"公司: {info.get('longName')}")
print(f"行业: {info.get('industry')}")
print(f"市值: {info.get('marketCap')}")
print(f"PE: {info.get('trailingPE')}")
print(f"EPS: {info.get('trailingEps')}")
print(f"股息率: {info.get('dividendYield')}")
```

### 3. 财务报表

```python
ticker = yf.Ticker("AAPL")

# 利润表（年度）
income = ticker.financials
# 利润表（季度）
income_q = ticker.quarterly_financials

# 资产负债表
balance = ticker.balance_sheet

# 现金流量表
cashflow = ticker.cashflow

# 盈利数据
earnings = ticker.earnings
```

### 4. 分红与拆股

```python
ticker = yf.Ticker("AAPL")

# 分红历史
dividends = ticker.dividends

# 拆股历史
splits = ticker.splits

# 所有公司行为
actions = ticker.actions
```

### 5. 机构持仓

```python
ticker = yf.Ticker("AAPL")

# 机构持有者
holders = ticker.institutional_holders

# 主要持有者汇总
major = ticker.major_holders

# 内部人交易
insider = ticker.insider_transactions
```

### 6. 指数与 ETF

```python
# 主要指数
sp500 = yf.download("^GSPC", start="2025-01-01", end="2026-01-01", progress=False)  # 标普500
nasdaq = yf.download("^IXIC", start="2025-01-01", end="2026-01-01", progress=False)  # 纳斯达克
hsi = yf.download("^HSI", start="2025-01-01", end="2026-01-01", progress=False)      # 恒生指数

# ETF
spy = yf.download("SPY", start="2025-01-01", end="2026-01-01", progress=False)
qqq = yf.download("QQQ", start="2025-01-01", end="2026-01-01", progress=False)
```

### 7. 汇率

```python
# 货币对
usdcny = yf.download("CNY=X", start="2025-01-01", end="2026-01-01", progress=False)
usdhkd = yf.download("HKD=X", start="2025-01-01", end="2026-01-01", progress=False)
eurusd = yf.download("EURUSD=X", start="2025-01-01", end="2026-01-01", progress=False)
```

## 常用代码参考

### 美股

| 代码 | 公司 |
|--------|---------|
| AAPL | 苹果 |
| MSFT | 微软 |
| GOOGL | Alphabet（谷歌） |
| AMZN | 亚马逊 |
| NVDA | 英伟达 |
| META | Meta Platforms |
| TSLA | 特斯拉 |
| BRK-B | 伯克希尔·哈撒韦 |

### 港股

| 项目格式 | yfinance 格式 | 公司 |
|---------------|----------------|---------|
| 700.HK | 0700.HK | 腾讯 |
| 9988.HK | 9988.HK | 阿里巴巴 |
| 9618.HK | 9618.HK | 京东 |
| 3690.HK | 3690.HK | 美团 |
| 1810.HK | 1810.HK | 小米 |
| 2318.HK | 2318.HK | 中国平安 |

### 主要指数

| 代码 | 指数 |
|--------|-------|
| ^GSPC | 标普500 |
| ^DJI | 道琼斯工业平均指数 |
| ^IXIC | 纳斯达克综合指数 |
| ^HSI | 恒生指数 |
| ^N225 | 日经225 |
| ^FTSE | 富时100 |

### 行业 ETF

| 代码 | 行业 |
|--------|--------|
| XLK | 科技 |
| XLF | 金融 |
| XLE | 能源 |
| XLV | 医疗保健 |
| XLY | 可选消费 |
| XLP | 必需消费 |
| XLI | 工业 |
| XLU | 公用事业 |

## 回测用法

### config.json 示例

```json
{
  "source": "yfinance",
  "codes": ["AAPL.US", "MSFT.US"],
  "start_date": "2020-01-01",
  "end_date": "2026-03-30",
  "initial_cash": 1000000,
  "commission": 0.001,
  "extra_fields": null
}
```

### 跨市场自动模式

```json
{
  "source": "auto",
  "codes": ["000001.SZ", "AAPL.US", "700.HK", "BTC-USDT"],
  "start_date": "2024-01-01",
  "end_date": "2026-03-30",
  "initial_cash": 1000000,
  "commission": 0.001,
  "extra_fields": null
}
```

`source: "auto"` 根据代码格式自动路由：A股 → tushare，港股/美股 → yfinance，加密货币 → OKX。

## 注意事项

- **免费，无需 API Key**：yfinance 抓取 Yahoo Finance 公开数据 — 无需注册
- **频率限制**：高频请求可能触发 Yahoo 临时封禁 — 优先使用批量下载而非逐个代码循环
- **分钟数据范围**：受 Yahoo Finance 限制（见上表）
- **港股代码**：Yahoo Finance 使用4位数字 + `.HK`；需要时补前导零
- **复权**：`auto_adjust=True`（默认）返回前复权价格；项目加载器使用 `auto_adjust=False`
- **时区**：返回数据包含时区信息；DataLoader 会自动去除
- **不支持 extra_fields**：通过回测加载器的 yfinance 仅返回 OHLCV；PE/PB 等基本面数据需要单独调用 `yf.Ticker().info`
- **与 Tushare 的对比**：Tushare 覆盖深度 A 股数据（财务、资金流向、大宗交易等）；yfinance 覆盖全球市场但深度较低
