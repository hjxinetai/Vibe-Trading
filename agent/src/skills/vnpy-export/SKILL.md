---
name: vnpy-export
description: 将 Vibe-Trading 回测策略导出为可运行的 vnpy CtaTemplate Python 类 — 支持A股股票、期货和加密货币，通过 BarGenerator + ArrayManager 实现。
category: tool
---

## 概述

本技能将 Vibe-Trading 策略翻译为 **vnpy `CtaTemplate` 子类** `.py` 文件，
可直接加载到 vnpy CTA 策略应用中进行实盘交易或 vnpy 回测。

输出文件：`artifacts/vnpy_strategy/<StrategyName>Strategy.py`（位于运行目录内）。

vnpy 是中国大陆使用最广泛的开源量化框架（GitHub 39k+ 星标）。
当用户要求导出到 vnpy、请求 `/vnpy` 命令，或想在 vnpy 的 CTA 回测器或实盘引擎中运行 Vibe-Trading 策略时，使用此技能。

---

## 工作流：从回测运行导出

1. `load_skill("vnpy-export")` — 阅读本指南
2. `read_file("config.json")` — 提取品种、日期、参数、周期
3. `read_file("code/signal_engine.py")` — 理解 Python 信号逻辑
4. 从 `config.json` 确定资产类别 → 选择正确的 CtaTemplate 约定（见下文）
5. 使用参考表将信号逻辑翻译为 CtaTemplate
6. `write_file("artifacts/vnpy_strategy/<StrategyName>Strategy.py")` — 保存输出
7. 在代码块中返回类及安装说明

## 工作流：从描述生成

1. `load_skill("vnpy-export")` — 阅读本指南
2. 根据用户的策略描述编写 CtaTemplate 类
3. `write_file("artifacts/vnpy_strategy/<StrategyName>Strategy.py")` — 保存输出
4. 返回类及安装和使用说明

---

## 资产类别约定

vnpy 对所有资产类型使用相同的 `CtaTemplate` 基类，但参数约定不同：

| 资产类别 | 品种示例 | `vt_symbol` 格式 | 仓位单位 |
|-------------|-------------------|---------------------|---------------|
| A股股票 | 平安银行 | `000001.SZSE` | 股（整手，最小100） |
| 期货 | IF2406 | `IF2406.CFFEX` | 手 |
| 加密货币 | BTC/USDT | `BTC/USDT.BINANCE` | 币 |

**股票**：仅使用 `buy` / `sell`（除非融资融券账户，否则不可做空）。
**期货/加密货币**：使用全部四个方向 — `buy`、`sell`、`short`、`cover`。

---

## CtaTemplate 结构

每个策略必须继承 `CtaTemplate` 并实现以下方法：

| 方法 | 用途 |
|--------|---------|
| `__init__` | 声明参数、变量、BarGenerator、ArrayManager |
| `on_init` | 启动时调用一次；调用 `load_bar(n)` 预热指标 |
| `on_start` | 用户启动策略时调用 |
| `on_stop` | 策略停止时调用 |
| `on_tick` | 接收实时 Tick 数据；转发给 BarGenerator |
| `on_bar` | 主逻辑 — 由 BarGenerator 每根 K 线调用一次 |
| `on_order` | 订单状态更新 |
| `on_trade` | 成交通知 |
| `on_stop_order` | 停止单状态（如使用停止单） |

**务必在** `on_bar` 开头调用 `self.cancel_all()` 以避免残留订单。
**务必在** `on_bar` 末尾调用 `self.put_event()` 以刷新 UI。

---

## 完整模板

参见 `scripts/cta_template.py` 获取完整可运行示例（MA 交叉）。
以下模板是标准骨架 — 替换 `# SIGNAL LOGIC` 部分：

