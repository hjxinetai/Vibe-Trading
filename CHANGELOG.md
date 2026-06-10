# 更新日志

Vibe-Trading 的所有重要变更均记录在此文件中。
本项目遵循[语义化版本](https://semver.org/)。

## [未发布]

### 新增

### 变更

### 修复

## [0.1.9] — 2026-06-01

### 新增
- **连接器优先的券商配置（IBKR + Robinhood）。** 交易访问现在从可选择的连接器配置开始，而非独立的券商/实盘入口点；`vibe-trading connector list/use/check/account/positions/orders/quote/history` 和 MCP `trading_*` 工具共享所选配置，模拟/实盘作为连接器下的属性。IBKR 可立即作为本地只读 TWS / IB Gateway 配置使用；官方 IBKR 远程 MCP 路径已作为 OAuth `mcp.read` 探针植入，直到稳定的读取工具名称发布。Robinhood Agentic Trading 是一个有界连接器，受 OAuth、已提交授权委托、订单守卫、审计账本和即时停止开关约束。
- **Research Goal 运行时。** 具有可审计检查清单标准、预算和 `/goal` CLI 命令的长期仅研究目标，以及 REST + MCP 端点（`start_research_goal`、`get_research_goal`、`add_goal_evidence`、`update_research_goal_status`）和 Web `GoalDrawer`。
- **Swarm `retry_run`。** 使用原始预设和变量重新启动失败/过期/取消的运行；通过 `POST /swarm/runs/{id}/retry` 和 MCP `retry_run` 工具暴露（`list_runs → retry` 循环）。现在共有 36 个 MCP 工具。
- **群集工作者中操作员配置的外部 MCP 工具**（#142）和内置智能体的**远程 MCP 传输**。
- **`mootdx` A 股 OHLCV 加载器** —— 原生通达信 TCP，无需令牌，在回退链中介于 tushare 和 akshare 之间。CCXT 加载器现在读取代理环境变量以支持受限网络（#126）。
- **Hypothesis Registry CLI** —— `list / show / invalidate`。
- **严格 alpha 基准测试模式**，带强制性随机对照（#143）。

### 变更
- **CLI 拆分为 `agent/cli/` 包**（从 3216 行的单文件），带有刷新的交互式终端 UI（figlet 横幅 + 活动轨道）和单一 `cli/_version.py` 版本源。
- Swarm 状态在每次读取时从实时任务文件协调；`run_swarm` 发送 MCP 进度心跳，过期运行清理器使用逐运行阈值（#132）。
- 刷新了提供商默认模型 ID；为 CVE-2026-28277 升级了 `langgraph`。

### 修复
- **`--version` 不再漂移（#156）。** 版本从包元数据派生，回退到直接读取 `pyproject.toml` —— 不再遗留硬编码常量在发布时被遗忘。
- **会话运行状态指示器**现在可在重新连接/页面刷新/侧边栏导航后存活；**Swarm DAG** 在上游任务失败时阻止下游任务（#145）。
- **健壮性改进**：LLM 生成的信号引擎的预飞验证，带有清晰的 JSON 错误（#149），在迭代预算处优雅退出智能体循环而非无输出的 `failed`（#148），`flush + fsync` 会话消息写入在读取时跳过损坏的 JSONL 行（#147），以及 Web 编辑器中的 IME Enter 处理（#146）。
- **Full Report** 链接现在在 `runId` 存在时始终渲染，即使跨浏览器（#150）；SSE 空闲超时可通过 `VIBE_TRADING_SSE_TIMEOUT` 配置（#157）；跨市场相关性标准化时间戳，使加密货币与股票对齐（#158）。

## [0.1.8] — 2026-05-17

### 新增 — Alpha Zoo（450+ 预构建量化 Alpha）
- `agent/src/factors/` —— 基础算子（`rank`、`scale`、`ts_*`、`delta`、`decay_linear`、`signed_power`、`safe_div`、市场感知 `vwap`）和一个从每个 Alpha 模块 AST 提取元数据而无需导入的注册表。前瞻在算子层面强制执行（`delta(d>=1)`），注册表健全性检查拒绝 `+/-inf` 和超过 95% NaN 的输出。
- 4 个 Zoo 共发布 452 个 Alpha：
  - **qlib158**（154 个 Alpha）—— Microsoft Qlib `Alpha158` 特征处理器的移植，遵循 Apache-2.0，每个文件固定提交 SHA。
  - **alpha101**（101 个 Alpha）—— Kakushadze（2015）*"101 Formulaic Alphas"*（arXiv:1601.00991）的实现，从论文附录编写；相关商标字符串被有意省略。
  - **gtja191**（191 个 Alpha）—— 国泰君安 2014 年 *"191 Short-period Trading Alpha Factors"* 研究报告的实现。
  - **academic**（6 个因子）—— Fama-French 5 + Carhart 动量，作为诚实的基于价格的代理发布（非标准 FF 系列）。
- `vibe-trading alpha {list,show,bench,compare,export-manifest}` CLI 子命令。`show` 和 `export-manifest` 强制执行路径遍历防护。
- 新智能体工具：`AlphaZooTool`（浏览）和 `AlphaBenchTool`（带 Jinja2 自动转义 + 严格 CSP HTML 报告的编排器）。
- `ZooSignalEngine.from_zoo(...)` —— 复合多因子信号引擎，具有截面标准化、加权和可选的 Top-N / Bottom-N 多空转换。
- `wiki/scripts/build_alpha_library.py` —— Alpha Library 渲染器。读取 `vibe-trading alpha export-manifest` 生成的 `manifest.json`，输出 452 个 Alpha 页面和 4 个 Zoo 概览页，每个都有 `script-src 'none'` CSP。着陆页从 `content/index.json` 加载各 Zoo 计数。
- 新博客文章：*"191 个 GTJA Alpha 中哪些在 2026 年仍然有效？"*，包含汇总 IC 统计、主题分解和经过八年样本外数据仍存活的顶级 Alpha。

### 新增 — Alpha Zoo Web UI
- Vite + React 前端中 `/alpha-zoo` 的新页面，包含三个视图：浏览（4 个 Zoo 卡片 + 筛选栏 + 分页表格）、详情（公式、元数据、可折叠源代码）和基准测试运行器（表单 → SSE 流式进度 + Alive/Reversed/Dead 统计卡片 + 按 IR 排名前 5 表格 + 按主题分解图表）。布局中添加了 "Alpha Zoo" 导航入口。
- FastAPI 服务器中的四个新 REST 路由：
  - `GET /alpha/list` —— 可筛选的 Alpha 目录
  - `GET /alpha/{alpha_id}` —— 元数据 + 源代码
  - `POST /alpha/bench` —— 启动后台基准测试作业并返回 `job_id`
  - `GET /alpha/bench/{job_id}/stream` —— 服务器发送事件，包含 `progress`、`result`、`done` 和 `error` 事件类型。内存中作业状态，1 小时 TTL；无 Redis/Celery 依赖。
- 基准测试数学重构到 `agent/src/factors/bench_runner.py`，使 CLI 驱动器（`agent/scripts/w4a_run_benches.py`）和新的 API 工作器共享单一实现。

### 新增 — 安全基线
- `agent/tests/factors/test_alpha_purity.py` —— 对每个 `zoo/**/*.py` 模块进行 AST 白名单扫描（白名单：pandas、numpy、scipy.\*、`src.factors.base`、`__future__`、`typing`、`math`、`dataclasses`；禁止：`os`、`sys`、`subprocess`、`socket`、`urllib`、`requests`、`httpx`、`pathlib`、`Path`、`open`、`eval`、`exec`、`compile`、`__import__` 和 `getattr(_, "__*")`）。
- `agent/tests/factors/test_lookahead.py` —— 在 300 行合成面板上进行哨兵未来行注入；探针后行损坏必须使探针值在 1e-9 范围内不变。
- `tools/ci_grep_gates.sh` —— CI 门控，拒绝没有 `safe_load` 的 `yaml.load(`、发布构件中的任何商标名称泄露，以及 `wiki/**/*.{json,csv,html}` 中的任何逐股票代码数据泄露。
- `agent/tests/factors/conftest.py` —— 选择性加入的 `pytest-socket` 集成，在因子测试套件期间硬性失败任何尝试出站网络的测试。

### 新增 — 社区治理
- `CONTRIBUTING.md` —— 开发者原创证书签名要求和新 Alpha PR 的贡献者清单（纯度、前瞻、`__alpha_meta__` 形状、LaTeX 与代码匹配、每个 Zoo 的 LICENSE.md、DCO）。
- `NOTICE`（仓库根目录）—— Qlib 的 Apache-2.0 署名和声明，捆绑的 Kakushadze、GTJA 和学术基线公式为数学内容（论文散文、表格和图片未在此处复制）。
- `qlib158/`、`alpha101/`、`gtja191/` 和 `academic/` 各自的每 Zoo `LICENSE.md`，以及 `qlib158/` 的上游 `NOTICE`。

### 变更
- `agent/src/tools/factor_analysis_tool.py` 将其 IC/IR 和分层回测辅助函数提取到 `agent/src/factors/factor_analysis_core.py`，使新的 `alpha_bench_tool` 复用相同的数学。公共工具签名不变；`_compute_ic_series` 和 `_compute_group_equity` 仍可作为向后兼容的别名导入。
- `agent/cli.py` 增加了 7 行以注册 `alpha` 子命令；所有处理程序逻辑位于 `agent/src/factors/cli_handlers.py`。
- 打包：`pyproject.toml` 现在将 `zoo/**/*.yaml`、`zoo/**/*.md` 和 `zoo/**/NOTICE` 作为包数据发布；`MANIFEST.in` 递归包含 `agent/src/factors`。

### 已知限制
- `btc-usdt` 宇宙为单一资产；截面 IC 需要 ≥2 个工具，因此捆绑的 `alpha101_btc` 基准测试运行按构造返回 alive/reversed/dead = 0/0/0。请使用多符号加密货币篮子（例如 BTC + ETH + SOL + Top-N 永续合约）以获得有意义的截面结果；策划的 `crypto-majors` 宇宙计划在 0.2 版本中提供。

### 内部
- `wiki/alpha-library/manifest.json` 和 `wiki/alpha-library/content/` 是生成的构件并已 gitignore。运行 `vibe-trading alpha export-manifest --out wiki/alpha-library/manifest.json --force` 然后 `python wiki/scripts/build_alpha_library.py` 以重新生成静态站点。
