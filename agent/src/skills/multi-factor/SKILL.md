---
name: multi-factor
description: 多因子截面选股排名。结合因子标准化、等权或IC加权评分及TopN组合构建。适用于多品种组合策略。
category: strategy
---
# 多因子截面选股排名

## 目的

在同一时间截面上，计算多只股票的多个因子值，进行标准化，合成综合评分，选择排名靠前的股票构建组合。

## 信号逻辑

1. **因子计算**：为每只股票计算N个因子（如动量、价值、质量）
2. **截面标准化**：在截面上对每个因子进行Z-score标准化（减均值、除标准差）
3. **综合评分**：将因子等权（或自定义权重）求和，得到综合评分
4. **排名选股**：做多TopN只股票，每只权重 = 1/N

## 内置因子

| 因子名称 | 计算方法 | 方向 |
|--------|---------|------|
| momentum | 过去N天的收益率 | 正向（越大越好） |
| reversal | 过去5天的收益率 | 反向（越小越好） |
| volatility | 过去N天收益率的标准差 | 反向（越小越好） |
| volume_ratio | 今日成交量 / N日平均成交量 | 正向 |

如有 `extra_fields`（A股），还可添加：
- `pe_factor`：1/PE（越大越便宜）
- `pb_factor`：1/PB
- `roe_factor`：ROE（越大越好）

## 参数

| 参数 | 默认值 | 说明 |
|------|--------|------|
| momentum_window | 20 | 动量回溯窗口 |
| vol_window | 20 | 波动率回溯窗口 |
| top_n | 3 | 选股数量 |
| rebalance_freq | 20 | 调仓频率（交易日） |

## 常见陷阱

- 截面标准化至少需要3只股票，否则Z-score无意义
- 调仓日之间保持前一信号不变（不要每天重新排名）
- 因子方向不同：动量正向排序，波动率反向排序，标准化前必须对齐方向
- 组合权重必须归一化：每只TopN股票获得1/N，其余为0

## 依赖

```bash
pip install pandas numpy
```

## 信号约定

- `1/N` = 选入TopN（等权做多），`0` = 未选入

## Zoo信号引擎（0.1.8新增）

当用户希望将Alpha动物园（450+预构建因子）中的1-N个Alpha组合为多因子策略时，请使用 `zoo_signal_engine.py` 中的 `ZooSignalEngine.from_zoo(...)` 替代旧的按品种的 `example_signal_engine.py`。新引擎操作宽面板 `dict[str, pd.DataFrame]` 输入（与注册表的 `Alpha.compute(panel)` 契约相同的数据格式），当任何Alpha失败或被跳过时重新分配权重，支持纯多头（`top_n`）、纯空头（`bottom_n`）和多空（`top_n` + `bottom_n`）信号模式。它还暴露了 `generate(data_map)` 适配器，可直接嵌入现有的 `run_backtest` 流水线。

```python
from src.factors.registry import Registry
from zoo_signal_engine import ZooSignalEngine

registry = Registry()
# Browse candidates with registry.list(theme="momentum") -- see the alpha-zoo skill.
alpha_ids = ["alpha101_001", "alpha101_012", "guotai_191_003"]
engine = ZooSignalEngine.from_zoo(alpha_ids, top_n=10, bottom_n=10, standardize=True)
# Feed into a panel-aware backtest, or via .generate(data_map) into the bundled engines.
signal_panel = engine.compute_signal(panel)  # DataFrame, same shape as panel["close"]
```

交叉引用：
- 参见 `alpha-zoo` 技能，浏览Alpha目录、按 `theme`/`universe` 筛选以及查看 `__alpha_meta__` 记录。
- `example_signal_engine.py` 保留用于从原始OHLCV直接计算因子的旧版按品种工作流；**新代码应优先使用 `zoo_signal_engine.py`**，以享受450+动物园Alpha、注册表级NaN/inf防护和逐Alpha跳过隔离的好处。