```python
from vnpy.app.cta_strategy import (
    CtaTemplate,
    StopOrder,
    TickData,
    BarData,
    TradeData,
    OrderData,
    BarGenerator,
    ArrayManager,
)


class {{StrategyName}}Strategy(CtaTemplate):
    """
    Vibe-Trading 导出 — {{StrategyName}}
    生成自运行: {{run_id}}
    品种: {{vt_symbol}}
    """

    author = "Vibe-Trading"

    # ── 参数（可在 vnpy UI 中编辑）──────────────────────────────────
    {{param_name}} = {{param_default}}   # 每个参数一行

    parameters = [{{param_list_as_strings}}]

    # ── 变量（在 vnpy UI 中显示，策略重启时重置）────────────────────────
    {{var_name}} = 0.0   # 每个运行时变量一行

    variables = [{{var_list_as_strings}}]

    def __init__(self, cta_engine, strategy_name, vt_symbol, setting):
        super().__init__(cta_engine, strategy_name, vt_symbol, setting)
        self.bg = BarGenerator(self.on_bar)
        self.am = ArrayManager()

        # 初始化变量属性以匹配类级别默认值
        # （vnpy 要求为上面声明的变量创建实例属性）

    def on_init(self):
        self.write_log("策略初始化")
        self.load_bar({{warmup_bars}})   # 加载足够的 K 线预热所有指标

    def on_start(self):
        self.write_log("策略启动")
        self.put_event()

    def on_stop(self):
        self.write_log("策略停止")

    def on_tick(self, tick: TickData):
        self.bg.update_tick(tick)

    def on_bar(self, bar: BarData):
        self.cancel_all()

        am = self.am
        am.update_bar(bar)
        if not am.inited:
            return

        # ── 指标计算 ──────────────────────────────────────────
        # 使用映射表从 signal_engine.py 翻译指标

        # ── 信号逻辑 ──────────────────────────────────────────
        # 在此设置 cross_over / cross_under（或 long_signal / short_signal）

        # ── 下单执行 ──────────────────────────────────────────
        if cross_over:
            if self.pos == 0:
                self.buy(bar.close_price, 1)
            elif self.pos < 0:
                self.cover(bar.close_price, 1)
                self.buy(bar.close_price, 1)
        elif cross_under:
            if self.pos == 0:
                self.short(bar.close_price, 1)
            elif self.pos > 0:
                self.sell(bar.close_price, 1)
                self.short(bar.close_price, 1)

        self.put_event()

    def on_order(self, order: OrderData):
        pass

    def on_trade(self, trade: TradeData):
        self.put_event()

    def on_stop_order(self, stop_order: StopOrder):
        pass
```

---

## Python → ArrayManager 指标映射

`ArrayManager` 是 vnpy 内置的向量化指标库。当等效方法存在时，始终优先使用它而非 pandas — 它更快且避免前视偏差。

| Python（Vibe-Trading / pandas / ta-lib） | vnpy ArrayManager |
|----------------------------------------|-------------------|
| `df['close'].rolling(n).mean()` | `am.sma(n)` |
| `df['close'].ewm(span=n).mean()` | `am.ema(n)` |
| `ta.RSI(close, n)` | `am.rsi(n)` |
| `ta.MACD(close, 12, 26, 9)` | `am.macd(12, 26, 9)` → `(macd, signal, hist)` |
| 布林带 | `am.boll(n, dev)` → `(mid, upper, lower)` |
| ATR | `am.atr(n)` |
| ADX | `am.adx(n)` |
| `df['close'].rolling(n).std()` | `am.std(n)` |
| 随机指标 K, D | `am.kd(n, m)` → `(k, d)` |
| `df['high'].rolling(n).max()` | `am.high_array[-n:].max()` |
| `df['low'].rolling(n).min()` | `am.low_array[-n:].min()` |
| 唐奇安通道 | `am.donchian(n)` → `(upper, lower)` |
| `df['close'].shift(1)`（前一根 K 线） | `am.close_array[-2]` |
| 最近 N 根 K 线数组 | `am.sma(n, array=True)`（返回完整数组） |

**使用数组**：传入 `array=True` 获取完整历史数组（例如用于交叉检测）：

```python
fast_ma = am.sma(self.fast_window, array=True)
cross_over = fast_ma[-1] > slow_ma[-1] and fast_ma[-2] <= slow_ma[-2]
```

---

## 信号 → 下单映射

| Vibe-Trading 信号 | 仓位检查 | vnpy 调用 |
|---------------------|---------------|-----------|
| 做多入场 | `self.pos == 0` | `self.buy(price, volume)` |
| 做多入场（空头反转） | `self.pos < 0` | `self.cover(price, vol); self.buy(price, vol)` |
| 做多出场 | `self.pos > 0` | `self.sell(price, volume)` |
| 做空入场 | `self.pos == 0` | `self.short(price, volume)` |
| 做空入场（多头反转） | `self.pos > 0` | `self.sell(price, vol); self.short(price, vol)` |
| 做空出场 | `self.pos < 0` | `self.cover(price, volume)` |
| 全部平仓（止损信号） | 任意 | `self.cancel_all()` 然后按需 `sell` / `cover` |

