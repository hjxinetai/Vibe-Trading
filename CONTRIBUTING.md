# 为 Vibe-Trading 贡献

Vibe-Trading 是一个自然语言金融研究 AI 智能体（FastAPI + ReAct 智能体后端，Vite+React 前端，向量化日线和期权回测）。
本指南涵盖贡献治理：开发者原创证书（DCO）签名要求、Alpha Zoo 因子贡献的审核清单，以及添加新 Alpha 的快速入门。

关于通用项目设置（`pip install -e ".[dev]"`、开发服务器、`pytest --ignore=agent/tests/e2e_backtest`），请参阅 README。关于 Bug 报告和功能请求，请使用 GitHub Issue 模板。

## 开发者原创证书（DCO）

社区 Pull Request 中的每个提交必须包含 `Signed-off-by:` 尾部声明。我们不要求 CLA —— DCO 是一种轻量级的逐提交认证，表明您编写了该代码或有权在项目的 MIT 许可证下提交它。维护者直接提交到 `main` 分支不受尾部声明要求约束（维护者的作者身份已由提交的作者字段证明），但社区 PR 必须遵守。

使用 `-s` 签名您的提交：

```bash
git commit -s -m "feat(factors): add gtja191 alpha 042"
```

这将附加如下尾部声明：

```
Signed-off-by: Your Name <you@example.com>
```

没有在每个提交上包含 `Signed-off-by:` 的 PR 将被要求变基并重新签名。要修复未签名的提交系列，请运行 `git rebase --signoff <base-branch>` 并强制推送分支。

### DCO 1.1（全文）

```
Developer Certificate of Origin
Version 1.1

Copyright (C) 2004, 2006 The Linux Foundation and its contributors.
1 Letterman Drive
Suite D4700
San Francisco, CA, 94129

Everyone is permitted to copy and distribute verbatim copies of this
license document, but changing it is not allowed.


Developer's Certificate of Origin 1.1

By making a contribution to this project, I certify that:

(a) The contribution was created in whole or in part by me and I
    have the right to submit it under the open source license
    indicated in the file; or

(b) The contribution is based upon previous work that, to the best
    of my knowledge, is covered under an appropriate open source
    license and I have the right under that license to submit that
    work with modifications, whether created in whole or in part
    by me, under the same open source license (unless I am
    permitted to submit under a different license), as indicated
    in the file; or

(c) The contribution was provided directly to me by some other
    person who certified (a), (b) or (c) and I have not modified
    it.

(d) I understand and agree that this project and the contribution
    are public and that a record of the contribution (including all
    personal information I submit with it, including my sign-off) is
    maintained indefinitely and may be redistributed consistent with
    this project or the open source license(s) involved.
```

## Alpha PR 审核清单

本清单适用于任何添加或修改 `agent/src/factors/zoo/**/*.py` 下文件的 PR。审核者必须在合并前验证每一项。强烈建议作者先自行检查。

- [ ] **纯度门控**：文件通过 `pytest agent/tests/factors/test_alpha_purity.py`。AST 扫描拒绝任何白名单之外的导入（`pandas`、`numpy`、`scipy.*`、`src.factors.base`、`__future__`、`typing`、`math`、`dataclasses`）以及对禁止名称的任何引用：`os`、`subprocess`、`socket`、`urllib`、`requests`、`httpx`、`pathlib`、`Path`、`eval`、`exec`、`compile`、`__import__`、裸 `open` 或第二个参数以 `"__"` 开头的 `getattr`。
- [ ] **前瞻门控**：文件通过 `pytest agent/tests/factors/test_lookahead.py`。无负向偏移，无未来数据泄露。`delta(df, d)` 必须满足 `d >= 1`。
- [ ] **`__alpha_meta__` 存在**且包含所有必需的 pydantic 验证字段：`id`、`theme`、`formula_latex`、`columns_required`、`universe`、`frequency`、`decay_horizon`、`min_warmup_bars`。可选：`nickname`、`extras_required`、`requires_sector`、`notes`。
- [ ] **`compute(panel)` 契约**：返回与 `panel["close"]` 形状相同的 DataFrame，在预热/缺失数据位置保留 NaN，不含 `+/-inf` 值。
- [ ] **LaTeX 与代码一致**：`__alpha_meta__` 中的 `formula_latex` 和模块文档字符串中的公式描述了 `compute()` 的实际行为。
- [ ] **每个 Zoo 的 `LICENSE.md` 已更新**，引用源论文/报告，并声明公式为数学事实，不受版权保护，且论文和报告中的散文、表格和图片未在本仓库中复制。不要使用美国积极抗辩术语来表述捆绑公式 —— 那是诉讼立场，而非许可证授权。请改用数学事实的理由说明。
- [ ] **Apache-2 署名**：如果 Alpha 改编自 Apache-2.0 上游（例如 Microsoft Qlib），文件必须包含如下格式的头部：`# Adapted from <repo>@<commit-sha>:<path> (Apache-2.0). Copyright (c) <holder>.`
- [ ] **DCO**：PR 中的每个提交都包含 `Signed-off-by:`。

## 添加新 Alpha（快速入门）

1. 在 `agent/src/factors/zoo/` 下选择目标 Zoo 目录（例如 `gtja191/`、`alpha101/`、`qlib158/`、`academic/`）。
2. 在该目录中创建 `<alpha_id_short>.py`。定义 `__alpha_meta__`（必须满足 `agent/src/factors/registry.py` 中的 pydantic `AlphaMeta` 模式）和一个纯 `compute(panel)` 函数，仅从 `src.factors.base` 及白名单中的标准库/numpy/pandas/scipy 导入。
3. 在本地运行纯度和前瞻门控：
   ```bash
   pytest agent/tests/factors/test_alpha_purity.py agent/tests/factors/test_lookahead.py -q
   ```
4. （可选但推荐）运行快速基准测试：
   ```bash
   vibe-trading alpha bench --zoo <zoo_id> --universe csi300 --period 2020-2025
   ```
5. 提交 PR。每个提交必须包含 `Signed-off-by:`（使用 `git commit -s`）。审核者将按照上述清单进行审核。

## 代码风格

- 使用 `black` 格式化；使用 `ruff` 检查（配置在 `pyproject.toml` 中）。
- 为所有公共函数和方法签名添加类型注解。
- Google 风格文档字符串（`Args:` / `Returns:` / `Raises:`）。
- 文件尽量保持在 400 行以下，硬性上限 800 行。
- 不使用硬编码路径、密钥或 URL —— 通过 `.env`、YAML 或模块级常量进行配置。
- 删除未使用的代码，而不是将其注释掉。

## 署名

不要在提交消息或 PR 描述中添加 `Co-Authored-By:` 尾部声明或 AI 助手署名行。DCO 签名是唯一要求的尾部声明；保持提交元数据简洁。

通过贡献，您同意您的贡献在项目的 MIT 许可证下授权（参见 `LICENSE`）。
