---
name: strategy-generate
description: 创建、修改和优化量化交易策略，然后进行回测和评估。
category: strategy
---

## 工作流

1. **需求解析**：解析用户意图，提取标的代码、时间范围和策略逻辑，然后写入 `config.json`
2. **策略设计**：思考数据/信号/仓位管理/回测/验证这5个问题
3. **策略编码**：编写 `code/signal_engine.py`（遵循 `SignalEngine` 契约）
4. **语法检查**：`bash("python -c \"import ast; ast.parse(open('code/signal_engine.py').read()); print('OK')\"")`
5. **运行回测**：调用 `backtest` 工具（引擎内置；无需编写 `run_backtest.py`）
6. **评估结果**：读取 `artifacts/metrics.csv` 并按评审标准判断
7. **迭代修复**：如果结果不佳，用 `edit_file` 修改 → 运行 `backtest` → 重新评估

**你只需编写 `signal_engine.py` 和 `config.json`。`backtest` 工具会自动处理数据加载和回测执行。**

## 需求解析

从用户描述中提取以下内容：
- **标的代码**：按照下面的规范化规则处理
- **时间范围**：如果用户未指定日期，默认为**从今天往前10年**（例如今天是 `2026-03-18`，则 `start_date=2016-03-18`，`end_date=2026-03-18`）
- **策略逻辑**：入场/出场条件和指标参数

**如果缺少关键信息，必须询问用户而非猜测：**
- 未指定标的 → 询问想回测哪个标的（提供几个热门建议）
- 策略描述模糊（例如"帮我建一个策略"）→ 提供2-3个策略方向供用户选择
- 混合市场但未明确指定 → 确认数据源

**先写 `config.json`，再写代码。** `config.json` 必须放在 `run_dir` 的根目录下。

## 策略设计

在编写代码之前，思考以下5个问题：

1. **数据需求**：需要哪些字段（仅基本 OHLCV，还是日估值字段如 `pe/pb/roe`，或财报字段如 `income_total_revenue` / `fina_indicator_roe`？），数据频率（日线），市场（决定数据源）
2. **信号逻辑**：入场条件是什么？出场条件是什么？方向（做多/做空/多空）？是否有过滤器（成交量、趋势确认等）？
3. **仓位管理**：等权分配还是分批建仓/减仓？风控（止损、最大仓位）？组合策略中，选出前N只后每只权重 = 1/N
4. **回测参数**：时间范围、初始资金（默认1,000,000）、手续费（默认0.1%）
5. **验证清单**：信号一致性（无NaN信号）、仓位检查（归一化防止杠杆）、生成产物的完整性

无需输出 JSON 设计文档。直接在代码中表达这些设计决策。

## `SignalEngine` 契约

```python
class SignalEngine:
    def generate(self, data_map: Dict[str, pd.DataFrame]) -> Dict[str, pd.Series]:
        """
        Args:
            data_map: code -> DataFrame (columns: open, high, low, close, volume, DatetimeIndex)
                     如果指定了 config.extra_fields，则还会包含 pe、pb、roe 等日估值列。
                     如果指定了 config.fundamental_fields，则还会包含 PIT 安全的财报列，如
                     income_total_revenue、income_n_income 和 fina_indicator_roe。
        Returns:
            code -> signal Series，值范围 [-1.0, 1.0]
            1.0 = 满仓做多，0.5 = 半仓，0.0 = 空仓，-1.0 = 满仓做空
            组合策略：选中的股票等分权重（例如前10只 -> 每只0.1）
            旧版整数信号 {-1, 0, 1} 保持兼容（视为 -100% / 0% / 100%）
        """
```

**硬性约束：**
- 信号 `Series` 的索引必须与输入 `DataFrame` 的索引完全对齐
- 包含所有必需的导入（`numpy`、`pandas` 等）
- 不要硬编码日期或股票代码（从 `config.json` 中读取）
- 不要包含 `if __name__ == "__main__"` 块
- 纯 pandas / numpy 实现，不使用外部信号库
- 输出纯 Python 代码，不要 Markdown 代码围栏

