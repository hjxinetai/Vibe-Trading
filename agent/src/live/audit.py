"""实盘操作审计账本（SPEC.md 授权 §5）。

每一笔实盘操作——下单、门控拒绝订单、提交授权、触发违规、触发/清除紧急停止——都会向专用的只追加账本
``<runtime_root>/live/audit.jsonl`` 追加一条不可变记录。该账本与每次运行的研究追踪分离，
因为它是合规级别的记录，必须在运行目录清理后仍然保留：这是"展示代理用真金白银做了什么"的权威答案。

``mandate_snapshot_ref`` + ``consent_record_ref`` 共同使每笔实盘订单可追溯至授权该授权令的
用户点击——这是核心问责链。

**三个输出目标（SPEC §5）。** 每条脱敏记录会扇出到最多三个只追加目标：
(1) 上方的专用合规账本；(2) 每次运行的 ``TraceWriter``（``type="live_action"``，
与运行目录中的 ``tool_call`` / ``tool_result`` 并列），当提供时；
(3) 上层 ``event_callback``（``"live.action"``），以便 CLI/前端可以内联渲染该操作。
目标 2 和 3 是可选的——缺失时静默跳过——专用账本始终写入。

**脱敏处理（SPEC §5 / #142 共享辅助函数）。** 券商请求/响应可能携带 OAuth 令牌、
账号和 PII。每条记录在写入任何目标之前都会通过
:func:`src.tools.redaction.redact_payload` 进行清洗，因此敏感值在到达追踪、
实盘账本或 SSE 总线之前已被替换为 ``[redacted]``。授权令携带的不透明
``account_ref`` 来源故意不作为此处的记录字段，而是在别处保留为
授权令→授权的问责链。
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal, Protocol

from src.live.paths import live_root
from src.tools.redaction import redact_payload

logger = logging.getLogger(__name__)

#: 实盘操作记录的 SSE / 上层事件名称（SPEC §5）。
_LIVE_ACTION_EVENT = "live.action"

#: 追踪记录类型，使实盘操作与每次运行追踪中的 ``tool_call`` /
#: ``tool_result`` 并列（SPEC §5）。
_LIVE_ACTION_TRACE_TYPE = "live_action"


class _TraceWriterLike(Protocol):
    """每次运行追踪输出的结构类型。

    匹配 :class:`src.agent.trace.TraceWriter`，但不将受保护的代理核心
    导入实盘模块。
    """

    def write(self, entry: dict[str, Any]) -> None: ...


#: 上层回调签名：``event_callback(event_name, payload)``——与已承载
#: ``tool_call`` / ``tool_result`` 的总线相同（SPEC §5）。
EventCallback = Callable[[str, dict[str, Any]], Any]

_LEDGER_FILENAME = "audit.jsonl"

#: 规范的实盘操作类型（SPEC §5）。
LiveActionKind = Literal[
    "order_placed",
    "order_rejected",
    "mandate_committed",
    "breach",
    "halt_tripped",
    "halt_cleared",
]

#: 规范的结果类型（SPEC §5）。
LiveActionOutcome = Literal["accepted", "filled", "rejected", "error", "blocked"]


def _new_audit_id() -> str:
    """返回带有 ``la_`` 前缀的新唯一审计 ID（SPEC §5）。"""
    return f"la_{uuid.uuid4().hex}"


def _utc_now_iso_ms() -> str:
    """返回当前 UTC 时间，格式为毫秒精度的 ISO-8601 字符串。"""
    now = datetime.now(timezone.utc)
    return now.isoformat(timespec="milliseconds")


def audit_ledger_path() -> Path:
    """返回专用实盘操作账本的路径。

    Returns:
        ``<runtime_root>/live/audit.jsonl``。文件/父目录不会在此创建；
        :func:`write_live_action` 在首次追加时创建目录。
    """
    return live_root() / _LEDGER_FILENAME


@dataclass(frozen=True)
class LiveActionEvent:
    """一条不可变的实盘操作审计记录（SPEC.md 授权 §5）。

    Attributes:
        kind: 实盘操作类型（``order_placed`` | ``order_rejected`` |
            ``mandate_committed`` | ``breach`` | ``halt_tripped`` |
            ``halt_cleared``）。
        session_id: 来源会话 ID。
        outcome: 操作结果（``accepted`` | ``filled`` | ``rejected`` |
            ``error`` | ``blocked``）。
        server: 来源服务器/券商标识，例如 ``"robinhood"``（#142 来源元数据，复用）。
        remote_tool: 调用的券商远程工具名称，例如 ``"place_order"``。
        intent_normalized: 人类可读的标准化意图，
            例如 ``"buy 3 NVDA @ market"``。
        mandate_snapshot_ref: 哪个授权令授权了该操作——问责链的前半部分。
        consent_record_ref: 哪个用户授权授权了该授权令——问责链的后半部分。
        broker_request: 发送给券商的原始请求。写入/发出前**已脱敏**。
        broker_response: 券商的原始响应。写入/发出前**已脱敏**。
        gate_decision: 执行门控的裁决，例如
            ``{"allowed": True, "checked_limits": [...]}``。
        error: 当 ``outcome == "error"`` 时的错误描述，否则为 ``None``。
        audit_id: 唯一 ID（``la_<hex>``）；省略时自动生成。
        ts: ISO-8601 UTC 时间戳（毫秒精度）；省略时自动生成。
    """

    kind: LiveActionKind
    session_id: str
    outcome: LiveActionOutcome
    server: str
    remote_tool: str | None = None
    intent_normalized: str | None = None
    mandate_snapshot_ref: str | None = None
    consent_record_ref: str | None = None
    broker_request: dict[str, Any] | None = None
    broker_response: dict[str, Any] | None = None
    gate_decision: dict[str, Any] | None = None
    error: str | None = None
    audit_id: str = field(default_factory=_new_audit_id)
    ts: str = field(default_factory=_utc_now_iso_ms)

    def to_record(self) -> dict[str, Any]:
        """返回此事件的脱敏后、可 JSON 序列化的记录。

        结构中任意位置的敏感键（特别是 ``broker_request`` / ``broker_response``
        内部）会通过 :func:`src.tools.redaction.redact_payload` 替换为
        ``[redacted]``。字段顺序与 SPEC §5 模式一致，便于阅读。

        Returns:
            一个可安全追加到账本和在 SSE 总线上发出的新字典。
            事件本身永远不会被修改。
        """
        record: dict[str, Any] = {
            "audit_id": self.audit_id,
            "ts": self.ts,
            "session_id": self.session_id,
            "kind": self.kind,
            "intent_normalized": self.intent_normalized,
            "mandate_snapshot_ref": self.mandate_snapshot_ref,
            "consent_record_ref": self.consent_record_ref,
            "broker_request": self.broker_request,
            "broker_response": self.broker_response,
            "outcome": self.outcome,
            "gate_decision": self.gate_decision,
            "server": self.server,
            "remote_tool": self.remote_tool,
            "error": self.error,
        }
        return redact_payload(record)


def write_live_action(
    event: LiveActionEvent,
    *,
    event_callback: EventCallback | None = None,
    trace_writer: _TraceWriterLike | None = None,
) -> dict[str, Any]:
    """将脱敏的实盘操作记录扇出到最多三个输出目标（SPEC §5）。

    记录首先通过 :func:`src.tools.redaction.redact_payload` 进行脱敏，
    然后才进行任何写入或发出，因此 OAuth 令牌/账号/PII 永远不会到达
    账本、追踪或上层。相同的脱敏字典随后被发送到每个已配置的目标：

    1. **专用账本**（始终）——以单行 JSONL 追加到
       ``<runtime_root>/live/audit.jsonl``，带尾部换行符，以追加模式打开，
       因此并发写入者无法截断它（只追加）。目录树在首次写入时以
       ``0700`` 权限创建。
    2. **每次运行追踪**（当提供 ``trace_writer`` 时）——通过
       ``trace_writer.write({...})`` 写入，``type="live_action"``，
       使其在运行目录中与 ``tool_call`` / ``tool_result`` 并列。
    3. **上层**（当提供 ``event_callback`` 时）——以
       ``event_callback("live.action", record)`` 调用，以便 CLI/前端
       内联渲染该操作。通知永远不会门控自主性（SPEC §5）。

    可选目标在未提供时静默跳过，保持与仅账本调用者
    （``write_live_action(event)``）的向后兼容性。

    Args:
        event: 要记录的实盘操作事件。
        event_callback: 可选的上层总线 ``(event_name, payload)`` 可调用对象；
            为 ``None`` 时跳过。
        trace_writer: 可选的每次运行追踪输出，暴露 ``write(dict)``；
            为 ``None`` 时跳过。

    Returns:
        脱敏后的记录字典——与写入每个目标的内容相同——
        供调用者嵌入或重新发出。
    """
    record = event.to_record()

    # 目标 1：专用合规账本（始终，只追加）。
    path = audit_ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    line = json.dumps(record, ensure_ascii=False)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")

    # 目标 2：每次运行追踪（可选）。type="live_action" 与本次运行的
    # tool_call / tool_result 并列。
    if trace_writer is not None:
        trace_writer.write({"type": _LIVE_ACTION_TRACE_TYPE, **record})

    # 目标 3：上层 / SSE 总线（可选，非阻塞通知）。
    if event_callback is not None:
        event_callback(_LIVE_ACTION_EVENT, record)

    return record
