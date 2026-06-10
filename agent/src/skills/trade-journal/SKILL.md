---
name: trade-journal
description: 分析用户交易日志（CSV/Excel 券商导出文件）。解析同花顺/东方财富/富途/通用格式，生成交易画像和4项行为偏差诊断（处置效应、过度交易、追涨杀跌、锚定效应）。使用 `analyze_trade_journal` 工具。
category: tool
---
# 交易日志分析

## 用途

用户上传券商导出的交割单，获得诚实、数据驱动的交易画像。目前上线两层：

- **画像** — 持仓天数、频率、胜率、盈亏比、累计盈亏、最大回撤、热门标的、市场/时段分布。
- **行为偏差诊断** — 4项偏差，每项含严重程度（低/中/高）和数值证据：处置效应、过度交易、追涨杀跌、锚定效应。

策略提取 → 回测桥接将在 Phase 4c 上线。

支持的格式（自动检测）：
- **同花顺** — A股 CSV，通常 GBK 编码
- **东方财富** — A股 CSV，通常 GBK 编码
- **富途** — 港股/美股 CSV，UTF-8 编码
- **通用** — 任何包含 `datetime/symbol/side/qty/price` 列的 CSV

## 用法

**直接调用 `analyze_trade_journal` 工具。绝不要从 bash 运行 Python。**

```
analyze_trade_journal(file_path="uploads/xxx.csv")
analyze_trade_journal(file_path="uploads/xxx.csv", analysis_type="profile")
analyze_trade_journal(file_path="uploads/xxx.csv", filter_expr="2026-01 to 2026-03")
analyze_trade_journal(file_path="uploads/xxx.csv", filter_expr="symbol=600519.SH")
analyze_trade_journal(file_path="uploads/xxx.csv", filter_expr="market=china_a")
```

`analysis_type`：
- `full`（默认）— 画像 + 行为（策略仍为占位符）
- `profile` — 仅画像指标（最快）
- `behavior` — 仅4项行为偏差诊断
- `strategy` — Phase 4c 占位符

`filter_expr`（可选）：
- 日期范围：`"YYYY-MM to YYYY-MM"` 或 `"YYYY-MM-DD to YYYY-MM-DD"`
- 标的：`"symbol=600519.SH"`（精确匹配完整代码）
- 市场：`"market=china_a|us|hk|crypto"`

## 返回结构（画像子集）

```json
{
  "status": "ok",
  "file": "xxx.csv",
  "format_detected": "tonghuashun",
  "total_records": 326,
  "date_range": "2026-01-06 ~ 2026-03-28",
  "symbols_count": 42,
  "market": "china_a",
  "profile": {
    "total_trades": 326,
    "total_roundtrips": 118,
    "avg_holding_days": 3.2,
    "trade_frequency_per_week": 4.1,
    "win_rate": 0.48,
    "profit_loss_ratio": 1.35,
    "total_pnl": 18240.55,
    "max_drawdown": -9820.10,
    "top_symbols": [{"symbol": "600519.SH", "trades": 14, "total_amount": 1.02e6}, ...],
    "market_distribution": {"china_a": 326},
    "hourly_distribution": {9: 52, 10: 84, ...},
    "roundtrips_sample": [{"symbol": "600519.SH", "buy_dt": "...", "sell_dt": "...", "pnl": 3400.1, "pnl_pct": 0.021, "hold_days": 2.5}, ...]
  }
}
```

注意：盈亏使用 FIFO 批次匹配；未平仓头寸不计入胜率/盈亏比（仅计算已完成的来回交易）。

## 向用户展示结果

生成一份**单页 Markdown 报告**，使用用户的语言。先展示核心数字，然后逐节展开。保持紧凑 — 这是散户在手机上快速浏览的内容。

### 报告模板

```
## 你的交易画像 — {date_range}

**总体**
- 交易笔数：{total_trades}（完整来回 {total_roundtrips} 次）
- 平均持仓：{avg_holding_days} 天
- 交易频率：{trade_frequency_per_week} 次/周
- 胜率：{win_rate:.0%}
- 盈亏比：{profit_loss_ratio}
- 累计盈亏：{total_pnl}
- 最大回撤：{max_drawdown}

**最常交易的标的**（前 5 名）
| 标的 | 笔数 | 成交额 |
|------|------|--------|
| ... | ... | ... |

**市场分布**
{market_distribution}

**交易时段**
{hourly_distribution — 突出高峰时段}

**一句话观察**
（根据数据写 1-2 句：过度交易？只做窄范围标的？集中在某时段？）
```

