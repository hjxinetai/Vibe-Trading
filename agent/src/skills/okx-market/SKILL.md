---
name: okx-market
description: OKX加密货币市场数据接口。使用OKX V5 REST API获取现货、衍生品、指数等加密市场数据，包括实时价格、K线、资金费率、持仓量等。无需认证，免费使用。
category: data-source
---
# OKX市场数据

## 概述

OKX V5 REST API提供全面的加密货币市场数据，涵盖现货、永续合约、交割期货、期权等。所有行情接口均为公开接口，可直接调用，无需认证。数据来自OKX，全球第二大加密货币交易所。

## 快速开始

- 安装Python运行时（推荐Python 3.9+）及所需的 `requests` 依赖。

```bash
pip install requests pandas
```

- 无需注册账户或配置Token。行情接口完全开放。
- 查阅下方接口文档，找到所需接口。
- 使用Python代码按文档获取数据。**现货行情**接口示例：

```python
import requests
import pandas as pd

BASE_URL = "https://www.okx.com/api/v5"

# Get the latest BTC-USDT market quote
resp = requests.get(f"{BASE_URL}/market/ticker", params={"instId": "BTC-USDT"})
data = resp.json()["data"][0]
print(f"BTC last price: {data['last']}  24h change: {float(data['last'])/float(data['open24h'])*100-100:.2f}%")
```

## 参数格式参考

- **产品格式（`instId`）**：
  - 现货：`BTC-USDT`、`ETH-USDT`
  - 永续合约：`BTC-USDT-SWAP`、`ETH-USDT-SWAP`
  - 交割期货：`BTC-USDT-250328`（到期日格式为 `YYMMDD`）
  - 期权：`BTC-USD-250328-95000-C`（到期日-行权价-C/P）
  - 指数：`BTC-USD`、`ETH-USD`
- **K线间隔（`bar`）**：`1m`、`3m`、`5m`、`15m`、`30m`、`1H`、`2H`、`4H`、`6H`、`12H`、`1D`、`1W`、`1M`
- **产品类型（`instType`）**：`SPOT`（现货）、`SWAP`（永续）、`FUTURES`（交割）、`OPTION`（期权）
- **时间戳**：毫秒级Unix时间戳（例如 `1773763200000`）
- **响应格式**：JSON。`code=0` 表示成功，数据在 `data` 字段中返回

## Python脚本示例

- [市场数据获取示例](scripts/market_data_example.py)
- [K线数据获取示例](scripts/candle_data_example.py)

## 行情接口列表

| ID | 接口路径 | 标题（详细文档） | 分类 | 说明 |
| ---: | :--- | :--- | :--- | :--- |
| 1 | /market/ticker | [单个行情](references/现货行情/单个行情.md) | 现货市场 | 获取单个交易产品的最新行情数据，包括最新价、买卖价、24h成交量等 |
| 2 | /market/tickers | [批量行情](references/现货行情/批量行情.md) | 现货市场 | 批量获取指定产品类型（`SPOT`/`SWAP`/`FUTURES`/`OPTION`）的所有行情数据 |
| 3 | /market/candles | [K线数据](references/现货行情/K线数据.md) | 现货市场 | 获取K线（OHLCV）数据，支持多种时间间隔 |
| 4 | /market/trades | [最近成交](references/现货行情/最近成交.md) | 现货市场 | 获取最近的逐笔成交明细 |
| 5 | /public/instruments | [交易产品列表](references/现货行情/交易产品列表.md) | 现货市场 | 获取所有可交易产品的元数据，包括最小下单量和价格精度 |
| 6 | /market/books | [深度数据](references/现货行情/深度数据.md) | 现货市场 | 获取买卖盘口深度数据 |
| 7 | /public/funding-rate | [资金费率](references/合约行情/资金费率.md) | 衍生品市场 | 获取永续合约的当前和历史资金费率 |
| 8 | /public/funding-rate-history | [历史资金费率](references/合约行情/历史资金费率.md) | 衍生品市场 | 获取永续合约的历史资金费率数据 |
| 9 | /public/mark-price | [标记价格](references/合约行情/标记价格.md) | 衍生品市场 | 获取衍生品的标记价格，用于盈亏和强平计算 |
| 10 | /public/open-interest | [持仓量](references/合约行情/持仓量.md) | 衍生品市场 | 获取衍生品的持仓量数据 |
| 11 | /public/price-limit | [限价](references/合约行情/限价.md) | 衍生品市场 | 获取衍生品当前的最高和最低限价 |
| 12 | /market/index-tickers | [指数行情](references/指数行情/指数行情.md) | 指数市场 | 获取指数价格行情数据 |
| 13 | /market/index-candles | [指数K线](references/指数行情/指数K线.md) | 指数市场 | 获取指数K线数据 |
