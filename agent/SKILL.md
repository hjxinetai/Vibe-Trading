---
name: vibe-trading
version: 0.1.9
description: 专业金融研究工具包 — 回测（7个引擎 + 基准对比面板）、因子分析、Alpha Zoo（452个预构建Alpha，覆盖 qlib158/alpha101/gtja191/academic）、期权定价、77个金融技能、29个多智能体群集团队、交易日志分析器，以及影子账户（提取 → 回测 → 渲染），支持7个数据源（tushare、yfinance、okx、akshare、mootdx、ccxt、futu）。
dependencies:
  python: ">=3.11"
  pip:
    - vibe-trading-ai
env:
  - name: TUSHARE_TOKEN
    description: "Tushare API 令牌，用于中国A股数据（可选 — 港股/美股/加密货币无需任何密钥即可使用）"
    required: false
  - name: OPENAI_API_KEY
    description: "兼容 OpenAI 的 API 密钥 — 仅 run_swarm（多智能体团队）需要。其他所有工具无需此密钥即可使用。"
    required: false
  - name: LANGCHAIN_MODEL_NAME
    description: "run_swarm 使用的 LLM 模型名称（例如 deepseek/deepseek-v4-pro）。仅在使用 run_swarm 时需要。"
    required: false
mcp:
  command: vibe-trading-mcp
  args: []
---

# Vibe-Trading

专业金融研究工具包，具备 AI 驱动的回测（7个引擎）、多智能体团队、77个专业技能、**Alpha Zoo**（452个预构建量化Alpha，覆盖 qlib158 / alpha101 / gtja191 / academic，支持一行命令基准测试），以及影子账户闭环 — 从交易日志中提取你的隐性交易规则，在 A股/港股/美股/加密货币市场进行回测，然后查看它们在哪里能为你带来更好的收益。

## 安装

```bash
pip install vibe-trading-ai
```

> **包名与命令：** PyPI 包名为 `vibe-trading-ai`。安装后，你将获得：
>
> | 命令 | 用途 |
> |------|------|
> | `vibe-trading` | 交互式 CLI / TUI |
> | `vibe-trading serve` | 启动 FastAPI Web 服务器 |
> | `vibe-trading-mcp` | 启动 MCP 服务器（用于 Claude Desktop、OpenClaw、Cursor 等） |

添加到你的智能体 MCP 配置中：

```json
{
  "mcpServers": {
    "vibe-trading": {
      "command": "vibe-trading-mcp"
    }
  }
}
```

### API 密钥要求

核心研究 MCP 工具在港股/美股/加密货币市场无需任何 API 密钥即可使用。`pip install` 后，回测、行情数据、因子分析、期权定价、图表形态、网页搜索、文档阅读、交易日志分析、影子账户提取/回测/报告、Alpha Zoo（452个预构建Alpha）以及全部77个技能即可立即使用。IBKR 工具需要本地 TWS / IB Gateway 会话；`run_swarm` 需要 LLM 密钥。

| 功能 | 所需密钥 | 何时需要 |
|------|----------|----------|
| 港股/美股及加密货币 | 无 | 始终免费（yfinance + OKX） |
| 中国A股数据 | `TUSHARE_TOKEN` | 仅在查询A股代码时需要 |
| 多智能体群集（`run_swarm`） | `OPENAI_API_KEY` + `LANGCHAIN_MODEL_NAME` | 群集会生成内部 LLM 工作进程 |

## 你可以做什么

### 影子账户 — 旗舰闭环

导入 CSV 券商导出文件（同花顺 / 东财 / 富途 / 通用格式），智能体将：
1. `analyze_trade_journal` — 分析你的行为特征（持仓周期、胜率、处置效应、追涨、过度交易、锚定效应）。
2. `extract_shadow_strategy` — 从你的盈利往返交易中提炼3-5条 if-then 规则。
3. `run_shadow_backtest` — 在 A股/港股/美股/加密货币市场回测这些规则，并计算与你实际交易的 delta-PnL。
4. `render_shadow_report` — 生成 HTML/PDF 报告（8个章节 + 图表），包含今日匹配信号。
5. `scan_shadow_signals` — 列出今日符合你影子入场节奏的标的（仅供研究）。

### 回测
在7个引擎（ChinaA、GlobalEquity、Crypto、ChinaFutures、GlobalFutures、Forex + 期权）和7个数据源上创建并运行量化策略：
- **港股/美股** 通过 yfinance（免费，无需 API 密钥）
- **加密货币** 通过 OKX 或 CCXT/100+交易所（免费，无需 API 密钥）
- **中国A股** 通过 Tushare（需令牌）或 AKShare（免费备选）
- **期货、外汇、宏观** 通过 AKShare（免费，无需 API 密钥）
- **港股及A股** 通过 Futu（需券商登录，可选）

