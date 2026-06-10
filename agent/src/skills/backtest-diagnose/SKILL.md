---
name: backtest-diagnose
description: 诊断失败或表现不佳的回测，定位根因并修复问题
category: tool
---

# 回测诊断

## 概述

当用户报告回测失败、报错或结果不佳时使用本skill。

## 诊断工作流

1. **读取已有产物**：使用`read_file`检查`artifacts/metrics.csv`、`equity.csv`和`trades.csv`
2. **读取代码**：使用`read_file`检查`code/signal_engine.py`和`config.json`
3. **分类问题**：使用下方错误分类体系确定根因
4. **应用修复**：使用`edit_file`修改代码，然后重新运行回测
5. **验证修复**：使用`read_file`检查新的`metrics.csv`

## 错误分类体系

### 运行时错误（`exit_code != 0`）

| 错误类型 | 常见原因 | 修复方式 |
|---------|---------|---------|
| ImportError | 缺少依赖 | `bash("pip install xxx")` |
| KeyError | DataFrame列名不匹配 | 检查`data_map`中的实际列名 |
| IndexError | 空数据或长度不足 | 添加长度检查 |
| TypeError | 信号类型不正确 | 确保返回值为`pd.Series` |

### 逻辑Bug（回测成功但结果异常）

1. **零交易**（`trade_count=0`）：信号逻辑Bug。条件过于严格导致信号始终为0。检查进出场逻辑是否合理，并检查信号序列确认非全零。
2. **延迟交易**（首笔交易在回测开始2年后才出现）：数据过滤Bug。回看窗口可能过长，或初始数据段被丢弃。缩短窗口或检查`dropna`是否过于激进。
3. **资金利用率<50%**（大部分为现金）：仓位管理Bug。信号触发可能过于稀疏，或仓位管理逻辑有误。
4. **期末持仓未平**（回测结束时仍有持仓）：出场时机Bug。可能缺少强制平仓，或出场逻辑未覆盖最后一段。

### 数据错误

| 症状 | 根因 | 修复方式 |
|------|------|---------|
| 未获取到数据 | API token无效或代码问题 | 检查`config.json` |
| 数据量过少 | 日期范围过窄 | 扩大日期范围 |

### 数据源错误忽略清单

如果遇到以下关键词，**不要修改代码**，问题出在数据提供方：
- 数据提供方"无可用数据"响应
- `rate limit`
- `API limit`
- `daily limit`
- `Information`（Tushare API响应中常见）

这些问题需要用户检查API token、切换数据源或等待配额重置。

## 硬性检查清单

1. `artifacts/metrics.csv`存在且非空
2. `artifacts/equity.csv`存在且非空
3. `trade_count > 0`（0笔交易意味着信号Bug）
4. 权益序列不含`NaN`
5. `exit_code == 0`

## 修复原则

- 使用**edit_file**进行精确代码修复，而非用`write_file`重写整个文件，除非结构根本性损坏
- 仅修复Bug，不改变策略逻辑，除非用户明确要求
- 每次只修复一个问题，修复后立即重新运行回测
- 最多进行3轮修复迭代

## 修复后验证规则

修改`signal_engine.py`后，必须确认：
1. **AST语法通过**：`bash("python -c \"import ast; ast.parse(open('code/signal_engine.py').read()); print('OK')\"")`
2. **包含`class SignalEngine`**：文件必须定义`class SignalEngine`
3. **包含`def generate`**：类必须包含`def generate`方法
4. **重新运行回测**：修复后重新运行回测并验证结果

## `action_items`编写规则

诊断完成后，输出可操作的改进建议：
- 格式：`"将X从A改为B"`或`"在signal_engine.py中添加X逻辑"`
- 具体说明参数值、文件名和函数名
- 至少提供2项
- 示例：
  - `"在signal_engine.py第42行将RSI阈值从30改为25"`
  - `"在信号计算后添加signals = signals.fillna(0)以防止NaN传播"`
  - `"添加成交量过滤：成交量低于20日均值时跳过买入信号"`