指导原则：
- 如果 `win_rate < 0.4` 且 `profit_loss_ratio < 1.0` → 明确警告：胜率和盈亏比双低。询问是否需要行为偏差诊断（Phase 4b）或冷静期现实检查。
- 如果 `avg_holding_days < 1` 且 `trade_frequency_per_week > 15` → 标记日内交易为主的模式，提示分钟级回测可能更合适。
- 如果 `symbols_count <= 3` → 集中度风险；询问是否需要行业分散化检查。

## 后续对话

初始报告后，用户通常会问：
- **时间切片**："3 月份表现怎么样" → 使用 `filter_expr="2026-03-01 to 2026-03-31"` 重新调用。
- **标的深入**："茅台这只赚了多少" → `filter_expr="symbol=600519.SH"`。
- **市场拆分**："港股和美股分开看" → 两次调用，`market=hk` 和 `market=us`。
- **假设场景**（"如果我严格止损 -5%"）→ Phase 4b 功能；目前告知用户此功能在路线图中。

不要重新上传 — 文件路径在同一会话的后续工具调用中仍然有效。

## 错误处理

- `File not found` / `Unsupported extension` — 要求用户重新上传。
- `Unrecognized trade journal format` — 将检测到的列名分享给用户，要求他们将关键列重命名为：`datetime, symbol, side, quantity, price, amount, fee`（通用回退）。
- `No trade records parsed` — 可能是空文件或仅含表头；要求用户确认导出文件包含实际成交记录。

## 行为偏差诊断（结构）

在 `result["behavior"]` 下：

```json
{
  "disposition_effect": {
    "severity": "high",
    "ratio_loss_to_win_hold": 1.69,
    "avg_winner_hold_days": 7.4,
    "avg_loser_hold_days": 12.5,
    "evidence": "亏损来回持仓12.5天 vs 盈利7.4天（比率1.69）。典型处置效应模式。"
  },
  "overtrading": {
    "severity": "high",
    "busy_day_avg_pnl": -2632,
    "quiet_day_avg_pnl": 759,
    "evidence": "忙碌日（≥3笔交易）平均盈亏-2632；安静日（≤1笔）平均盈亏+759。高活跃度损害收益。"
  },
  "chasing_momentum": {
    "severity": "medium",
    "chase_ratio": 0.5,
    "buys_evaluated": 4,
    "evidence": "4笔买入中2笔（50%）出现在同一标的涨幅>3%之后。存在一定追涨倾向。"
  },
  "anchoring": {
    "severity": "high",
    "anchored_symbol_ratio": 0.83,
    "symbols_evaluated": 6,
    "anchored_symbols": [...],
    "evidence": "6个频繁交易标的中5个停留在窄价格带（CV<5%）。强烈锚定效应。"
  }
}
```

### 检测逻辑（用于面向用户的解释）

| 偏差 | 指标 | 中度 | 高度 |
|------|--------|--------|------|
| **处置效应** | 亏损平均持仓 / 盈利平均持仓 | ≥ 1.2 | ≥ 1.5 |
| **过度交易** | （安静日 - 忙碌日）/ |安静日| 盈亏差距 | ≥ 0.3 | ≥ 1.0 |
| **追涨杀跌** | 3笔滚动+3%涨幅后买入的比例 | ≥ 40% | ≥ 60% |
| **锚定效应** | ≥5笔交易标的价格 CV < 5% 的比例 | ≥ 33% | ≥ 66% |

### 报告章节（中文）

```
## 行为偏差诊断

| 偏差 | 严重程度 | 核心证据 |
|------|----------|----------|
| 处置效应 | {high/medium/low} | {evidence} |
| 过度交易 | {...} | {...} |
| 追涨杀跌 | {...} | {...} |
| 锚定效应 | {...} | {...} |

**改进建议**（根据检测到的 high/medium 项生成）：
- 处置效应 high → 写死止损（例如 -8%），盈利持仓不要过早兑现
- 过度交易 high → 每日交易次数 <= N 的硬约束
- 追涨杀跌 high → 改买回调而不是新高，设置"涨幅 X% 以上当日不追"规则
- 锚定效应 high → 扩宽价格带，不要死守某个"心理价"
```

## Phase 4c 预览（尚未实现）

策略提取 → SignalEngine 代码生成 → 自动回测将在 Phase 4c 上线。
当用户询问时，如实告知并转而提供行为偏差诊断（已上线）。