示例工作流：
1. 使用 `list_skills()` 发现策略模式
2. 使用 `load_skill("strategy-generate")` 获取策略创建指南
3. 使用 `write_file()` 创建 `config.json` 和 `code/signal_engine.py`
4. 使用 `backtest()` 运行并获取指标（Sharpe、收益率、回撤等）

### 多智能体群集团队
29个预构建智能体团队，用于复杂研究：
- **投资委员会**：多空辩论 → 风险审查 → 投资经理决策
- **全球股票交易台**：A股 + 港股/美股 + 加密货币 → 全球策略师
- **加密货币交易台**：资金费率/基差 + 清算 + 资金流 → 风险经理
- **财报研究台**：基本面 + 修正 + 期权 → 财报策略师
- **宏观/利率/外汇交易台**：利率 + 外汇 + 大宗商品 → 宏观投资经理
- **量化策略台**：筛选 → 因子研究 → 回测 → 风险审计
- **风险委员会**：回撤、尾部风险、市场状态分析
- 以及另外22个专业团队

使用 `list_swarm_presets()` 查看所有团队，然后使用 `run_swarm()` 执行。

### Alpha Zoo（452个预构建Alpha）
一行命令进行截面 IC / IR / 存活-反转-死亡分类，覆盖四个内置动物园：
- **qlib158**（154个Alpha）— Microsoft Qlib 的 `Alpha158` 特征处理器，Apache-2.0 许可，锁定提交 SHA。
- **alpha101**（101个Alpha）— Kakushadze (2015) "101 Formulaic Alphas"（arXiv:1601.00991），根据论文附录编写。
- **gtja191**（191个Alpha）— 国泰君安2014年"191个短周期交易Alpha因子"研究报告。
- **academic**（6个因子）— Fama-French 5因子 + Carhart 动量因子（基于价格的诚实代理）。

每个 Alpha 附带 `__alpha_meta__`（公式 LaTeX + 主题 + 适用范围 + 预热期 + 所需列），由 AST 纯度门控 + 300行前瞻哨兵测试守护。使用 `vibe-trading alpha {list,show,bench,compare,export-manifest}` CLI、`/alpha/*` REST 路由（浏览器访问 `/alpha-zoo`），或通过 `ZooSignalEngine.from_zoo(...)` 组合多因子信号。

### 金融技能（77个）
综合知识库，涵盖：
- 技术分析（K线、艾略特波浪、一目均衡、SMC、谐波、缠论）
- 量化方法（因子研究、ML策略、配对交易、多因子）
- 风险管理（VaR/CVaR、压力测试、对冲）
- 期权（Black-Scholes、Greeks、多腿策略、收益图）
- 港股/美股（SEC文件、盈利修正、ETF资金流、ADR/H股套利）
- 加密货币交易台（资金费率、清算热力图、稳定币资金流、代币解锁、DeFi收益率）
- 行为金融学、交易日志诊断、影子账户
- 宏观分析、信用研究、行业轮动等

使用 `load_skill(name)` 访问包含代码模板的完整方法论文档。

## 可用 MCP 工具（35个）