## 质量清单

编写 `signal_engine.py` 后自检：
- [ ] 所有导入已包含（`numpy`、`pandas`、`typing` 等）
- [ ] 无未定义变量
- [ ] 信号逻辑与策略描述一致
- [ ] 边界处理：对于空数据或回看窗口前历史不足的情况，使用 `fillna(0)` 或跳过
- [ ] 组合策略：选出N只股票后每只权重 = 1/N（例如前10只 → 每只0.1），未选中的 = 0
- [ ] 信号值保持在 `[-1.0, 1.0]` 范围内

## 标的代码规范化

- 6位中国A股代码 → 自动添加后缀：以 `600/601/603` 开头的代码 → `.SH`，其余 → `.SZ`
- 美股：大写字母 + `.US`，如 `AAPL.US`（`yfinance` 自动转换）
- 港股：数字 + `.HK`，如 `700.HK`（`yfinance` 自动转换）
- 加密货币：`BTC-USDT` 格式（OKX 现货交易对，**必须使用连字符 `-`，而非斜杠 `/`**）
  - 用户可能写成 `BTC/USDT`，但 `config.json` 中必须使用 `"BTC-USDT"`

## 加密货币注意事项

- **代码格式**：必须为 `XXX-USDT`（大写 + 连字符），如 `BTC-USDT` 和 `ETH-USDT`
- **source**：必须设置为 `"okx"`
- **extra_fields**：必须为 `null`（OKX 不支持基本面数据）
- **数据格式**：`DataLoader` 已将输出标准化为与中国A股完全一致：`open, high, low, close, volume` + `DatetimeIndex`
- **策略代码无需特殊处理**：`signal_engine.py` 的编写方式应与中国A股相同；不要为 OKX 添加额外的数据转换

## 市场检测与数据源

| 模式 | 市场 | source | 额外字段 |
|------|------|--------|----------|
| `^\d{6}\.(SZ\|SH\|BJ)$` | 中国A股 | tushare | `extra_fields`: pe, pb, pe_ttm, ps_ttm, dv_ttm, total_mv, circ_mv, roe; `fundamental_fields`: income/balancesheet/cashflow/fina_indicator |
| `^[A-Z]+\.US$` | 美股 | yfinance | - |
| `^\d{3,5}\.HK$` | 港股 | yfinance | - |
| `^[A-Z]+-USDT$` | 加密货币 | okx | - |

**`extra_fields` 选择逻辑**：仅中国A股（`tushare`）支持日估值字段。如果策略需要 `PE/PB/ROE` 等日估值字段，在 `config.json.extra_fields` 中指定，`DataLoader` 会自动获取。港股、美股和加密货币不支持 `extra_fields`。

**`fundamental_fields` 选择逻辑**：用于中国A股财报预筛选。运行器通过 Tushare 基本面数据提供者查询 `income`、`balancesheet`、`cashflow` 和/或 `fina_indicator`，然后仅在公告/披露日之后将行合并到日线行情中。输出列以表名作为前缀，例如 `income_total_revenue`、`income_n_income`、`balancesheet_total_hldr_eqy_exc_min_int` 和 `fina_indicator_roe`。

## `config.json` 格式

```json
{
  "source": "auto",
  "codes": ["000001.SZ"],
  "start_date": "2016-03-18",
  "end_date": "2026-03-18",
  "interval": "1D",
  "initial_cash": 1000000,
  "commission": 0.001,
  "extra_fields": null,
  "fundamental_fields": null,
  "optimizer": null,
  "optimizer_params": {},
  "engine": "daily",
  "validation": null
}
```

- `source`：`"auto"`（推荐，按代码格式自动选择）/ `"tushare"` / `"yfinance"` / `"okx"` / `"akshare"` / `"ccxt"`
  - `"auto"` 支持混合标的。例如 `["000001.SZ", "BTC-USDT"]` 会自动路由到 `tushare` 和 `okx`
  - 期货代码（如 `"IF2406.CFFEX"`、`"ESZ4"`）和外汇对（如 `"EUR/USD"`）也会自动路由