**价格约定**：
- 回测：使用 `bar.close_price`（等效市价单）
- 限价单实盘：使用 `bar.close_price` ± 小偏移（如 `* 1.001`）
- 停止单：使用 `self.buy_stop(trigger, volume)` / `self.short_stop(trigger, volume)`

**数量约定**：
- 股票：数量单位为股；必须是100的整数倍（整手）
- 期货：数量单位为手（CtaTemplate 策略通常为1）
- 加密货币：数量单位为基础货币（如 BTC）

---

## 多时间周期策略

当 Vibe-Trading 策略使用多个时间周期（如日线信号、小时线入场）时：

```python
def __init__(self, ...):
    super().__init__(...)
    self.bg = BarGenerator(self.on_bar, 5, self.on_5min_bar)   # 5分钟 K 线
    self.bg_d = BarGenerator(self.on_bar, window=1, on_window_bar=self.on_daily_bar,
                              interval=Interval.DAILY)          # 日线 K 线
    self.am = ArrayManager()
    self.am_d = ArrayManager(size=100)                          # 日线 ArrayManager

def on_bar(self, bar: BarData):
    self.bg.update_bar(bar)    # 喂入5分钟生成器

def on_5min_bar(self, bar: BarData):
    self.bg_d.update_bar(bar)  # 喂入日线生成器
    # 在此放置日内入场逻辑

def on_daily_bar(self, bar: BarData):
    self.am_d.update_bar(bar)
    # 在此放置日线趋势过滤逻辑
```

---

## 输出文件说明

将生成的文件保存至：`artifacts/vnpy_strategy/<StrategyName>Strategy.py`

在 vnpy 中加载：

1. 将文件复制到 vnpy 项目的 `strategies/` 文件夹（或 `sys.path` 上的任意文件夹）
2. 打开 vnpy Trader → CTA 策略应用
3. 点击**添加策略** → 从下拉菜单中选择 `<StrategyName>Strategy`
4. 设置 `vt_symbol`（如 `IF2406.CFFEX`）并调整参数
5. 点击**初始化** → **启动**开始运行

运行 vnpy 回测器：

```python
from vnpy.app.cta_backtester import BacktestingEngine
from vnpy.trader.constant import Interval

engine = BacktestingEngine()
engine.set_parameters(
    vt_symbol="000001.SZSE",
    interval=Interval.DAILY,
    start=datetime(2020, 1, 1),
    end=datetime(2024, 1, 1),
    rate=0.0003,
    slippage=0.02,
    size=1,
    pricetick=0.01,
    capital=1_000_000,
)
engine.add_strategy({{StrategyName}}Strategy, {})
engine.load_data()
engine.run_backtesting()
df = engine.calculate_result()
engine.calculate_statistics()
engine.show_chart()
```

---

## 质量检查清单

保存输出文件之前：

- [ ] 类名以 `Strategy` 结尾且与文件名匹配
- [ ] 所有 `parameters` 条目都有匹配的类级别默认值和 `__init__` 实例属性
- [ ] 所有 `variables` 条目都有在 `__init__` 中初始化的匹配实例属性
- [ ] `on_bar` 开头调用了 `self.cancel_all()`
- [ ] `on_bar` 末尾调用了 `self.put_event()`
- [ ] `on_bar` 在 `not am.inited` 时提前返回
- [ ] 每次下单前都检查了 `self.pos` 的仓位方向
- [ ] 股票：除非明确要求融资融券，否则不调用 `short` / `cover`
- [ ] `on_init` 中的 `load_bar(n)` 预热至少为 `max(所有指标窗口) + 2`
- [ ] 文件顶部注释块注明了原始 Vibe-Trading `run_id` 和品种

---

## 参考

- vnpy CtaTemplate 源码：`vnpy/app/cta_strategy/template.py`
- ArrayManager 源码：`vnpy/app/cta_strategy/base.py`
- 官方文档：https://www.vnpy.com/docs/cn/cta_strategy.html
- 官方示例策略：`vnpy/app/cta_strategy/strategies/`