| 工具 | 描述 | API 密钥 |
|------|------|----------|
| `list_skills` | 列出全部77个金融技能 | 无 |
| `load_skill` | 加载完整技能文档 | 无 |
| `start_research_goal` | 创建可审计的研究目标 | 无 |
| `get_research_goal` | 读取当前研究目标 | 无 |
| `add_goal_evidence` | 为研究目标附加证据 | 无 |
| `update_research_goal_status` | 更新目标生命周期状态 | 无 |
| `backtest` | 运行向量化回测引擎 | 无* |
| `factor_analysis` | IC/IR 分析 + 分层回测 | 无* |
| `analyze_options` | Black-Scholes 定价 + Greeks | 无 |
| `pattern_recognition` | 检测图表形态（头肩顶、双顶等） | 无 |
| `get_market_data` | 从6个数据源获取 OHLCV 数据（自动检测 + 备选） | 无* |
| `web_search` | 通过 DuckDuckGo 搜索网页 | 无 |
| `read_url` | 将网页获取为 Markdown | 无 |
| `read_document` | 从 PDF/DOCX/XLSX/PPTX/图片中提取文本 | 无 |
| `write_file` | 写入文件（配置、策略代码） | 无 |
| `read_file` | 读取文件内容 | 无 |
| `analyze_trade_journal` | 解析券商 CSV → 行为特征 + 诊断 | 无 |
| `extract_shadow_strategy` | 从盈利往返交易中提炼3-5条 if-then 规则 | 无 |
| `run_shadow_backtest` | 多市场回测 + delta-PnL 归因 | 无* |
| `render_shadow_report` | HTML/PDF 影子报告（8个章节 + 图表） | 无 |
| `scan_shadow_signals` | 今日符合影子节奏的标的 | 无 |
| `list_swarm_presets` | 列出多智能体团队预设 | 无 |
| `run_swarm` | 执行多智能体研究团队 | LLM 密钥 |
| `get_swarm_status` | 非阻塞式轮询群集运行状态 | 无 |
| `get_run_result` | 获取最终报告和任务摘要 | 无 |
| `list_runs` | 列出最近的群集运行及元数据 | 无 |
| `reap_stale_runs` | 终止过期的群集运行 | 无 |
| `trading_connections` | 列出可选的连接器配置 | 无 |
| `trading_select_connection` | 选择默认连接器配置 | 无 |
| `trading_check` | 检查连接器就绪状态 | 连接器应用/OAuth |
| `trading_account` | 从选定连接器读取账户摘要 | 连接器应用/OAuth |
| `trading_positions` | 从选定连接器读取持仓 | 连接器应用/OAuth |
| `trading_orders` | 从选定连接器读取未成交订单 | 连接器应用/OAuth |
| `trading_quote` | 从选定连接器读取报价快照 | 连接器应用/OAuth |
| `trading_history` | 从选定连接器读取历史K线 | 连接器应用/OAuth |

<sub>*A股代码需要 `TUSHARE_TOKEN`。港股/美股/加密货币免费。交易连接器行使用选定的连接器配置，例如 IBKR 本地 TWS/Gateway 或 Robinhood MCP OAuth。</sub>

## 快速开始

```bash
pip install vibe-trading-ai
```

就这样 — 港股/美股/加密货币市场无需任何 API 密钥。立即开始使用 `backtest`、`get_market_data`、`analyze_options`、`analyze_trade_journal`、`extract_shadow_strategy`、`web_search`、**Alpha Zoo**（`vibe-trading alpha bench --zoo gtja191 --universe csi300 --period 2018-2025`）以及全部77个技能。

## 从外部 MCP 服务器加载工具

内置智能体除了本地工具集外，还可以从你自己的外部 MCP 服务器加载工具。

> **注意：** 这是 *MCP 客户端* 路径 — 与上面列出的 MCP 插件相反。上面的插件使 Vibe-Trading 的工具可供你的智能体使用。本节则让 Vibe-Trading 自身的智能体调用来自 *你的* 服务器的工具。

### 设置

创建 `~/.vibe-trading/agent.json`：

```json
{
  "mcpServers": {
    "my-server": {
      "command": "uvx",
      "args": ["my-mcp-server"],
      "toolTimeout": 30,
      "enabledTools": ["*"]
    }
  }
}
```

普通外部 MCP 工具会自动出现在每次 `vibe-trading run` / `vibe-trading chat` 调用中。它们在本地工具之后以稳定名称注入：`mcp_<server>_<tool>`。实时券商 MCP 服务器通过连接器范围的 `trading_*` 工具使用，而不是向智能体暴露原始的 `mcp_<broker>_*` 工具。

### 官方 IBKR MCP 只读探针

将 Interactive Brokers 的官方 MCP 端点添加为只读外部服务器：

```json
{
  "mcpServers": {
    "ibkr": {
      "type": "streamableHttp",
      "url": "https://api.ibkr.com/v1/api/mcp",
      "auth": {
        "type": "oauth",
        "scopes": ["mcp.read"],
        "clientName": "Vibe-Trading",
        "cacheDir": "~/.vibe-trading/live/ibkr/oauth"
      },
      "enabledTools": ["*"]
    }
  }
}
```

使用 `vibe-trading connector authorize ibkr-live-official-mcp-readonly` 进行授权。通配符仅在此 `mcp.read` 探针中可用。通用的 `trading_account` 和 `trading_positions` 调用在 IBKR 发布 Vibe-Trading 可以安全映射的稳定读取工具名称之前保持禁用；`mcp.write` 需要显式的工具允许列表和实时订单守护处理。如果 IBKR 发布了预注册的 OAuth 客户端，请在 `auth` 中添加 `clientId` 和 `clientSecret`。

