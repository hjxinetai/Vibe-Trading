---
name: alpha-zoo
description: 浏览和基准测试内置Alpha因子库 — 预构建的截面因子库（Kakushadze 101、GTJA 191、Qlib 158、Fama-French / Carhart）。当用户询问"有哪些alpha"、想查看某个命名alpha的元数据、或想对整个因子库在某个股票池上运行IC/IR时使用。
category: research
---
# Alpha因子库

## 用途

当用户询问预构建的截面Alpha因子 — Kakushadze 101、GTJA 191、Qlib 158、Fama-French / Carhart — 或想对某个可投资股票池（沪深300、S&P 500、BTC-USDT等）基准测试整个因子库时，本skill为你导航。因子库是精选的因子库；基准测试是评估器。

## 可用工具

| 工具 | 使用场景 |
|------|---------|
| `alpha_zoo` | 浏览因子库。`action=list_alphas`枚举（可按因子库/主题/股票池过滤），`action=get_alpha`获取单个alpha的元数据，`action=health`查看注册表加载状态。 |
| `alpha_bench` | 对某个股票池+时间段上的单个alpha或整个因子库运行IC/IR。生成HTML报告。 |
| `factor_analysis` | 从用户提供的因子CSV+收益CSV进行临时因子评估。当用户有自己的因子（不在因子库中）时使用。 |

## 决策树

- "列出所有动量alpha" → `alpha_zoo`，`action=list_alphas, theme=momentum`
- "展示gtja191_alpha_001" → `alpha_zoo`，`action=get_alpha, alpha_id=gtja191_alpha_001`
- "在沪深300上基准测试整个GTJA 191，2020到2024年" → `alpha_bench`，`zoo=gtja191, universe=csi300, period=2020-2024`
- "注册表是否健康" → `alpha_zoo`，`action=health` — 显示`loaded`、`failed`及各错误原因
- 用户上传`my_factor.csv` → `factor_analysis`（因子库工具仅用于预构建alpha）

## 因子库清单

| 因子库 | 描述 | 约计数量 |
|------|------|---------|
| `kakushadze101` | Kakushadze 2015年论文中的公式化Alpha。混合动量、反转、成交量和微观结构。 | ~101 |
| `gtja191` | 国泰君安191个Alpha — A股截面因子。 | ~191 |
| `qlib158` | 微软Qlib的158个Alpha因子 — 为ML管线调优的特征。 | ~158 |
| `classical` | Fama-French 3/5因子 + Carhart动量。 | <10 |

数量为标称值；通过`alpha_zoo action=health`查看当前实际加载数量。

## 约束

- **不会向agent暴露每只股票每个日期的因子值。** IC结果是汇总统计（均值/标准差/IR/正值比率）；HTML报告展示按IR排名的Top-N及公式，不会暴露底层面板数据。
- **算子集中禁止前瞻偏差。** `delta(df, d)`要求`d >= 1`；负向移位`Ref(df, -n)`形式不存在。完整算子目录见`docs/alpha-zoo/spec.md`。
- **并非所有市场的股票池加载器都已接入。** 当`alpha_bench`返回`universe loader for X not yet implemented`时，那是W2阶段的脚手架 — 股票池已被识别但数据拉取落在W4阶段。
- **不要在agent输出中暴露绝对文件系统路径。** 基准测试工具默认写入`~/.vibe-trading/reports/`；用该简写引用，而非解析后的绝对路径。
- **`alpha_zoo`是只读的。** `alpha_bench`每次运行写入一个HTML文件 — 其他地方无临时状态。

## 常见陷阱

- `list_alphas`过滤不匹配：theme/universe必须与alpha声明的元数据完全匹配（如`equity_cn`，而非`cn`或`china`）。
- 同时设置`alpha_id`和`zoo`调用`alpha_bench` — 两者互斥；选其一。
- 空注册表（`loaded=0`）表示尚无因子库模块填充；视为"因子库待W3移植"而非Bug。

## 参考

- 算子目录：`docs/alpha-zoo/spec.md`
- 注册表契约：`src/factors/registry.py`（已冻结；请勿修改）
- IC/分层净值数学：`src/factors/factor_analysis_core.py`
