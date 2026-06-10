<p align="center">
  <b>English</b> | <a href="README_zh.md">中文</a> | <a href="README_ja.md">日本語</a> | <a href="README_ko.md">한국어</a> | <a href="README_ar.md">العربية</a>
</p>

<p align="center">
  <img src="assets/icon.png" width="120" alt="Vibe-Trading Logo"/>
</p>

<h1 align="center">Vibe-Trading：你的个人交易智能体</h1>

<p align="center">
  <b>一条命令，为你的智能体赋能全方位交易能力</b>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/Backend-FastAPI-009688?style=flat" alt="FastAPI">
  <img src="https://img.shields.io/badge/Frontend-React%2019-61DAFB?style=flat&logo=react&logoColor=white" alt="React">
  <a href="https://pypi.org/project/vibe-trading-ai/"><img src="https://img.shields.io/pypi/v/vibe-trading-ai?style=flat&logo=pypi&logoColor=white" alt="PyPI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-yellow?style=flat" alt="License"></a>
  <br>
  <a href="https://github.com/HKUDS/.github/blob/main/profile/README.md"><img src="https://img.shields.io/badge/Feishu-Group-E9DBFC?style=flat-square&logo=feishu&logoColor=white" alt="Feishu"></a>
  <a href="https://github.com/HKUDS/.github/blob/main/profile/README.md"><img src="https://img.shields.io/badge/WeChat-Group-C5EAB4?style=flat-square&logo=wechat&logoColor=white" alt="WeChat"></a>
  <a href="https://discord.gg/2vDYc2w5"><img src="https://img.shields.io/badge/Discord-Join-7289DA?style=flat-square&logo=discord&logoColor=white" alt="Discord"></a>
</p>

<p align="center">
  <a href="https://vibetrading.wiki/">网站</a> &nbsp;&middot;&nbsp;
  <a href="https://vibetrading.wiki/docs/">文档</a> &nbsp;&middot;&nbsp;
  <a href="#-news">新闻</a> &nbsp;&middot;&nbsp;
  <a href="#-key-features">特性</a> &nbsp;&middot;&nbsp;
  <a href="#-shadow-account">影子账户</a> &nbsp;&middot;&nbsp;
  <a href="#-demo">演示</a> &nbsp;&middot;&nbsp;
  <a href="#-quick-start">快速开始</a> &nbsp;&middot;&nbsp;
  <a href="#-examples">示例</a> &nbsp;&middot;&nbsp;
  <a href="#-api-server">API / MCP</a> &nbsp;&middot;&nbsp;
  <a href="#-roadmap">路线图</a> &nbsp;&middot;&nbsp;
  <a href="#-contributing">贡献</a>
</p>

<p align="center">
  <a href="#-quick-start"><img src="assets/pip-install.svg" height="45" alt="pip install vibe-trading-ai"></a>
</p>

---

## 📰 新闻

