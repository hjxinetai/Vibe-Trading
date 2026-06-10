---
name: ccxt
category: data-source
description: CCXT统一加密货币交易所库（100+交易所）。免费公共市场数据。OKX不可用时的备选方案。
---

## 概述

CCXT是一个统一的加密货币交易所交易库，支持100+交易所，包括Binance、Bybit、OKX、Coinbase、Kraken等。公共市场数据（OHLCV、行情、订单簿）无需API密钥。

- GitHub: https://github.com/ccxt/ccxt (35k+ stars)
- 安装：`pip install ccxt`

## 快速上手

```python
import ccxt

exchange = ccxt.binance({"enableRateLimit": True})

# 获取日线OHLCV
ohlcv = exchange.fetch_ohlcv("BTC/USDT", "1d", limit=100)
# 返回：[[timestamp, open, high, low, close, volume], ...]

# 获取行情
ticker = exchange.fetch_ticker("ETH/USDT")
print(f"ETH price: {ticker['last']}")
```

## 关键方法

| 方法 | 描述 | 返回值 |
|------|------|--------|
| `fetch_ohlcv(symbol, timeframe, since, limit)` | 历史K线 | `[[ts, o, h, l, c, v], ...]` |
| `fetch_ticker(symbol)` | 最新行情 | `{last, bid, ask, volume, ...}` |
| `fetch_tickers(symbols)` | 批量行情 | `{symbol: ticker}` |
| `fetch_order_book(symbol, limit)` | 订单簿 | `{bids, asks, timestamp}` |
| `fetch_trades(symbol, since, limit)` | 最近成交 | `[{price, amount, side, timestamp}, ...]` |

## 时间周期

`1m`, `3m`, `5m`, `15m`, `30m`, `1h`, `2h`, `4h`, `6h`, `12h`, `1d`, `1w`, `1M`

注意：并非所有交易所都支持所有时间周期。使用`exchange.timeframes`查看。

## 标的格式

CCXT使用斜杠格式：`BTC/USDT`, `ETH/BTC`, `SOL/USDT`

项目的DataLoader会自动将`BTC-USDT`（连字符）转换为`BTC/USDT`（斜杠）。

## 交易所选择

通过环境变量设置：`CCXT_EXCHANGE=binance`（默认）

常用交易所：`binance`, `bybit`, `okx`, `coinbase`, `kraken`, `bitget`, `gate`

## 内置加载器

项目在`backtest/loaders/ccxt_loader.py`内置了CCXT DataLoader。当OKX加载器不可用时作为备选方案。

## 分页

对于长历史数据，CCXT通过`since`参数（毫秒时间戳）分页。内置加载器自动处理（最多200页）。