### 交易连接器配置

公开的交易接口以连接器优先。选择一个连接器配置，然后模拟/实盘只是该连接器下的一个属性。

```bash
pip install "vibe-trading-ai[ibkr]"
vibe-trading connector list
vibe-trading connector use ibkr-paper-local
vibe-trading connector configure ibkr-paper-local --yes
vibe-trading connector check
vibe-trading connector account
vibe-trading connector positions
vibe-trading connector orders
vibe-trading connector quote AAPL
vibe-trading connector history AAPL --duration "30 D" --bar-size "1 day"
```

默认端口为 TWS 模拟 `7497`、IB Gateway 模拟 `4002`、TWS 实盘只读 `7496`、IB Gateway 实盘只读 `4001`。

### 配置字段

| 字段 | 是否必填 | 默认值 | 描述 |
|------|----------|--------|------|
| `type` | stdio：否，HTTP：是 | 仅 stdio 时可推断 | 传输类型。URL 型服务器使用 `sse` 或 `streamableHttp`。 |
| `command` | stdio：是 | — | 要启动的可执行文件 |
| `args` | 否 | `[]` | 命令参数 |
| `env` | 否 | `{}` | 子进程的额外环境变量 |
| `url` | HTTP：是 | — | 远程 SSE / streamable HTTP 端点 URL |
| `headers` | 否 | `{}` | SSE / streamable HTTP 服务器的额外 HTTP 头 |
| `toolTimeout` | 否 | `30` | 工具调用取消前的秒数 |
| `enabledTools` | 否 | `["*"]` | 远程工具名称的允许列表。`["*"]` 启用所有工具 |

对于基于 URL 的传输，`type` 是必填的。智能体不再根据 URL 后缀猜测 SSE 和 streamable HTTP。

### 按会话覆盖（API）

> **安全性 — 默认禁用。** `mcpServers` 定义了子进程的 `command`/`args`/`env`，因此仅限于运维级别的信任。API 调用者**不能**通过 `POST /sessions` 注入 MCP 服务器定义，除非服务器运维人员明确选择启用。

要启用会话级别的 MCP 注入，在启动智能体之前在服务器上设置环境变量：

```bash
export ALLOW_SESSION_MCP_SERVERS=1
```

启用后，在 `session.config` 中传入 `mcpServers` 以仅针对该会话扩展或替换全局配置：

```json
{
  "config": {
    "mcpServers": {
      "research": {
        "command": "uvx",
        "args": ["research-mcp"],
        "enabledTools": ["search"]
      }
    }
  }
}
```

未设置 `ALLOW_SESSION_MCP_SERVERS=1` 时，`session.config` 中的任何 `mcpServers` 键在配置加载前会被静默移除。磁盘上的全局运维配置（`~/.vibe-trading/agent.json`）无论此标志如何始终生效。

### v1 限制

- **传输：** stdio、SSE 和 streamable HTTP。
- **执行：** 仅串行。MCP 工具不会进入并行只读路径。
- **接口：** 仅工具。资源和提示不会暴露。
- **群集：** v1 中 MCP 工具被排除在群集工作进程注册表之外。
- **热重载：** 不支持。需重启进程以使配置变更生效。

### 故障处理

| 情况 | 行为 |
|------|------|
| 缺少配置文件 | 回退到空配置 — 不加载任何 MCP 服务器 |
| 配置文件无效 | 记录警告并回退到空配置 |
| 服务器启动失败 | 跳过该服务器；本地工具和其他服务器仍正常加载 |
| 工具调用超时 | 返回标准化的错误载荷而非抛出异常 |
| 两个服务器名称在清理后冲突 | 追加确定性哈希后缀；发出运维警告 |



## 示例

**在苹果股票上回测 MACD 策略：**
> 用 MACD 交叉策略回测 AAPL（fast=12, slow=26, signal=9），时间范围2024年

**分析我的交易日志并构建影子账户：**
> 对 ~/Downloads/tonghuashun.csv 调用 analyze_trade_journal，然后以 min_support=3 调用 extract_shadow_strategy，然后对最近一年运行 run_shadow_backtest，最后运行 render_shadow_report。

**运行投资委员会审查：**
> 使用 run_swarm 的 investment_committee 预设来评估 NVDA。变量：target=NVDA.US, market=US

**沪深300因子分析：**
> 使用 pe_ttm 因子对沪深300股票运行 factor_analysis，时间范围2023年至2024年

**期权分析：**
> 使用 analyze_options：spot=100, strike=105, 90天, vol=25%, rate=3%