- `interval`：K线周期，默认 `"1D"`。支持值：`"1m"` / `"5m"` / `"15m"` / `"30m"` / `"1H"` / `"4H"` / `"1D"`
  - 分钟回测的年化因子根据 `source` 自动推断（中国A股252个交易日，加密货币365个自然日）
  - 分钟回测数据量可能很大。建议限制：`1m` 不超过30天，`1H` 不超过1年
- `extra_fields`：中国A股可使用 `["pe", "pb", "roe"]` 等值；其他市场使用 `null`
- `fundamental_fields`：可选的中国A股财报字段，如 `{"income": ["total_revenue", "n_income"], "fina_indicator": ["roe"]}`；除非策略需要财报预筛选，否则使用 `null`
- `optimizer`：可选，取值为 `"equal_volatility"` / `"risk_parity"` / `"mean_variance"` / `"max_diversification"` / `null`（默认等权）
- `optimizer_params`：优化器参数，如 `{"lookback": 60}`。`mean_variance` 额外支持 `{"risk_free": 0.0}`
- `engine`：回测引擎，默认 `"daily"`。期权策略设置为 `"options"`（需要 `OptionsSignalEngine`）
- `initial_cash`：默认1,000,000
- `commission`：默认0.1%
- `validation`：回测完成后的可选统计验证。省略则跳过。示例：
  ```json
  "validation": {
    "monte_carlo": {"n_simulations": 1000},
    "bootstrap": {"n_bootstrap": 1000, "confidence": 0.95},
    "walk_forward": {"n_windows": 5}
  }
  ```
  - `monte_carlo`：排列检验——打乱交易顺序计算p值（Sharpe是否显著优于随机？）
  - `bootstrap`：重采样日收益率计算Sharpe 95%置信区间
  - `walk_forward`：将权益曲线分成N个窗口，检查表现一致性
  - 每个key都是可选的——仅包含你需要的验证
  - 也可以对历史结果独立运行：`python -m backtest.validation <run_dir>`

## 评审标准

### 硬性门槛（任一失败 → `passed=false`）

1. `artifacts/metrics.csv` 存在且非空
2. `artifacts/equity.csv` 存在且非空
3. `exit_code == 0`（回测正常退出）
4. `equity.csv` 中的 `equity` 列不含 `NaN` 值
5. `trade_count > 0`（零交易 = 信号bug）

### 评分规则

- 成功回测 + 完整产物 + 至少1笔交易 → `score ≥ 60` → **通过**
- 仅收益差/Sharpe低不应将分数压到60以下；它们只是优化建议
- `score ≥ 60` = `passed=true`

### Bug分类（降低分数）

1. **零交易**（`trade_count=0`）：信号逻辑bug，条件可能过于严格
2. **首笔交易过晚**（首笔交易在回测开始2年之后）：数据过滤bug或回看窗口过长
3. **资金利用率 < 50%**：仓位管理bug，组合大部分时间空仓
4. **末尾持仓**（回测结束时仍有持仓）：出场信号时机bug

### `action_items` 格式

如果评估后需要改进，编写 `action_items`：
- 格式：`"将X从A改为B"` 或 `"在signal_engine.py中添加X逻辑"`
- 必须具体到参数值、文件名和函数名
- 至少2项
- 示例：
  - `"将短期MA从5天改为10天以减少震荡信号"`
  - `"添加止损：亏损超过5%时强制平仓"`
  - `"在signal_engine.py中添加成交量过滤器：仅在高量时触发买入"`

## 跨市场策略

当用户请求使用**不同市场**的代码进行回测时（如 `["000001.SZ", "BTC-USDT"]`）：
- 在 `config.json` 中设置 `source: "auto"`
- `CompositeEngine` 自动处理日历对齐、共享资金和各市场规则
- 使用波动率调整权重，防止高波动资产（加密货币）主导风险预算
- 各市场参数、波动率调整和示例代码参见 [cross-market-strategy](../cross-market-strategy/SKILL.md) skill

## 辅助文件

- [examples.md](examples.md) — 示例调用序列