- **2026-06-01** 🚀 **v0.1.9 发布**（`pip install -U vibe-trading-ai`）：汇总了 0.1.8 以来的所有更新。连接器优先的券商配置（IBKR 本地只读 TWS / IB Gateway + Robinhood Agentic Trading，受 OAuth、已提交授权委托、订单守卫、审计账本和即时停止约束）。Research Goal 运行时覆盖 CLI / REST / MCP / Web。Swarm 改进 —— 实时协调 + MCP 心跳保活、操作员配置的工作者 MCP 工具、严格的 alpha 基准随机对照，以及新的 `retry_run` 用于重新启动失败/过期的运行（现在共 **36 个 MCP 工具**）。`agent/cli/` 包重构，带有刷新的终端 UI，`mootdx` 无令牌 A 股加载器，以及回测/智能体循环/会话的健壮性改进。`--version` 现在始终与已安装的包匹配，修复了 0.1.8 的漂移问题（[#156](https://github.com/HKUDS/Vibe-Trading/issues/156)）。
- **2026-05-31** 🔌 **连接器优先的券商架构（IBKR + Robinhood）**：交易访问现在从可选择的连接器配置开始，而非独立的券商/实盘入口点。`vibe-trading connector list/use/check/account/positions/orders/quote/history` 和 MCP `trading_*` 工具共享同一所选配置，模拟/实盘是连接器的属性。IBKR 可通过本地只读 TWS / IB Gateway 配置立即使用，而官方 IBKR 远程 MCP 路径已作为 OAuth `mcp.read` 探针植入，直到稳定的读取工具名称可用。Robinhood Agentic Trading 仍为有界的实盘 MCP 连接器，受 OAuth、已提交授权委托、订单守卫、审计账本和即时停止约束。
- **2026-05-30** 🧰 **健壮性改进 —— 回测、智能体循环、会话**：LLM 生成的信号引擎现在在实例化前通过预飞接口验证，捕获循环自导入、缺失的 `generate()`、无默认值的 `__init__` 参数和错误的返回类型，提供可操作的 JSON 错误而非原始回溯（[#149](https://github.com/HKUDS/Vibe-Trading/pull/149)）；后续更新将源级 AST 验证错误通过相同的简洁 JSON 封装路由。智能体循环不再将所有 50 次迭代消耗为无输出的 `failed` 状态 —— 它在迭代预算的 80% 处镜像群集工作者的收尾提示，并在最后一次迭代时丢弃工具定义以强制最终文本回答（[#148](https://github.com/HKUDS/Vibe-Trading/pull/148)），仅在运行中触发，不会取代研究目标上下文。会话消息写入现在每次追加都 `flush + fsync`，使昂贵的 AI 响应在写入中途崩溃后仍能存活，读取路径跳过损坏的 JSONL 行（记录前 200 个字符用于恢复），而不是让整个 `/messages` 端点返回 500 错误（[#147](https://github.com/HKUDS/Vibe-Trading/pull/147)）。Web 编辑器还修复了 IME Enter 处理，使组合确认的 Enter 不再在输入中途提交（[#146](https://github.com/HKUDS/Vibe-Trading/pull/146)）。
<details>
<summary>更早的新闻</summary>

- **2026-05-29** 🔐 **Robinhood Agentic Trading 支持（选择性加入，有界自主）**：添加了对 Robinhood Agentic Trading（远程 MCP，OAuth）的支持。默认关闭且只读；智能体仅在用户提交的授权委托内行动（标的/订单规模/敞口/杠杆/日限额），具有文件系统级即时终止开关、先发平仓、授权委托自动过期、完整审计账本和持久自主运行器。不托管资金，不运营交易场所 —— 券商持有资金并执行；我们仅传递意图。实验性功能，使用风险自负。
- **2026-05-28** 🧪 **Swarm 安全 + 严格 Alpha 门控 + 工作者 MCP**：Swarm DAG 在上游失败时阻止下游任务（[#145](https://github.com/HKUDS/Vibe-Trading/pull/145)）。新的 `run_bench_strict()` 添加了同宇宙随机对照 + 样本外拆分，以捕获仅跟踪市场 Beta 的因子（[#143](https://github.com/HKUDS/Vibe-Trading/pull/143)，感谢 @Soli22de）。Swarm 工作者可调用操作员配置的外部 MCP 服务器，信任边界已固定（[#142](https://github.com/HKUDS/Vibe-Trading/pull/142)，感谢 @shadowinlife）。
- **2026-05-27** 📊 **mootdx A 股数据源 + 输出优化**：新的 `mootdx` 加载器使用原生通达信 TCP 协议获取 A 股 OHLCV（无需认证，无 IP 速率限制，日线 + 日内 25 页回溯分页），在回退链中介于 tushare 和 akshare 之间（[#107](https://github.com/HKUDS/Vibe-Trading/issues/107)）。CCXT 加载器现在读取 `HTTP_PROXY/HTTPS_PROXY/ALL_PROXY`，使 Binance/OKX 公共数据可在受限网络中使用（[#126](https://github.com/HKUDS/Vibe-Trading/pull/126)，感谢 @ruok808）。最终答案渲染也移除了 CLI 和 Web 上丑陋的全宽 `---` 水平分隔线：系统提示现在引导智能体使用 Markdown 表格和 `##` 标题，CLI 渲染器作为纵深防御去除独立的水平线，聊天气泡隐藏任何漏网的 `<hr>`（[#139](https://github.com/HKUDS/Vibe-Trading/issues/139)，感谢 @sdwxm188）。
- **2026-05-26** ✅ **Research Goal 生命周期闭环**：Goal 模式现在表现得像真正的任务运行器：Web UI 目标创建会创建或绑定会话并立即发送启动轮次；活跃目标可在 Web/API/CLI/MCP 之间继续、编辑、取消和完成；智能体从当前目标快照（标准、证据、声明、待办项）推进，而非仅从原始提示推进。已覆盖但仍活跃的目标现在进入审计/状态更新，而非静默停止，在后端、CLI、MCP 和前端事件中均有回归覆盖。

- **2026-05-25** 🧼 **更清爽的聊天 UI + 编辑器工作流**：Web UI 让聊天聚焦于下一步操作：上传、群集和研究目标模式现在位于编辑器 `+` 菜单后面，而非浮动面板。活跃上下文以紧凑标签显示在输入框上方，目标详情仅在需要时内联展开。UI 还移除了旧的自定义 i18n 层，改为直接英文文案，将完整报告卡片限制为值得报告的运行，并强化了本地开发启动/状态报告以实现可靠的浏览器冒烟测试。
- **2026-05-24** 🎯 **Research Goal 运行时**：在后端、CLI、API/MCP、SSE 和 Web UI 中添加了会话范围的 Research Goal 层。目标持久化声明、验收标准、证据行、预算和完成策略；智能体工具可以创建目标和附加证据；`/goal` 为 CLI 提供直接入口点；REST/MCP 暴露目标快照和证据写入；SSE 保持聊天客户端刷新。后续审计修复锁定了已验证证据，阻止了通过智能体工具的实盘交易风险层级，将 CLI 创建的目标连接到后续轮次，在会话删除时清理目标账本，启用了全部重放，并修复了跨会话前端竞争。
- **2026-05-23** 🖥️ **交互式 CLI 刷新**：终端前门现在以更大的 Vibe-Trading 横幅、更清爽的提示分隔符、前一轮回顾、运行后计时和 Claude Code 风格的活动轨道打开，用于实时智能体工作。工具调用、Web/数据获取、Shell 风格操作、Markdown 答案和管道表格以更可读的转录格式渲染，而管道或非 TTY 运行保持纯文本输出以用于自动化。生成的 CLI 截图现在被视为本地构件而非提交的文档文件，保持仓库更轻量。
- **2026-05-22** 🧭 **Swarm 恢复 + MCP 心跳保活**：Swarm 状态现在在每次读取时从实时任务文件协调，因此 API/MCP/SSE/列表视图恢复崩溃或过期的运行，而非显示永久的 `running` 快照。`run_swarm` 在轮询时发送 MCP 进度心跳，固定首帧为 `swarm_started run_id=<id>`，用于传输断开后重新连接的客户端；工作者现在通过 LLM 流式传输、基础数据获取和工具执行进行心跳。过期运行清理器使用逐运行阈值并从任务状态派生终止状态，`SwarmTool` 不再仅因其等待预算耗尽就取消仍在运行的团队，MCP 客户端可调用 `reap_stale_runs()` 进行显式清理。今天的 DX 改进还刷新了提供商默认模型，并将 CI 语法检查与新的 `agent/cli/` 包对齐。22 个新回归测试覆盖了数据水合、终止恢复、过期清理、心跳节奏、环境解析和心跳连接；完整的 swarm/MCP 套件为 169 通过，4 跳过。
- **2026-05-21** 🧱 **CLI 包重构**：`agent/cli.py`（3216 行）拆分为 `agent/cli/` 包 —— 交互式前门、斜杠路由器、Rich 组件，以及保留每个子命令并重新导出每个公共符号的 `_legacy.py` 垫片，使 `cli.cmd_*` / `cli._INIT_ENV_PATH` / `cli.Confirm` 继续工作。新的 FastAPI 中间件在浏览器直接打开 `/runs/{id}` 或 `/correlation` 时提供 SPA 壳；相同的收窄也应用于 Vite 开发代理。版本通过 `cli/_version.py` 统一（`--version` 和横幅之间不再漂移），`python -m cli` 通过 `__main__.py` 恢复，聊天门收窄使 `chat --help` / `chat extra` 到达旧版 argparse 而非被 REPL 吞噬。
- **2026-05-20** 🔬 **Hypothesis Registry CLI**：关闭了 2026-05-16 仅后端发布的 Hypothesis Registry 的 CLI 侧。`vibe-trading hypothesis list` 打印 Rich 表格或 JSON（`--status` 筛选，`--limit`）；`show <id>` 渲染详情面板，包括关联的运行卡片；`invalidate <id> --note "..."` 将状态翻转为 `rejected`，当 `--note` 省略时保留先前的失效备注。遵循现有的 `VIBE_TRADING_HYPOTHESES_PATH` 环境覆盖，并添加了每次调用的 `--path`。22 个新测试覆盖了连接、JSON 输出、状态筛选、限制、缺失 ID 错误和备注持久化。
- **2026-05-19** ✨ **实时工具反馈 + 优雅取消**：长时间运行的工具（回测、大型 PDF、群集工作者）不再看起来冻结。每个工具调用现在发出 3 秒心跳加结构化的逐阶段进度 —— `run_backtest` 显示阶段标记（`validate` / `simulate` / `finalize`），`read_document` 在 PDF 上逐页或在 Excel 上逐表计时，`read_url` 标记 `fetch` / `parse`。CLI Rich Live 仪表板渲染 Unicode 旋转器、ASCII 进度条、ETA，并堆叠最多 3 个按名称键控的并行工具；前端聊天发送新的 `ToolProgressIndicator`，带有 rAF 合并渲染、ARIA `role="status"` + 隐藏的原生 `<progress>` 供屏幕阅读器使用，以及已知总数时的确定性 `ProgressRing` SVG。CLI 运行期间首次 `Ctrl+C` 现在调用 `agent.cancel()` 进行优雅退出（当前步骤完成，追踪干净关闭）；2 秒内第二次强制退出。沿途提取的可复用原语：`ProgressBar.tsx` 和 `lib/tools.ts`（共享工具名称 i18n）。
- **2026-05-18** 🧹 **清理改进 + 三个潜在 Bug 修复**：`CompositeEngine` 不再将裸中文期货代码如 `RB2410` 错误路由到 `GlobalFuturesEngine` —— `_is_china_futures` 移入共享的 `_market_hooks` 模块，带有大小写规范化的产品表和非中国交易所守卫，加上 9 个新回归用例。会话 FTS5 索引现在持久化时间戳，使跨会话搜索可按日期排序；同一路径还修复了每次会话 `started_at` 被重新计时的问题。Vite 开发模式代理获得了缺失的 `/alpha` 入口，使 AlphaZoo 页面在 `npm run dev` 时可解析。`tests/test_e2e_harness_v2.py`（真实 LLM e2e 套件）现在受 `VIBE_TRADING_RUN_LIVE_E2E=1` 门控，使 CI 不再因环境密钥存在而改变形状。Ruff `per-file-ignores` 为因子 Zoo 添加（3783 → 0 F401 噪音），前端 tsconfig 启用 `noUnusedLocals` / `noUnusedParameters` 作为回归防护，76 行未使用的 `vw = vwap(...)` 样板代码从 `gtja191` Alpha 中移除。净减少 **-918 行**。
- **2026-05-17** 🧬 **Alpha Zoo v1（0.1.8）**：4 个 Zoo 中的 452 个预构建量化 Alpha —— `qlib158`（Microsoft Qlib，Apache-2 署名）、`alpha101`（Kakushadze 101 Formulaic Alphas，论文重写自 arXiv:1601.00991）、`gtja191`（国泰君安 2014 短周期因子报告）和 `academic`（Fama-French 5 + Carhart 基于价格的代理）。一行 CLI 在你的宇宙上对任何 Zoo 进行基准测试：`vibe-trading alpha bench --zoo gtja191 --universe csi300 --period 2018-2025`。附带 AST 纯度门控、前瞻守卫测试、`pytest-socket` 网络终止开关、每个 Zoo 的 LICENSE.md 和开发者原创证书（DCO）工作流用于社区 PR。自动渲染的 Alpha Library 在 [vibetrading.wiki/alpha-library/](https://vibetrading.wiki/alpha-library/) + 研究实验室文章 [191 个 GTJA Alpha 中哪些在 2026 年仍然有效？](https://vibetrading.wiki/research-lab/posts/alpha-191-in-2026.html)。
- **2026-05-16** 🧪 **研究主线更新**：添加了后端 Hypothesis Registry，包含 `create_hypothesis`、`update_hypothesis`、`link_backtest` 和 `search_hypotheses`；外部内容阅读器现在附加仅警告的 `security_warnings`；Shadow Account 扫描现在使用确定性 OHLCV 特征评估，而非旧的日历阶段存根。
- **2026-05-15** 🪪 运行详情页现在在指标和构件旁边显示信任层运行卡片，完成了 2026-05-12 落地的 `run_card.json` 工作的 UI 侧。`PersistentMemory.add()` 也针对长度、空/仅空白名称和 #108/#109/#110 分诊中的 C0/C1 控制字节进行了强化（[#112](https://github.com/HKUDS/Vibe-Trading/pull/112)，感谢 @Teerapat-Vatpitak）。
- **2026-05-14** 🌐 公共 Wiki 现已在 [vibetrading.wiki](https://vibetrading.wiki/) 上线，包含文档、教程、Research Lab 和 Alpha Library 部分，通过 Cloudflare Pages 部署。持久记忆也可通过 CLI 检查，使用 `vibe-trading memory list/show/search/forget`（[#102](https://github.com/HKUDS/Vibe-Trading/pull/102)，感谢 @Teerapat-Vatpitak），记忆分词/Slug 现在支持泰语、阿拉伯语、希伯来语和西里尔文本（[#104](https://github.com/HKUDS/Vibe-Trading/pull/104)）。
- **2026-05-13** 🧭 Swarm 运行现在用获取的市场数据和更清晰的持久化报告为基础（[#93](https://github.com/HKUDS/Vibe-Trading/pull/93)，[#84](https://github.com/HKUDS/Vibe-Trading/pull/84)）。
- **2026-05-12** 🧾 回测现在在构件旁边生成 `run_card.json` 和 `run_card.md`，用于可复现的研究运行。
- **2026-05-11** 🧭 **记忆 Slug、Swarm 计费和 CLI 预检**：持久记忆在生成文件 Slug 时现在保留 CJK 字符，防止中文/日文/韩文笔记的无声文件名冲突（[#95](https://github.com/HKUDS/Vibe-Trading/pull/95)，感谢 @voidborne-d）。Swarm 运行总计现在优先使用提供商报告的令牌使用量，以现有估算为回退（[#94](https://github.com/HKUDS/Vibe-Trading/pull/94)，感谢 @Teerapat-Vatpitak），CLI 运行 UI 增加了常见环境问题的启动预检（[#96](https://github.com/HKUDS/Vibe-Trading/pull/96)，感谢 @ykykj）。
- **2026-05-10** 🧱 **回归防护 + 运行元数据**：记忆召回现在将下划线视为令牌边界，因此 snake_case 保存的记忆如 `mcp_wiring_test` 可匹配自然语言查询如 "mcp wiring"（[#87](https://github.com/HKUDS/Vibe-Trading/pull/87)，感谢 @hp083625）。MCP 服务器有一个子进程冒烟测试，覆盖 initialize → `tools/list` → `tools/call`，以防护首次调用死锁路径（[#86](https://github.com/HKUDS/Vibe-Trading/pull/86)），同时低风险强化已应用于 Windows 路径敏感测试、API 尽力异常处理、回测 `run_dir` 允许根验证和 SwarmRun 提供商/模型元数据（[#88](https://github.com/HKUDS/Vibe-Trading/pull/88)，[#90](https://github.com/HKUDS/Vibe-Trading/pull/90)，[#91](https://github.com/HKUDS/Vibe-Trading/pull/91)，[#92](https://github.com/HKUDS/Vibe-Trading/pull/92)，感谢 @Teerapat-Vatpitak）。
- **2026-05-09** 🛡️ **API 路径强化 + MCP 服务器稳定性**：API 运行/会话路由现在在查找前验证路径 ID，拒绝包含换行符的格式错误参数，并在认证/安全回归套件中固定行为（[#80](https://github.com/HKUDS/Vibe-Trading/pull/80)，感谢 @SJoon99）。MCP 服务器现在在主线程上预热线注册表，然后再提供 `tools/call`，避免了惰性工具发现中的首次调用死锁（[#85](https://github.com/HKUDS/Vibe-Trading/pull/85)，感谢 @Teerapat-Vatpitak）。Vite 开发代理也遵循 `VITE_API_URL` 用于非默认后端目标（[#82](https://github.com/HKUDS/Vibe-Trading/pull/82)，感谢 @voidborne-d）。
- **2026-05-08** 🧾 **Tushare 财务报表字段筛选**：A 股日线回测现在可通过 `fundamental_fields` 请求 PIT 安全的财务报表字段，因此信号引擎可在公告/披露日期后按 `income_total_revenue`、`income_n_income`、`balancesheet_total_hldr_eqy_exc_min_int`、`fina_indicator_roe` 和类似表前缀列进行筛选（[#76](https://github.com/HKUDS/Vibe-Trading/pull/76)，感谢 @mrbob-git）。后续强化使显式报表字段请求在 Tushare 富化无法运行时快速失败，而非静默回退到原始价格条（[#77](https://github.com/HKUDS/Vibe-Trading/pull/77)）。
- **2026-05-07** 📈 **Tushare 基本面 + 社区分诊**：添加了用于基本面研究工作流的点对时 `TushareFundamentalProvider` 契约，带有项目 `TUSHARE_TOKEN` 环境路径的回归覆盖（[#74](https://github.com/HKUDS/Vibe-Trading/pull/74)）。社区分诊还澄清了 Vibe-Trading 目前保持快速迭代聚焦于一种 UI 语言，避免在已捆绑 DuckDuckGo 支持的 `web_search` 时添加冗余搜索依赖，并将非官方托管部署视为 API 密钥或数据源令牌的不可信场所。
- **2026-05-06** 🚀 **v0.1.7 发布**（[发布说明](https://github.com/HKUDS/Vibe-Trading/releases/tag/v0.1.7)，`pip install -U vibe-trading-ai`）：安全边界强化现已发布到 PyPI 和 ClawHub，覆盖更安全的 API/读取/上传/文件/URL/生成代码/Shell 工具/Docker 默认值，同时保持本地 CLI/Web UI 工作流低摩擦。此周期还包括 Web UI 设置、相关性热力图、OpenAI Codex OAuth、A 股预 ST 筛选、交互式 CLI UX、Swarm 预设检查、股息分析、开发工作流优化和审计的前端构建依赖底线。感谢 0.1.7 的贡献者和 lemi9090（S2W）的协调安全验证。
- **2026-05-05** 🛡️ **安全边界后续**：完成了围绕显式 CORS 来源、设置凭据指示器、Web URL 读取和 Shadow Account 代码生成的剩余安全边界强化，每条路径都添加了回归测试。正常的本地 CLI/Web UI 工作流保持不变；远程部署应继续使用 `API_AUTH_KEY` 和显式受信来源。
- **2026-05-04** 🖥️ **交互式 CLI UX + CI 清理**：交互模式现在有实时底部状态栏，显示提供商/模型、会话时长、上次运行延迟和累计工具调用统计，加上通过 `prompt_toolkit` 的提示历史导航和箭头键光标编辑（[#69](https://github.com/HKUDS/Vibe-Trading/pull/69)）。CLI 在 `prompt_toolkit` 或 TTY 不可用时仍回退到 Rich 提示。CI 路径期望也与强化的文件导入沙箱和跨平台 `/tmp` 解析对齐，使主分支恢复绿色（[`bb67dc7`](https://github.com/HKUDS/Vibe-Trading/commit/bb67dc7cfcc11553c57d8962bee56381dca43758)）。
- **2026-05-03** 🛡️ **安全强化补丁**：收紧了非本地部署的默认 API 认证，保护敏感的运行/会话/Swarm 读取，限制上传和本地文件读取边界，按入口点门控 Shell 能力工具，在导入前验证生成的策略加载，并以非 root 用户运行 Docker 镜像，默认仅发布本地主机端口。本地 CLI 和本地主机 Web UI 工作流保持低摩擦；远程 API/Web 部署应设置 `API_AUTH_KEY`。
- **2026-05-02** 🧭 **股息分析 + 更清晰的路线图**：添加了 `dividend-analysis` 技能，用于收入股、派息可持续性、股息增长、股东收益率、除息机制和收益率陷阱检查，由捆绑技能回归测试固定。公共路线图现在聚焦于即将推出的工作：Research Autopilot、Data Bridge、Options Lab、Portfolio Studio、Alpha Zoo、Research Delivery、Trust Layer 和社区分享。
- **2026-05-01** 🔥 **相关性热力图 + OpenAI Codex OAuth + A 股预 ST 筛选**：新的相关性仪表板/API 计算滚动收益相关性并为投资组合和标的分析渲染 ECharts 热力图（[#64](https://github.com/HKUDS/Vibe-Trading/pull/64)）。OpenAI Codex 提供商支持现在通过 `vibe-trading provider login openai-codex` 使用 ChatGPT OAuth，带有设置元数据和适配器回归测试（[#65](https://github.com/HKUDS/Vibe-Trading/pull/65)）。添加并强化了 `ashare-pre-st-filter` 技能用于 A 股 ST/*ST 风险筛选，包括新浪处罚相关性筛选，使证券账户提及不会夸大 E2 计数（[#63](https://github.com/HKUDS/Vibe-Trading/pull/63)）。
- **2026-04-30** ⚙️ **Web UI 设置 + 验证 CLI 强化**：新的设置页面用于 LLM 提供商/模型、基础 URL、推理努力和数据源凭据，由本地/认证保护的设置 API 和数据驱动的提供商元数据支持（[#57](https://github.com/HKUDS/Vibe-Trading/pull/57)）。还强化了 `python -m backtest.validation <run_dir>`，使缺失、空白、格式错误、不存在和非目录输入在验证开始前以清晰的面向操作者的消息失败（[#60](https://github.com/HKUDS/Vibe-Trading/pull/60)）。
- **2026-04-28** 🚀 **v0.1.6 发布**（`pip install -U vibe-trading-ai`）：修复了 `vibe-trading --swarm-presets` 在 `pip install` / `uv tool install` 后返回空的问题（[#55](https://github.com/HKUDS/Vibe-Trading/issues/55)）—— 预设 YAML 现在捆绑在 `src.swarm` 包内，并由 6 测试回归套件固定。另外 AKShare 加载器正确路由 ETF（`510300.SH`）和外汇（`USDCNH`）到正确的端点，带有强化的注册表回退。汇总了 v0.1.5 以来的所有更新：基准比较面板、`/upload` 流式传输 + 大小限制、富途加载器（港股 + A 股）、vnpy 导出技能、安全强化、前端懒加载（688KB → 262KB）。
- **2026-04-27** 📊 **基准面板 + 上传安全**：回测输出现在附带基准比较面板（标的 / 基准收益 / 超额收益 / 信息比率），使用 yfinance 支持的 SPY、沪深 300 等解析（[#48](https://github.com/HKUDS/Vibe-Trading/issues/48)）。另外 `/upload` 以 1 MB 块流式传输请求体，超过 `MAX_UPLOAD_SIZE` 时中止，在超大/格式错误的客户端下限制内存（[#53](https://github.com/HKUDS/Vibe-Trading/pull/53)）—— 由 4 用例回归套件固定。
- **2026-04-22** 🛡️ **强化 + 新集成**：在 `safe_path` + 日志/影子工具沙箱中强制执行路径包含，`MANIFEST.in` 在 sdist 中发布 `.env.example` / 测试 / Docker 文件，路由级懒加载将前端初始包从 688KB 缩小到 262KB。另外添加了富途数据加载器用于港股和 A 股（[#47](https://github.com/HKUDS/Vibe-Trading/pull/47)）和 vnpy CtaTemplate 导出技能（[#46](https://github.com/HKUDS/Vibe-Trading/pull/46)）。
- **2026-04-21** 🛡️ **工作区 + 文档**：相对 `run_dir` 规范化为活动运行目录（[#43](https://github.com/HKUDS/Vibe-Trading/pull/43)）。README 使用示例（[#45](https://github.com/HKUDS/Vibe-Trading/pull/45)）。
- **2026-04-20** 🔌 **推理 + Swarm**：`reasoning_content` 在所有 `ChatOpenAI` 路径中保留 —— Kimi / DeepSeek / Qwen 思考端到端工作（[#39](https://github.com/HKUDS/Vibe-Trading/issues/39)）。Swarm 流式传输 + 干净的 Ctrl+C（[#42](https://github.com/HKUDS/Vibe-Trading/issues/42)）。
- **2026-04-19** 📦 **v0.1.5**：发布到 PyPI 和 ClawHub。`python-multipart` CVE 底线升级，5 个新 MCP 工具接入（`analyze_trade_journal` + 4 个影子账户工具），`pattern_recognition` → `pattern` 注册表修复，Docker 依赖对等，SKILL 清单同步（22 MCP 工具 / 71 技能）。
- **2026-04-18** 👥 **Shadow Account**：从券商日志提取策略规则 → 跨市场回测影子策略 → 8 节 HTML/PDF 报告，精确展示你留下了多少利润（规则违规、提前退出、错失信号、反事实交易）。4 个新工具，1 个技能，共 32 个工具。交易日志 + Shadow Account 示例现在在 Web UI 欢迎屏幕中。
- **2026-04-17** 📊 **交易日志分析器 + 通用文件阅读器**：上传券商导出（同花顺/东财/富途/通用 CSV）→ 自动交易画像（持仓天数、胜率、盈亏比、回撤）+ 4 项偏差诊断（处置效应、过度交易、追涨杀跌、锚定效应）。`read_document` 现在在一次统一调用中分发 PDF、Word、Excel、PowerPoint、图片（OCR）和 40+ 文本格式。
- **2026-04-16** 🧠 **智能体线束**：持久跨会话记忆、FTS5 会话搜索、自进化技能（完整 CRUD）、5 层上下文压缩、读/写工具批处理。27 个工具，107 个新测试。
- **2026-04-15** 🤖 **Z.ai + MiniMax**：Z.ai 提供商（[#35](https://github.com/HKUDS/Vibe-Trading/pull/35)），MiniMax 温度修复 + 模型更新（[#33](https://github.com/HKUDS/Vibe-Trading/pull/33)）。13 个提供商。
- **2026-04-14** 🔧 **MCP 稳定性**：修复了回测工具在 stdio 传输上的 `Connection closed` 错误（[#32](https://github.com/HKUDS/Vibe-Trading/pull/32)）。
- **2026-04-13** 🌐 **跨市场复合回测**：新的 `CompositeEngine` 回测混合市场投资组合（如 A 股 + 加密货币），具有共享资金池和逐市场规则。还修复了群集模板变量回退和前端超时。
- **2026-04-12** 🌍 **多平台导出**：`/pine` 一条命令将策略导出为 TradingView（Pine Script v6）、TDX（通达信/同花顺/东方财富）和 MetaTrader 5（MQL5）。
- **2026-04-11** 🛡️ **可靠性与开发体验**：`vibe-trading init` .env 引导（[#19](https://github.com/HKUDS/Vibe-Trading/pull/19)），预检检查，运行时数据源回退，强化的回测引擎。多语言 README（[#21](https://github.com/HKUDS/Vibe-Trading/pull/21)）。
- **2026-04-10** 📦 **v0.1.4**：Docker 修复（[#8](https://github.com/HKUDS/Vibe-Trading/issues/8)），`web_search` MCP 工具，12 个 LLM 提供商，`akshare`/`ccxt` 依赖。发布到 PyPI 和 ClawHub。
- **2026-04-09** 📊 **回测第二波**：ChinaFutures、GlobalFutures、Forex、Options v2 引擎。蒙特卡洛、Bootstrap CI、Walk-Forward 验证。
- **2026-04-08** 🔧 **多市场回测**，带逐市场规则，Pine Script v6 导出，5 个数据源带自动回退。

</details>

---

## ✨ 核心特性

<div align="center">
<table align="center" width="94%" style="width:94%; margin-left:auto; margin-right:auto;">
  <tr>
    <td align="center" width="50%" valign="top">
      <img src="assets/feature-self-improving-trading-agent.png" height="130" alt="Self-improving trading agent"/><br>
      <h3>🔍 自我改进的交易智能体</h3>
      <div align="left">
        • 自然语言市场研究<br>
        • 策略草稿和文件/Web 分析<br>
        • 记忆支持的工作流
      </div>
    </td>
    <td align="center" width="50%" valign="top">
      <img src="assets/feature-multi-agent-trading-teams.png" height="130" alt="Multi-agent trading teams"/><br>
      <h3>🐝 多智能体交易团队</h3>
      <div align="left">
        • 投资、量化、加密货币和风险团队<br>
        • 流式进度和持久化报告<br>
        • 用获取的市场数据为基础的工作者
      </div>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%" valign="top">
      <img src="assets/feature-cross-market-data-backtesting.png" height="130" alt="Cross-market data and backtesting"/><br>
      <h3>📊 跨市场数据与回测</h3>
      <div align="left">
        • A 股/港股/美股、加密货币、期货和外汇<br>
        • 数据回退和复合回测<br>
        • PIT 数据、验证和运行卡片
      </div>
    </td>
    <td align="center" width="50%" valign="top">
      <img src="assets/feature-shadow-account.png" height="130" alt="Shadow Account"/><br>
      <h3>👥 影子账户</h3>
      <div align="left">
        • 券商日志行为诊断<br>
        • 基于规则的影子账户对比<br>
        • 可导出的审计报告和策略代码
      </div>
    </td>
  </tr>
</table>
</div>

## 💡 什么是 Vibe-Trading？

Vibe-Trading 是一个开源研究工作区，用于将金融问题转化为可运行的分析。它将自然语言提示连接到市场数据加载器、策略生成、回测引擎、报告、导出和持久化研究记忆。

它专为研究、模拟和回测而设计 —— 当你选择时，可通过你自行授权的券商进行自主交易（例如 Robinhood Agentic Trading）。它不持有资金，从不在你设定的限制之外交易，你可以随时停止它。

---

## ✨ 你可以做什么

| 任务 | 输出 |
|------|------|
| **提出交易问题** | 带有工具、数据、文档和可复用会话上下文的市场研究。 |
| **回测策略想法** | 策略代码、指标、基准上下文、验证构件和运行卡片。 |
| **回顾自己的交易** | 券商日志解析、行为诊断、规则提取和影子账户对比。 |
| **改进重复研究** | 持久记忆和可编辑技能将有用流程转化为可复用工作流。 |
| **运行分析师团队** | 面向投资、量化、加密货币、宏观和风险工作流的多智能体研究审查。 |
| **交付可用构件** | 报告、TradingView Pine Script、TDX、MetaTrader 5、MCP 工具和后续研究会话。 |
| **对预构建 Alpha Zoo 进行基准测试** | 一行 IC + 存活/反转/死亡分类，覆盖 452 个 Alpha（Qlib 158 + Kakushadze 101 + GTJA 191 + FF5 + Carhart），在你的宇宙上运行。 |

---

## ⚡ 快速示例

```bash
pip install vibe-trading-ai

# 自然语言研究
vibe-trading run -p "Backtest a BTC-USDT 20/50 moving-average strategy for 2024, summarize return and drawdown, then export the report"

# 对预构建 Alpha Zoo 进行基准测试（一行）
vibe-trading alpha bench --zoo gtja191 --universe csi300 --period 2018-2025 --top 20
```

```bash
vibe-trading --upload trades_export.csv
vibe-trading run -p "Analyze my trading behavior, extract my shadow strategy, and compare it with my actual trades"
```

---

## 👥 影子账户

影子账户从你自己的交易记录开始，而非通用策略模板。

上传券商导出，让智能体总结你的行为，然后将实际交易路径与基于规则的影子策略进行比较。

| 步骤 | 智能体输出 |
|------|-----------|
| **1. 读取你的日志** | 解析来自同花顺、东方财富、富途和通用 CSV 格式的券商导出。 |
| **2. 分析你的行为** | 持仓天数、胜率、盈亏比、回撤、处置效应、过度交易、追涨杀跌和锚定效应检查。 |
| **3. 提取你的规则** | 将反复出现的入场/出场转化为明确的策略画像，而非模糊的总结。 |
| **4. 运行影子策略** | 回测提取的规则，并突出显示规则违规、提前退出、错失信号和替代交易路径。 |
| **5. 交付报告** | 生成可检查、归档或在后续会话中优化的 HTML/PDF 报告。 |

```bash
vibe-trading --upload trades_export.csv
vibe-trading run -p "Analyze my trading behavior, extract my shadow strategy, and compare it with my actual trades"
```

---

## 🧪 研究工作流

大多数运行遵循相同的证据路径：路由请求、加载正确的市场上下文、执行工具、验证输出，并保持构件可检查。

| 层级 | 发生什么 |
|------|---------|
| **规划** | 选择相关的金融技能、工具、数据源，以及有用的群集预设。 |
| **基础** | 通过可用的加载器拉取 A 股、港股/美股、加密货币、期货、外汇、文档或 Web 上下文。 |
| **执行** | 生成可测试的策略代码，运行工具，并使用匹配的回测引擎或分析工作流。 |
| **验证** | 添加指标、基准比较、蒙特卡洛、Bootstrap、Walk-Forward、运行卡片和适用时的警告。 |
| **交付** | 返回报告、构件、工具追踪和导出，用于 TradingView、TDX、MetaTrader 5、MCP 客户端或后续会话。 |

---

## 🔩 详细能力

详细清单折叠在下方，以保持主 README 的可扫描性。当你想检查可用的构建模块时打开它们。

<details>
<summary><b>金融技能库</b> <sub>8 个类别共 77 项技能</sub></summary>

- 📊 77 项专业金融技能，组织为 8 个类别
- 🌐 从传统市场到加密货币和 DeFi 的完整覆盖
- 🔬 从数据获取到量化研究的全面能力

| 类别 | 技能数 | 示例 |
|------|--------|------|
| 数据源 | 7 | `data-routing`、`tushare`、`yfinance`、`okx-market`、`akshare`、`mootdx`、`ccxt` |
| 策略 | 17 | `strategy-generate`、`cross-market-strategy`、`technical-basic`、`candlestick`、`ichimoku`、`elliott-wave`、`smc`、`multi-factor`、`ml-strategy` |
| 分析 | 17 | `factor-research`、`macro-analysis`、`global-macro`、`valuation-model`、`earnings-forecast`、`credit-analysis`、`dividend-analysis` |
| 资产类别 | 9 | `options-strategy`、`options-advanced`、`convertible-bond`、`etf-analysis`、`asset-allocation`、`sector-rotation` |
| 加密货币 | 7 | `perp-funding-basis`、`liquidation-heatmap`、`stablecoin-flow`、`defi-yield`、`onchain-analysis` |
| 资金流 | 7 | `hk-connect-flow`、`us-etf-flow`、`edgar-sec-filings`、`financial-statement`、`adr-hshare` |
| 工具 | 11 | `backtest-diagnose`、`report-generate`、`pine-script`、`doc-reader`、`web-reader`、`vnpy-export`、`alpha-zoo` |
| 风险分析 | 1 | `ashare-pre-st-filter` |

</details>

<details>
<summary><b>预设交易团队</b> <sub>29 个群集预设</sub></summary>

- 🏢 29 个即用型智能体团队
- ⚡ 预配置的金融工作流
- 🎯 投资、交易和风险管理预设

| 预设 | 工作流 |
|------|--------|
| `investment_committee` | 多空辩论 → 风险审查 → PM 最终决策 |
| `global_equities_desk` | A 股 + 港股/美股 + 加密研究员 → 全球策略师 |
| `crypto_trading_desk` | 资金费率/基差 + 清算 + 资金流 → 风险经理 |
| `earnings_research_desk` | 基本面 + 修正 + 期权 → 财报策略师 |
| `macro_rates_fx_desk` | 利率 + 外汇 + 大宗商品 → 宏观 PM |
| `quant_strategy_desk` | 筛选 + 因子研究 → 回测 → 风险审计 |
| `technical_analysis_panel` | 经典技术分析 + 一目均衡 + 谐波 + 艾略特 + SMC → 共识 |
| `risk_committee` | 回撤 + 尾部风险 + 体制审查 → 签署 |
| `global_allocation_committee` | A 股 + 加密货币 + 港股/美股 → 跨市场配置 |

<sub>另有 20+ 个专业预设 —— 运行 vibe-trading --swarm-presets 探索全部。

</sub>

</details>

<details>
<summary><b>Alpha Zoo</b> <sub>4 个 Zoo 共 452 个预构建量化 Alpha</sub></summary>

- 🧬 452 个截面 Alpha，在算子层禁止前瞻
- 📈 一行 CLI 命令完成 IC + IR + 存活/反转/死亡分类
- 🔬 AST 纯度门控 + 300 行前瞻哨兵测试 + `pytest-socket` 网络终止开关
- 📦 Qlib 的 Apache-2 署名；每个 Zoo 的 `LICENSE.md` 声明公式为数学内容
- 🤝 社区 PR 的开发者原创证书（DCO）签名工作流

| Zoo | 数量 | 来源 | 许可证 |
|-----|------|------|--------|
| **qlib158** | 154 | Microsoft Qlib `Alpha158`（Apache-2.0，固定提交） | Apache-2.0 |
| **alpha101** | 101 | Kakushadze（2015），"101 Formulaic Alphas"，arXiv:1601.00991 | 公式为数学内容 |
| **gtja191** | 191 | 国泰君安（2014），"191 Short-period Trading Alpha Factors" | 公式为数学内容 |
| **academic** | 6 | Fama-French 5 + Carhart 动量（基于价格的代理） | 公开学术文献 |

运行 `vibe-trading alpha list` 浏览，`vibe-trading alpha show <id>` 查看公式 + 源码，`vibe-trading alpha bench --zoo X --universe Y --period Z` 对整个 Zoo 进行评分。

</details>

## 🎬 演示

<div align="center">
<table>
<tr>
<td width="50%">

https://github.com/user-attachments/assets/4e4dcb80-7358-4b9a-92f0-1e29612e6e86

</td>
<td width="50%">

https://github.com/user-attachments/assets/3754a414-c3ee-464f-b1e8-78e1a74fbd30

</td>
</tr>
<tr>
<td colspan="2" align="center"><sub>☝️ 自然语言回测和多智能体群集辩论 —— Web UI + CLI</sub></td>
</tr>
</table>
</div>

---

## 🚀 快速开始

### 一行安装（PyPI）

```bash
pip install vibe-trading-ai
```

然后运行第一个研究任务：

```bash
vibe-trading init
vibe-trading run -p "Backtest a BTC-USDT 20/50 moving-average strategy for 2024 and summarize return and drawdown"
```

> **包名与命令：** PyPI 包名为 `vibe-trading-ai`。安装后，你获得三个命令：
>
> | 命令 | 用途 |
> |------|------|
> | `vibe-trading` | 交互式 CLI / TUI |
> | `vibe-trading serve` | 启动 FastAPI Web 服务器 |
> | `vibe-trading-mcp` | 启动 MCP 服务器（用于 Claude Desktop、OpenClaw、Cursor 等） |

```bash
vibe-trading init              # 交互式 .env 设置
vibe-trading                   # 启动 CLI
vibe-trading serve --port 8899 # 启动 Web UI
vibe-trading-mcp               # 启动 MCP 服务器（stdio）
```

### 或选择一种方式

| 方式 | 最适合 | 时间 |
|------|--------|------|
| **A. Docker** | 立即尝试，零本地设置 | 2 分钟 |
| **B. 本地安装** | 开发，完整 CLI 访问 | 5 分钟 |
| **C. MCP 插件** | 接入你现有的智能体 | 3 分钟 |
| **D. ClawHub** | 一条命令，无需克隆 | 1 分钟 |

### 前提条件

- 任何受支持提供商的 **LLM API 密钥** —— 或使用 **Ollama** 本地运行（无需密钥）
- 方式 B 需要 **Python 3.11+**
- 方式 A 需要 **Docker**
- OpenAI Codex 也可使用 ChatGPT OAuth：设置 `LANGCHAIN_PROVIDER=openai-codex`，然后运行 `vibe-trading provider login openai-codex`。这不使用 `OPENAI_API_KEY`。

> **支持的 LLM 提供商：** OpenRouter、OpenAI、DeepSeek、Gemini、Groq、DashScope/Qwen、智谱、Moonshot/Kimi、MiniMax、小米 MIMO、Z.ai、Ollama（本地）。参见 `.env.example` 了解配置。

> **提示：** 得益于自动回退，所有市场无需任何 API 密钥即可使用。yfinance（港股/美股）、OKX（加密货币）、mootdx（A 股，TCP 直连，无 IP 限制）和 AKShare（A 股、美股、港股、期货、外汇）全部免费。Tushare 令牌可选 —— mootdx 是首选的无令牌 A 股回退，AKShare 作为更广泛的备份。

### 方式 A：Docker（零设置）

```bash
git clone https://github.com/HKUDS/Vibe-Trading.git
cd Vibe-Trading
cp agent/.env.example agent/.env
# 编辑 agent/.env —— 取消注释你的 LLM 提供商并设置 API 密钥
docker compose up --build
```

打开 `http://localhost:8899`。后端 + 前端在一个容器中。

Docker 默认在 `127.0.0.1:8899` 上发布后端，并以非 root 容器用户运行应用。如果你有意将 API 暴露到本机之外，请设置强 `API_AUTH_KEY` 并从客户端发送 `Authorization: Bearer <key>`。

### 方式 B：本地安装

```bash
git clone https://github.com/HKUDS/Vibe-Trading.git
cd Vibe-Trading
python -m venv .venv

# 激活
source .venv/bin/activate          # Linux / macOS
# .venv\Scripts\Activate.ps1       # Windows PowerShell

pip install -e .
cp agent/.env.example agent/.env   # 编辑 —— 设置你的 LLM 提供商 API 密钥
vibe-trading                       # 启动交互式 TUI
```

<details>
<summary><b>启动 Web UI（可选）</b></summary>

```bash
# 终端 1：API 服务器
vibe-trading serve --port 8899

# 终端 2：前端开发服务器
cd frontend && npm install && npm run dev
```

打开 `http://localhost:5899`。前端将 API 调用代理到 `localhost:8899`。

**生产模式（单服务器）：**

```bash
cd frontend && npm run build && cd ..
vibe-trading serve --port 8899     # FastAPI 将 dist/ 作为静态文件提供
```

</details>

### 方式 C：MCP 插件

参见下方 [MCP 插件](#-mcp-plugin) 部分。

### 方式 D：ClawHub（一条命令）

```bash
npx clawhub@latest install vibe-trading --force
```

技能 + MCP 配置将下载到你智能体的技能目录。详见 [ClawHub 安装](#-mcp-plugin)。

---

## 🧠 环境变量

将 `agent/.env.example` 复制到 `agent/.env` 并取消注释你想要的提供商块。每个提供商需要 3-4 个变量：

| 变量 | 必需 | 描述 |
|------|:----:|------|
| `LANGCHAIN_PROVIDER` | 是 | 提供商名称（`openrouter`、`deepseek`、`groq`、`ollama` 等） |
| `<PROVIDER>_API_KEY` | 是* | API 密钥（`OPENROUTER_API_KEY`、`DEEPSEEK_API_KEY` 等） |
| `<PROVIDER>_BASE_URL` | 是 | API 端点 URL |
| `LANGCHAIN_MODEL_NAME` | 是 | 模型名称（如 `deepseek-v4-pro`） |
| `TUSHARE_TOKEN` | 否 | Tushare Pro 令牌用于 A 股数据（回退到 AKShare） |
| `TIMEOUT_SECONDS` | 否 | LLM 调用超时，默认 120 秒 |
| `API_AUTH_KEY` | 网络部署推荐 | 当 API 可从非本地客户端访问时所需的 Bearer 令牌 |
| `VIBE_TRADING_ENABLE_SHELL_TOOLS` | 否 | 在远程 API/MCP-SSE 风格部署中显式选择启用 Shell 能力工具 |
| `VIBE_TRADING_ALLOWED_FILE_ROOTS` | 否 | 用于文档和券商日志导入的额外逗号分隔根目录 |
| `VIBE_TRADING_ALLOWED_RUN_ROOTS` | 否 | 用于生成代码运行目录的额外逗号分隔根目录 |

<sub>* Ollama 不需要 API 密钥。OpenAI Codex 使用 ChatGPT OAuth 并通过 `oauth-cli-kit` 存储令牌，而非在 `agent/.env` 中。</sub>

**免费数据（无需密钥）：** A 股通过 AKShare，港股/美股通过 yfinance，加密货币通过 OKX，100+ 加密交易所通过 CCXT。系统自动为每个市场选择最佳可用数据源。

### 🎯 推荐模型

Vibe-Trading 是一个重度工具的智能体 —— 技能、回测、记忆和群集都通过工具调用流转。模型选择直接决定智能体是*使用*其工具还是从训练数据中编造答案。

| 级别 | 示例 | 使用场景 |
|------|------|---------|
| **最佳** | `anthropic/claude-opus-4.7`、`anthropic/claude-sonnet-4.6`、`openai/gpt-5.5-pro`、`google/gemini-3.5-flash` | 复杂群集（3+ 智能体）、长研究会话、论文级分析 |
| **甜点**（默认） | `deepseek-v4-pro`、`deepseek/deepseek-v4-pro`、`x-ai/grok-4.20`、`z-ai/glm-5.1`、`moonshotai/kimi-k2.6`、`qwen/qwen3-max-thinking` | 日常使用 —— 可靠的工具调用，约 1/10 的成本 |
| **避免用于智能体** | `*-nano`、`*-flash-lite`、`*-coder-next`、小型/蒸馏变体 | 工具调用不可靠 —— 智能体会"凭记忆回答"而非加载技能或运行回测 |

默认 `agent/.env.example` 附带 DeepSeek 官方 API + `deepseek-v4-pro`；OpenRouter 用户可使用 `deepseek/deepseek-v4-pro`。

---

## 🖥 CLI 参考

交互式 TUI（`vibe-trading`）现在使用终端原生转录：启动横幅、提示规则、前一轮回顾、实时活动轨道、Markdown/表格渲染和运行计时都保留在 CLI 中。非交互式调用如 `vibe-trading run`、管道和 `--json` 仍保持脚本友好。

```bash
vibe-trading               # 交互式 TUI
vibe-trading run -p "..."  # 单次运行
vibe-trading serve         # API 服务器
vibe-trading alpha list    # 浏览 452 个预构建 Alpha；show / bench / compare / export-manifest 子命令可用
```

<details>
<summary><b>TUI 中的斜杠命令</b></summary>

| 命令 | 描述 |
|------|------|
| `/help` | 显示所有命令 |
| `/skills` | 列出所有 77 项金融技能 |
| `/swarm` | 列出 29 个群集团队预设 |
| `/swarm run <preset> [vars_json]` | 运行群集团队并实时流式传输 |
| `/swarm list` | 群集运行历史 |
| `/swarm show <run_id>` | 群集运行详情 |
| `/swarm cancel <run_id>` | 取消正在运行的群集 |
| `/list` | 最近运行 |
| `/show <run_id>` | 运行详情 + 指标 |
| `/code <run_id>` | 生成的策略代码 |
| `/pine <run_id>` | 导出指标（TradingView + TDX + MT5） |
| `/trace <run_id>` | 完整执行回放 |
| `/continue <run_id> <prompt>` | 用新指令继续运行 |
| `/sessions` | 列出聊天会话 |
| `/settings` | 显示运行时配置 |
| `/clear` | 清屏 |
| `/quit` | 退出 |

</details>

<details>
<summary><b>单次运行与标志</b></summary>

```bash
vibe-trading run -p "Backtest BTC-USDT MACD strategy, last 30 days"
vibe-trading run -p "Analyze AAPL momentum" --json
vibe-trading run -f strategy.txt
echo "Backtest 000001.SZ RSI" | vibe-trading run
```

```bash
vibe-trading -p "your prompt"
vibe-trading --skills
vibe-trading --swarm-presets
vibe-trading --swarm-run investment_committee '{"topic":"BTC outlook"}'
vibe-trading --list
vibe-trading --show <run_id>
vibe-trading --code <run_id>
vibe-trading --pine <run_id>           # 导出指标（TradingView + TDX + MT5）
vibe-trading --trace <run_id>
vibe-trading --continue <run_id> "refine the strategy"
vibe-trading --upload report.pdf
```

```bash
vibe-trading alpha list --zoo gtja191 --limit 10
vibe-trading alpha show gtja191_171
vibe-trading alpha bench --zoo gtja191 --universe csi300 --period 2018-2025 --top 20
```

</details>

---

## 💡 示例

### 策略与回测

```bash
# 美股均线交叉
vibe-trading run -p "Backtest a 20/50-day moving average crossover on AAPL for the past year, show Sharpe ratio and max drawdown"

# 加密货币 RSI 均值回归
vibe-trading run -p "Test RSI(14) mean-reversion on BTC-USDT: buy below 30, sell above 70, last 6 months"

# A 股多因子策略
vibe-trading run -p "Backtest a momentum + value + quality multi-factor strategy on CSI 300 constituents over 2 years"

# 回测后，导出到 TradingView / TDX / MetaTrader 5
vibe-trading --pine <run_id>
```

**对预构建 Alpha Zoo 进行基准测试**（一行）：
```bash
vibe-trading alpha bench --zoo gtja191 --universe csi300 --period 2018-2025 --top 20
```

**浏览目录**并检查单个 Alpha：
```bash
vibe-trading alpha list --zoo gtja191 --theme reversal --limit 10
vibe-trading alpha show gtja191_171
```

**从 Zoo 组合多因子信号**（Python）：
```python
from src.skills.multi_factor.zoo_signal_engine import ZooSignalEngine
engine = ZooSignalEngine.from_zoo(["gtja191_171", "gtja191_111", "gtja191_163"])
panel = ...  # your wide OHLCV panel
signal = engine.compute_signal(panel)
```

### 市场研究

```bash
# 股票深度研究
vibe-trading run -p "Research NVDA: earnings trend, analyst consensus, option flow, and key risks for next quarter"

# 宏观分析
vibe-trading run -p "Analyze the current Fed rate path, USD strength, and impact on EM equities and gold"

# 加密货币链上分析
vibe-trading run -p "Deep dive BTC on-chain: whale flows, exchange balances, miner activity, and funding rates"
```

### 群集工作流

```bash
# 股票多空辩论
vibe-trading --swarm-run investment_committee '{"topic": "Is TSLA a buy at current levels?"}'

# 从筛选到回测的量化策略
vibe-trading --swarm-run quant_strategy_desk '{"universe": "S&P 500", "horizon": "3 months"}'

# 加密货币交易台：资金费率 + 清算 + 资金流 → 风险经理
vibe-trading --swarm-run crypto_trading_desk '{"asset": "ETH-USDT", "timeframe": "1w"}'

# 全球宏观投资组合配置
vibe-trading --swarm-run macro_rates_fx_desk '{"focus": "Fed pivot impact on EM bonds"}'
```

### 跨会话记忆

```bash
# 一次保存你的偏好
vibe-trading run -p "Remember: I prefer RSI-based strategies, max 10% drawdown, hold period 5–20 days"

# 智能体在未来的会话中自动回忆
vibe-trading run -p "Build a crypto strategy that fits my risk profile"
```

### 上传与分析文档

```bash
# 分析券商导出或财报
vibe-trading --upload trades_export.csv
vibe-trading run -p "Profile my trading behavior and identify any biases"

vibe-trading --upload NVDA_Q1_earnings.pdf
vibe-trading run -p "Summarize the key risks and beats/misses from this earnings report"
```

---

## 🌐 API 服务器

```bash
vibe-trading serve --port 8899
```

| 方法 | 端点 | 描述 |
|------|------|------|
| `GET` | `/runs` | 列出运行 |
| `GET` | `/runs/{run_id}` | 运行详情 |
| `GET` | `/runs/{run_id}/pine` | 多平台指标导出 |
| `POST` | `/sessions` | 创建会话 |
| `POST` | `/sessions/{id}/messages` | 发送消息 |
| `GET` | `/sessions/{id}/events` | SSE 事件流 |
| `POST` | `/upload` | 上传 PDF/文件 |
| `GET` | `/swarm/presets` | 列出群集预设 |
| `POST` | `/swarm/runs` | 启动群集运行 |
| `GET` | `/swarm/runs/{id}/events` | 群集 SSE 流 |
| `GET` | `/alpha/list` | 列出 Alpha（按 Zoo/主题/宇宙筛选） |
| `GET` | `/alpha/{alpha_id}` | Alpha 元数据 + 源代码 |
| `POST` | `/alpha/bench` | 启动基准测试作业（返回 `job_id`） |
| `GET` | `/alpha/bench/{job_id}/stream` | SSE 进度流 |
| `GET` | `/settings/llm` | 读取 Web UI LLM 设置 |
| `PUT` | `/settings/llm` | 更新本地 LLM 设置 |
| `GET` | `/settings/data-sources` | 读取本地数据源设置 |
| `PUT` | `/settings/data-sources` | 更新本地数据源设置 |

交互式文档：`http://localhost:8899/docs`

### 安全默认值

对于本地开发，`vibe-trading serve` 保持浏览器工作流简单。对于任何非本地客户端，敏感 API 端点需要 `API_AUTH_KEY`；对 JSON/上传请求使用 `Authorization: Bearer <key>`。浏览器 EventSource 流由 Web UI 在你在设置中输入相同密钥一次后处理。

Shell 能力工具对本地 CLI 和受信的本地主机工作流可用，但不会暴露给远程 API 会话，除非你显式设置 `VIBE_TRADING_ENABLE_SHELL_TOOLS=1`。文档和日志阅读器默认限制在上传/导入根目录；将文件放在 `agent/uploads`、`agent/runs`、`./uploads`、`./data`、`~/.vibe-trading/uploads` 或 `~/.vibe-trading/imports` 下，或通过 `VIBE_TRADING_ALLOWED_FILE_ROOTS` 添加专用目录。

### Web UI 设置

Web UI 设置页面允许本地用户更新 LLM 提供商/模型、基础 URL、生成参数、推理努力和可选的市场数据凭据（如 Tushare 令牌）。设置持久化到 `agent/.env`；提供商默认值从 `agent/src/providers/llm_providers.json` 加载。

设置读取无副作用：`GET /settings/llm` 和 `GET /settings/data-sources` 从不创建 `agent/.env`，且仅返回项目相对路径。设置读取和写入可能暴露凭据状态或更新凭据/运行时环境，因此在配置时需要 `API_AUTH_KEY`。如果开发模式下未设置 `API_AUTH_KEY`，设置访问仅接受来自回环客户端的请求。

---

## 🔌 MCP 插件

Vibe-Trading 为任何 MCP 兼容客户端暴露 36 个 MCP 工具。作为 stdio 子进程运行 —— 无需服务器设置。核心研究工具在港股/美股/加密货币上无需 API 密钥即可工作；交易连接器工具使用所选的连接器配置，`run_swarm` 需要 LLM 密钥。

<details>
<summary><b>Claude Desktop</b></summary>

添加到 `claude_desktop_config.json`：

```json
{
  "mcpServers": {
    "vibe-trading": {
      "command": "vibe-trading-mcp"
    }
  }
}
```

</details>

<details>
<summary><b>OpenClaw</b></summary>

添加到 `~/.openclaw/config.yaml`：

```yaml
skills:
  - name: vibe-trading
    command: vibe-trading-mcp
```

</details>

<details>
<summary><b>Cursor / Windsurf / 其他 MCP 客户端</b></summary>

```bash
vibe-trading-mcp                  # stdio（默认）
vibe-trading-mcp --transport sse  # SSE 用于 Web 客户端
```

</details>

**暴露的 MCP 工具（36 个）：** `list_skills`、`load_skill`、`start_research_goal`、`get_research_goal`、`add_goal_evidence`、`update_research_goal_status`、`backtest`、`factor_analysis`、`analyze_options`、`pattern_recognition`、`read_url`、`read_document`、`web_search`、`write_file`、`read_file`、`list_swarm_presets`、`run_swarm`、`get_market_data`、`get_swarm_status`、`get_run_result`、`list_runs`、`reap_stale_runs`、`retry_run`、`analyze_trade_journal`、`extract_shadow_strategy`、`run_shadow_backtest`、`render_shadow_report`、`scan_shadow_signals`、`trading_connections`、`trading_select_connection`、`trading_check`、`trading_account`、`trading_positions`、`trading_orders`、`trading_quote`、`trading_history`。

### SWARM 外部 MCP 工具

`run_swarm` 工作者可调用来自外部 MCP 服务器的操作员批准工具。在 `VIBE_TRADING_SWARM_AGENT_CONFIG`、`~/.vibe-trading/swarm-agent.json` 或回退的 `~/.vibe-trading/agent.json` 中配置服务器端允许列表；然后在群集预设中使用本地 MCP 包装器名称列出远程工具，如 `mcp_internal_kb_search`。调用者提供的 `variables` 仅保持模板数据，不能注入 MCP URL、命令、环境变量或允许列表覆盖。

<details>
<summary><b>从 ClawHub 安装（一条命令）</b></summary>

```bash
npx clawhub@latest install vibe-trading --force
```

> `--force` 是必需的，因为该技能引用外部 API，这会触发 VirusTotal 的自动扫描。代码完全开源，可安全检查。

这会将技能 + MCP 配置下载到你智能体的技能目录。无需克隆。

在 ClawHub 上浏览：[clawhub.ai/skills/vibe-trading](https://clawhub.ai/skills/vibe-trading)

</details>

<details>
<summary><b>OpenSpace —— 自进化技能</b></summary>

所有 77 项金融技能均发布在 [open-space.cloud](https://open-space.cloud) 上，并通过 OpenSpace 的自进化引擎自主进化。

要与 OpenSpace 一起使用，将两个 MCP 服务器添加到你的智能体配置中：

```json
{
  "mcpServers": {
    "openspace": {
      "command": "openspace-mcp",
      "toolTimeout": 600,
      "env": {
        "OPENSPACE_HOST_SKILL_DIRS": "/path/to/vibe-trading/agent/src/skills",
        "OPENSPACE_WORKSPACE": "/path/to/OpenSpace"
      }
    },
    "vibe-trading": {
      "command": "vibe-trading-mcp"
    }
  }
}
```

OpenSpace 将自动发现所有 77 项技能，启用自动修复、自动改进和社区分享。在任何连接 OpenSpace 的智能体中通过 `search_skills("finance backtest")` 搜索 Vibe-Trading 技能。

</details>

---

## 🔌 从外部 MCP 服务器加载工具（MCP 客户端模式）

> **这与上方 MCP 插件的方向相反。**
> MCP 插件让*其他*智能体调用 Vibe-Trading 工具。
> 本节让*内置* Vibe-Trading 智能体调用*你的*外部 MCP 服务器的工具。

### 快速开始

创建 `~/.vibe-trading/agent.json`：

```json
{
  "mcpServers": {
    "my-server": {
      "command": "uvx",
      "args": ["my-mcp-server"]
    }
  }
}
```

运行任何 CLI 命令 —— 来自普通外部服务器的工具在本地工具之后自动注入到智能体的注册表中：

```bash
vibe-trading run "use my-server to do X"
```

### 官方 IBKR MCP 只读探针

Vibe-Trading 可以在只读模式下直接连接到盈透证券官方的远程 MCP 端点。将此添加到 `~/.vibe-trading/agent.json`：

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

然后启动浏览器 OAuth 流程：

```bash
vibe-trading connector authorize ibkr-live-official-mcp-readonly
```

通配符仅被 IBKR 的 `mcp.read` 探针接受。授权此配置确认访问 IBKR 的官方只读范围；通用的 `trading_account` 和 `trading_positions` 调用保持禁用，直到 IBKR 发布 Vibe-Trading 可以安全映射的稳定读取工具名称。添加 `mcp.write` 的配置必须固定显式工具允许列表，并且仍需通过实盘订单守卫。

如果 IBKR 发布预注册的 OAuth 客户端，在 `auth` 中添加 `clientId` 和 `clientSecret`。

### 交易连接器：最快路径

对于无法等待 IBKR OAuth 客户端批准的用户，连接到本地 TWS 或 IB Gateway 会话。凭据保留在 IBKR 的桌面应用中；Vibe-Trading 仅连接到 `127.0.0.1` 并将其暴露为连接器配置。

安装可选 SDK：

```bash
pip install "vibe-trading-ai[ibkr]"
```

打开 TWS 模拟交易或 IB Gateway 模拟，启用 API 套接字客户端，然后运行：

```bash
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

默认本地端口：

| 应用 | 模拟 | 实盘只读 |
|------|------|---------|
| TWS | `7497` | `7496` |
| IB Gateway | `4002` | `4001` |

智能体暴露连接器范围的工具，命名为 `trading_connections`、`trading_select_connection`、`trading_check`、`trading_account`、`trading_positions`、`trading_orders`、`trading_quote` 和 `trading_history`。实盘券商原始 MCP 工具不直接注册为 `mcp_<broker>_*`。不注册 IBKR 下单工具。

### 配置参考

| 字段 | 类型 | 默认值 | 描述 |
|------|------|--------|------|
| `type` | 字符串 | stdio 自动推断；HTTP 必需 | stdio 省略，或设为 `sse` / `streamableHttp` 用于基于 URL 的服务器。 |
| `command` | 字符串 | stdio 必需 | stdio 服务器要启动的可执行文件。对 `sse` / `streamableHttp` 服务器无效。 |
| `args` | 数组 | `[]` | 仅 stdio 服务器的命令行参数。 |
| `env` | 对象 | `{}` | 仅 stdio 服务器合并到子进程环境中的额外环境变量。 |
| `url` | 字符串 | `sse` / `streamableHttp` 必需 | 远程 SSE / 流式 HTTP 端点 URL。stdio 服务器不使用。 |
| `headers` | 对象 | `{}` | 仅 `sse` / `streamableHttp` 服务器的额外 HTTP 头。 |
| `toolTimeout` | 数字 | `30` | 每次工具调用超时（秒） |
| `enabledTools` | 数组 | `["*"]` | 工具允许列表。使用 `["*"]` 暴露服务器上的所有工具 |

配置文件位置：`~/.vibe-trading/agent.json`（JSON 或 YAML）。

对于基于 URL 的传输，`type` 是必需的。智能体不再从 URL 后缀猜测 SSE 和流式 HTTP。

### 每会话覆盖（API）

通过 API 创建会话时，你可以在 `session.config` 中传递 `mcpServers` 以仅针对该会话扩展或覆盖全局配置：

```json
{
  "config": {
    "mcpServers": {
      "research-server": {
        "command": "uvx",
        "args": ["research-mcp"],
        "enabledTools": ["search", "fetch"]
      }
    }
  }
}
```

### 工具命名

普通远程工具以稳定名称暴露：`mcp_<server>_<tool>`。
实盘券商 MCP 服务器保持在 `trading_*` 连接器表面之后。

如果两个服务器名称产生相同的 ASCII 安全本地前缀（例如 `foo-bar` 和 `foo_bar` 都变成 `foo_bar`），则在服务器段级别附加确定性哈希后缀，使名称保持唯一。操作者收到警告：

```
WARNING: Configured MCP server 'foo-bar' collides with another server after local name
normalization. Using local tool prefix 'mcp_foo_bar_<hash>_<tool>' to keep generated
tool names unique. Rename the server in agent config if you want a different prefix.
```

### v1 限制

| 限制 | 详情 |
|------|------|
| 传输 | stdio、SSE 和流式 HTTP |
| 执行 | 仅串行 —— MCP 工具从不进入并行只读路径 |
| 表面 | 仅工具（v1 中排除资源和提示） |
| 热重载 | 不支持 —— 重启进程以获取配置更改 |
| Swarm 路径 | MCP 工具在 v1 中不可用于 Swarm 工作者注册表 |

---

## 📁 项目结构

<details>
<summary><b>点击展开</b></summary>

```
Vibe-Trading/
├── agent/                          # 后端（Python）
│   ├── cli/                        # CLI 包 — 交互式 TUI + 子命令
│   ├── api_server.py               # FastAPI 服务器 — 运行、会话、上传、群集、SSE
│   ├── mcp_server.py               # MCP 服务器 — 36 个工具用于 OpenClaw / Claude Desktop
│   │
│   ├── src/
│   │   ├── agent/                  # ReAct 智能体核心
│   │   │   ├── loop.py             #   5 层压缩 + 读/写工具批处理
│   │   │   ├── context.py          #   系统提示 + 从持久记忆自动召回
│   │   │   ├── skills.py           #   技能加载器（77 个捆绑 + 用户通过 CRUD 创建）
│   │   │   ├── tools.py            #   工具基类 + 注册表
│   │   │   ├── memory.py           #   每次运行的轻量工作区状态
│   │   │   ├── frontmatter.py      #   共享 YAML frontmatter 解析器
│   │   │   └── trace.py            #   执行追踪写入器
│   │   │
│   │   ├── memory/                 # 跨会话持久记忆
│   │   │   └── persistent.py       #   基于文件的记忆（~/.vibe-trading/memory/）
│   │   │
│   │   ├── tools/                  # 31 个自动发现的智能体工具
│   │   │   ├── backtest_tool.py    #   运行回测
│   │   │   ├── remember_tool.py    #   跨会话记忆（保存/召回/遗忘）
│   │   │   ├── skill_writer_tool.py #  技能 CRUD（保存/修补/删除/文件）
│   │   │   ├── session_search_tool.py # FTS5 跨会话搜索
│   │   │   ├── swarm_tool.py       #   启动群集团队
│   │   │   ├── web_search_tool.py  #   DuckDuckGo Web 搜索
│   │   │   └── ...                 #   bash、文件 I/O、因子分析、期权、Alpha 浏览 + 基准测试等
│   │   │
│   │   ├── factors/                # Alpha Zoo — 4 个 Zoo 共 452 个 Alpha
│   │   │   ├── base.py             #   19 个算子（rank/scale/ts_*/delta/decay_linear/safe_div/vwap）
│   │   │   ├── registry.py         #   仅 AST 元数据加载 + 懒计算 + 健全性门控
│   │   │   ├── bench_runner.py     #   IC + 存活/反转/死亡分类
│   │   │   └── zoo/                #   qlib158 (154) + alpha101 (101) + gtja191 (191) + academic (6)
│   │   │
│   │   ├── api/                    # FastAPI 路由模块
│   │   │   └── alpha_routes.py     #   /alpha/list、/alpha/{id}、/alpha/bench、SSE 流
│   │   │
│   │   ├── skills/                 # 8 个类别共 77 项金融技能（每个含 SKILL.md）
│   │   ├── swarm/                  # Swarm DAG 执行引擎
│   │   │   └── presets/            #   29 个群集预设 YAML 定义
│   │   ├── session/                # 多轮聊天 + FTS5 会话搜索
│   │   └── providers/              # LLM 提供商抽象
│   │
│   └── backtest/                   # 回测引擎
│       ├── engines/                #   7 个引擎 + 复合跨市场引擎 + options_portfolio
│       ├── loaders/                #   7 个数据源：tushare、okx、yfinance、akshare、mootdx、ccxt、futu
│       │   ├── base.py             #   DataLoader 协议
│       │   └── registry.py         #   注册表 + 自动回退链
│       └── optimizers/             #   MVO、等波动率、最大分散、风险平价
│
├── frontend/                       # Web UI（React 19 + Vite + TypeScript）
│   └── src/
│       ├── pages/                  #   Home、Agent、AlphaZoo、RunDetail、Compare、Correlation、Settings
│       ├── components/             #   聊天、图表、布局
│       └── stores/                 #   Zustand 状态管理
│
├── Dockerfile                      # 多阶段构建
├── docker-compose.yml              # 一键部署
├── pyproject.toml                  # 包配置 + CLI 入口点
├── tools/                          # 仓库级 CI 辅助工具
│   └── ci_grep_gates.sh            #   拒绝 yaml.load / 商标 / 逐股票数据泄露
└── LICENSE                         # MIT
```

</details>

---

## 🏛 生态系统

Vibe-Trading 是 **[HKUDS](https://github.com/HKUDS)** 智能体生态系统的一部分：

<table>
  <tr>
    <td align="center" width="20%">
      <a href="https://github.com/HKUDS/nanobot"><b>NanoBot</b></a><br>
      <sub>超轻量个人 AI 助手</sub>
    </td>
    <td align="center" width="20%">
      <a href="https://github.com/HKUDS/AI-Trader"><b>AI-Trader</b></a><br>
      <sub>智能体原生信号与跟单交易平台</sub>
    </td>
    <td align="center" width="20%">
      <a href="https://github.com/HKUDS/CLI-Anything"><b>CLI-Anything</b></a><br>
      <sub>让所有软件成为智能体原生</sub>
    </td>
    <td align="center" width="20%">
      <a href="https://github.com/HKUDS/OpenSpace"><b>OpenSpace</b></a><br>
      <sub>自进化 AI 智能体技能</sub>
    </td>
    <td align="center" width="20%">
      <a href="https://github.com/HKUDS/ClawTeam"><b>ClawTeam</b></a><br>
      <sub>智能体群集智能</sub>
    </td>
  </tr>
</table>

---

## 🗺 路线图

> 我们分阶段发布。项目在开始工作时移至 [Issues](https://github.com/HKUDS/Vibe-Trading/issues)。

| 阶段 | 特性 | 状态 |
|------|------|------|
| **Trust Layer** | 可复现的运行卡片在运行详情中生成和显示；v1 添加工具追踪和引用 | v0 已发布 |
| **Hypothesis Registry** | 具有生命周期状态、数据源、技能、运行卡片链接和失效备注的持久研究假设 | 后端 MVP 已发布 |
| **Research Autopilot** | 手动优先的研究循环：假设 → 确定性回测 → 证据报告 | 下一步 |
| **Data Bridge** | 自带数据：本地 CSV/Parquet/SQL 连接器，带模式映射 | 计划中 |
| **Options Lab** | 波动率曲面、Greeks 仪表板、收益/情景探索器 | 计划中 |
| **Portfolio Studio** | 风险 X 光、约束、换手率感知优化器、再平衡备注 | 计划中 |
| **Alpha Zoo** | 452 个预构建 Alpha（Qlib 158 + Kakushadze 101 + GTJA 191 + FF5 + Carhart），带一行基准测试、智能体集成和 Web UI | **0.1.8 已发布** |
| **Research Delivery** | 定时简报到 Slack / Telegram / 邮件式频道 | 计划中 |
| **社区** | 可分享的技能、预设和策略卡片 | 探索中 |

---

## 贡献

我们欢迎贡献！参见 [CONTRIBUTING.md](CONTRIBUTING.md) 了解指南。

**适合新手的 Issue** 标有 [`good first issue`](https://github.com/HKUDS/Vibe-Trading/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) —— 选一个开始吧。

想贡献更大的内容？查看上方 [路线图](#-roadmap) 并在开始前开一个 Issue 讨论。

---

## 贡献者

感谢所有为 Vibe-Trading 做出贡献的人！

最近的 v0.1.9 周期贡献者和致谢：

- @toanalien — 会话 JSONL 崩溃强化（#147）、智能体循环迭代预算处优雅退出（#148）、LLM 生成信号引擎预飞验证（#149）和跨浏览器 Full Report 链接（#150）
- @ai7team-dev — 跨市场相关性时间戳对齐（#158）和会话运行状态指示器 + Swarm 重试（#159 → #160）
- @shadowinlife — 通过 SSE/HTTP 的远程 MCP 服务器（#125）和群集工作者中操作员配置的外部 MCP 工具（#142）
- @DoubleSky123 — 可配置的 SSE 空闲超时（#157）
- @ArthurXi — Web 编辑器中的 IME Enter 提交处理（#146）
- @omcdecor-cyber — 上游任务失败时的 Swarm DAG 门控（#145）
- @Soli22de — 带强制性随机对照的严格 alpha 基准测试模式（#143）
- @ruok808 — CCXT 加载器中的代理环境变量支持（#126）
- @faizack — 远程 Ollama 基础 URL 规范化（#129）
- @fightZy — 智能体会话历史加载修复（#136）
- @lcwSeven — Alpha 列表端点中的短宇宙名称（#137）
- @Teerapat-Vatpitak — 解决 .env 源日志记录（#124）
- @warren618 / Haozhe Wu — 连接器优先的券商配置、Robinhood Agentic Trading 通道、Research Goal 运行时、Swarm 协调 + retry_run、agent/cli 重构、mootdx 加载器和发布集成

<a href="https://github.com/HKUDS/Vibe-Trading/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=HKUDS/Vibe-Trading" />
</a>

---

## 免责声明

Vibe-Trading 是研究和交易软件。它不是投资建议，不持有资金，也不运营执行场所。通过你明确授权的券商通道进行交易（例如 Robinhood Agentic Trading）仅在你设定的限制内进行，你可以随时停止。此券商交易功能为实验性，我们未针对真实券商账户进行验证 —— 使用风险自负。过往表现不保证未来结果。

## 许可证

MIT 许可证 —— 参见 [LICENSE](LICENSE)

---

## Star 历史

[![Star History Chart](https://api.star-history.com/svg?repos=HKUDS/Vibe-Trading&type=Date)](https://star-history.com/#HKUDS/Vibe-Trading&Date)

<p align="center">
  ⭐ 如果 <b>Vibe-Trading</b> 对你的研究有帮助，一个 Star 可以帮助更多人发现它。
</p>

---

<p align="center">
  感谢访问 <b>Vibe-Trading</b> ✨
</p>
<p align="center">
  <img src="https://visitor-badge.laobi.icu/badge?page_id=HKUDS.Vibe-Trading&style=flat" alt="visitors"/>
</p>
