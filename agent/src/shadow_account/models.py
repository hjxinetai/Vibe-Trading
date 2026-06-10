"""影子账户数据契约（冻结的数据类）。

完整契约请参见 `docs/shadow-account-spec.md`。这些类型是
提取器 / 代码生成 / 回测器 / 报告器之间的稳定边界。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class ShadowRule:
    """从盈利往返交易中提炼的一条人类可读的if-then规则。

    属性:
        rule_id: 稳定ID，如 "R1"、"R2"。
        human_text: 中文自然语言描述（<=30字符）。
        entry_condition: 用于代码生成的结构化条件字典。键为
            特征名称（如 "prior_5d_return"、"market"）；值为
            标量或 (op, value) 元组（如 ("<=", -0.08)）。
        exit_condition: 结构化出场条件字典。
        holding_days_range: (最小, 最大) 整数天数。
        support_count: 支持此规则的盈利往返交易数量。
        coverage_rate: 此规则覆盖的所有盈利往返交易的比例。
        sample_trades: 代表性的 "<symbol>@<date>" 字符串。
        weight: 代码生成的信号权重（默认1.0）。
    """

    rule_id: str
    human_text: str
    entry_condition: dict[str, Any]
    exit_condition: dict[str, Any]
    holding_days_range: tuple[int, int]
    support_count: int
    coverage_rate: float
    sample_trades: tuple[str, ...]
    weight: float = 1.0


@dataclass(frozen=True)
class ShadowProfile:
    """用户提取的交易影子。

    属性:
        shadow_id: "shadow_<8位十六进制>" 唯一ID。
        created_at: ISO8601 UTC时间戳。
        journal_hash: 源日志内容的SHA1哈希，用于幂等性。
        source_market: 日志中的主要市场（如 "china_a" 等）。
        profitable_roundtrips: 用于提取的盈利往返交易数量。
        total_roundtrips: 日志中的总往返交易数量。
        date_range: 日志的 (起始ISO, 结束ISO)。
        profile_text: 第1节的一段中文画像。
        rules: 3-5条ShadowRule的元组。
        preferred_markets: 用户实际交易的市场，按频率排序。
        typical_holding_days: (中位数, p75) 天数。
    """

    shadow_id: str
    created_at: str
    journal_hash: str
    source_market: str
    profitable_roundtrips: int
    total_roundtrips: int
    date_range: tuple[str, str]
    profile_text: str
    rules: tuple[ShadowRule, ...]
    preferred_markets: tuple[str, ...]
    typical_holding_days: tuple[float, float]

    def to_dict(self) -> dict[str, Any]:
        """序列化为JSON安全的字典。"""
        return asdict(self)


@dataclass(frozen=True)
class AttributionBreakdown:
    """用户已实现交易与影子之间的Delta PnL归因。

    所有PnL字段以日志的账户货币计。
    """

    missed_signals_pnl: float
    noise_trades_pnl: float
    early_exit_pnl: float
    late_exit_pnl: float
    overtrading_pnl: float
    counterfactual_trades: tuple[dict[str, Any], ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ShadowBacktestResult:
    """多市场影子回测 + 归因的输出。"""

    shadow_id: str
    per_market: dict[str, dict[str, float]]
    combined: dict[str, float]
    equity_curves: dict[str, list[tuple[str, float]]]
    attribution: AttributionBreakdown
    shadow_total_pnl: float
    real_total_pnl: float
    delta_pnl: float
