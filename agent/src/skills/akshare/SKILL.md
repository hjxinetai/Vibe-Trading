---
name: akshare
category: data-source
description: AKShare金融数据聚合器（18k+ stars）。免费，无需API密钥。覆盖A股、美股、港股、期货、宏观、外汇。tushare和yfinance的主要备选方案。
---

## 概述

AKShare是一个完全免费、开源的Python金融数据库。无需注册或API密钥。它从公开来源（新浪、东方财富等）聚合数据，覆盖中国和全球市场。

- GitHub: https://github.com/akfamily/akshare (18k+ stars)
- 安装：`pip install akshare`

## 快速上手

```python
import akshare as ak

# A股日线OHLCV（前复权）
df = ak.stock_zh_a_hist(symbol="000001", period="daily",
                         start_date="20240101", end_date="20260101", adjust="qfq")

# 美股日线
df = ak.stock_us_hist(symbol="105.AAPL", period="daily",
                       start_date="20240101", end_date="20260101", adjust="qfq")

# 港股日线
df = ak.stock_hk_hist(symbol="00700", period="daily",
                       start_date="20240101", end_date="20260101", adjust="qfq")
```

## Top 10高频接口

### A股

| 函数 | 描述 | 关键参数 |
|------|------|---------|
| `stock_zh_a_hist()` | A股OHLCV | symbol, period, start_date, end_date, adjust |
| `stock_zh_a_spot_em()` | A股实时行情 | （无） |
| `stock_individual_info_em()` | 股票基本信息 | symbol |
| `stock_zh_a_hist_min_em()` | 分钟K线 | symbol, period(1/5/15/30/60) |

### 美股 / 港股

| 函数 | 描述 | 关键参数 |
|------|------|---------|
| `stock_us_hist()` | 美股OHLCV | symbol（如"105.AAPL"）, period, start_date, end_date |
| `stock_hk_hist()` | 港股OHLCV | symbol（如"00700"）, period, start_date, end_date |

### 宏观 / 外汇 / 期货

| 函数 | 描述 |
|------|------|
| `macro_china_gdp()` | 中国GDP数据 |
| `macro_china_cpi()` | 中国CPI数据 |
| `futures_main_sina()` | 期货主力合约行情 |
| `currency_boc_sina()` | 中行外汇汇率 |

## 列名

AKShare默认返回中文列名：

| 中文 | 英文 | 描述 |
|------|------|------|
| 日期 | date | 交易日期 |
| 开盘 | open | 开盘价 |
| 最高 | high | 最高价 |
| 最低 | low | 最低价 |
| 收盘 | close | 收盘价 |
| 成交量 | volume | 成交量 |
| 成交额 | amount | 成交额 |
| 涨跌幅 | pct_change | 涨跌幅% |
| 换手率 | turnover_rate | 换手率 |

## 日期格式

- 输入：`YYYYMMDD`字符串（如`"20240101"`）
- 输出：`日期`列为字符串，用`pd.to_datetime()`转换

## 标的格式

- A股：纯数字`"000001"`（无.SZ后缀）
- 美股：`"105.AAPL"`（NASDAQ前缀105），`"106.BABA"`（NYSE前缀106）
- 港股：`"00700"`（5位零填充）

## 内置加载器

项目在`backtest/loaders/akshare_loader.py`内置了AKShare DataLoader。回测时，当tushare/yfinance不可用时，运行器自动回退到AKShare。

## 参考文档

对于较少使用的接口，参见`references/`子目录或官方文档 https://akshare.akfamily.xyz/
