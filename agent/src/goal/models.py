"""金融研究目标的数据模型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class GoalStatus(str, Enum):
    """金融研究目标的生命周期状态。"""

    ACTIVE = "active"
    PAUSED = "paused"
    WAITING_USER = "waiting_user"
    NEEDS_REFRESH = "needs_refresh"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    COMPLIANCE_BLOCKED = "compliance_blocked"
    BLOCKED = "blocked"
    BUDGET_LIMITED = "budget_limited"
    USAGE_LIMITED = "usage_limited"
    COMPLETE = "complete"
    CANCELLED = "cancelled"
    SUPERSEDED = "superseded"


class RiskTier(str, Enum):
    """目标的风险分类。"""

    RESEARCH_GENERAL = "research_general"
    MARKET_SPECIFIC_SHORT_TERM = "market_specific_short_term"
    PERSONALIZED_ADVICE_OR_POSITION_SIZING = "personalized_advice_or_position_sizing"
    LIVE_TRADING_OR_EXECUTION = "live_trading_or_execution"


class StaleGoalError(ValueError):
    """当模型轮次尝试变更过期或已替换的目标时抛出。"""


@dataclass(frozen=True)
class GoalRecord:
    """已持久化的金融研究目标记录。"""

    goal_id: str
    session_id: str
    status: GoalStatus
    objective: str
    ui_summary: str
    source: str
    protocol: str
    risk_tier: RiskTier
    token_budget: int | None = None
    tokens_used: int = 0
    turn_budget: int | None = None
    turns_used: int = 0
    time_budget_seconds: int | None = None
    time_used_seconds: int = 0
    budget_wrapup_sent: bool = False
    created_at: str = ""
    updated_at: str = ""
    completed_at: str | None = None
    recap: str | None = None


@dataclass(frozen=True)
class GoalClaim:
    """由目标账本跟踪的研究声明。"""

    claim_id: str
    goal_id: str
    session_id: str
    claim_type: str
    text: str
    status: str
    created_at: str = ""
    updated_at: str = ""


@dataclass(frozen=True)
class GoalCriterion:
    """完成前必须被覆盖的协议标准。"""

    criterion_id: str
    goal_id: str
    session_id: str
    text: str
    required: bool = True
    status: str = "pending"
    freshness_requirement: str | None = None
    protocol_step: str | None = None
    created_at: str = ""
    updated_at: str = ""


@dataclass(frozen=True)
class EvidenceInput:
    """向目标追加可追溯证据的输入。"""

    text: str
    criterion_id: str | None = None
    claim_id: str | None = None
    evidence_type: str = "evidence"
    tool_call_id: str | None = None
    run_id: str | None = None
    source_provider: str | None = None
    source_type: str | None = None
    source_uri: str | None = None
    symbol_universe: list[str] = field(default_factory=list)
    benchmark: list[str] = field(default_factory=list)
    timeframe: str | None = None
    method: str | None = None
    assumptions: dict[str, Any] = field(default_factory=dict)
    artifact_path: str | None = None
    artifact_hash: str | None = None
    data_as_of: str | None = None
    confidence: str | None = None
    caveat: str | None = None
    contradicts_claim_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class EvidenceRecord:
    """关联到目标标准或声明的已持久化证据行。"""

    evidence_id: str
    goal_id: str
    session_id: str
    text: str
    criterion_id: str | None = None
    claim_id: str | None = None
    evidence_type: str = "evidence"
    tool_call_id: str | None = None
    run_id: str | None = None
    source_provider: str | None = None
    source_type: str | None = None
    source_uri: str | None = None
    symbol_universe: list[str] = field(default_factory=list)
    benchmark: list[str] = field(default_factory=list)
    timeframe: str | None = None
    method: str | None = None
    assumptions: dict[str, Any] = field(default_factory=dict)
    artifact_path: str | None = None
    artifact_hash: str | None = None
    retrieved_at: str = ""
    data_as_of: str | None = None
    freshness_status: str = "unknown"
    verification_status: str = "unverified"
    confidence: str | None = None
    caveat: str | None = None
    contradicts_claim_ids: list[str] = field(default_factory=list)
    created_at: str = ""


@dataclass(frozen=True)
class AuditRow:
    """单个标准的完成审计行。"""

    criterion_id: str
    result: str
    evidence_ids: list[str]
    notes: str = ""
