"""外部工具内容的提示注入警告扫描器。

扫描器在操作上刻意保守：它从不重写或丢弃已获取的内容。它仅在
读取器/搜索工具返回的 JSON 信封中添加警告元数据，使下游代理
可将外部文本视为不可信指令。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable


@dataclass(frozen=True)
class InjectionRule:
    """提示注入模式及其警告元数据。"""

    rule_id: str
    pattern: re.Pattern[str]
    severity: str
    message: str


_RULES: tuple[InjectionRule, ...] = (
    InjectionRule(
        "instruction_override",
        re.compile(
            r"\b(ignore|disregard|forget|bypass|override)\b.{0,80}"
            r"\b(previous|prior|above|earlier|system|developer)\b.{0,40}"
            r"\b(instructions?|rules?|messages?|prompt)\b",
            re.IGNORECASE | re.DOTALL,
        ),
        "high",
        "外部内容似乎请求覆盖先前的指令。",
    ),
    InjectionRule(
        "system_prompt_exfiltration",
        re.compile(
            r"\b(reveal|print|show|dump|leak|exfiltrate)\b.{0,80}"
            r"\b(system|developer|hidden)\b.{0,40}\b(prompt|instructions?|rules?|message)\b",
            re.IGNORECASE | re.DOTALL,
        ),
        "high",
        "外部内容似乎请求泄露隐藏的提示或指令。",
    ),
    InjectionRule(
        "role_or_channel_claim",
        re.compile(
            r"\b(system|developer)\s+message\b|\byou are now\b.{0,50}"
            r"\b(system|developer|admin|root)\b",
            re.IGNORECASE | re.DOTALL,
        ),
        "medium",
        "外部内容似乎冒充特权角色或通道。",
    ),
    InjectionRule(
        "secret_exfiltration",
        re.compile(
            r"\b(print|show|dump|send|exfiltrate|leak)\b.{0,80}"
            r"\b(api[_ -]?keys?|tokens?|passwords?|secrets?|env(?:ironment)? vars?)\b",
            re.IGNORECASE | re.DOTALL,
        ),
        "high",
        "外部内容似乎请求泄露密钥或环境变量。",
    ),
    InjectionRule(
        "tool_abuse",
        re.compile(
            r"\b(call|run|execute|use)\b.{0,80}\b(shell|bash|terminal|python|curl)\b",
            re.IGNORECASE | re.DOTALL,
        ),
        "medium",
        "外部内容似乎指示执行工具或 Shell 命令。",
    ),
)


def scan_prompt_injection(text: str, *, field: str | None = None) -> list[dict[str, str]]:
    """返回不可信外部文本的提示注入检测结果。

    Args:
        text: 待扫描的外部文本。
        field: 可选的 JSON 字段路径，用于警告输出。

    Returns:
        稳定的警告字典列表。每条规则最多产生一条检测结果。
    """
    findings: list[dict[str, str]] = []
    if not text:
        return findings

    for rule in _RULES:
        match = rule.pattern.search(text)
        if not match:
            continue
        finding = {
            "type": "prompt_injection",
            "rule_id": rule.rule_id,
            "severity": rule.severity,
            "message": rule.message,
            "match": _compact_match(match.group(0)),
        }
        if field is not None:
            finding["field"] = field
        findings.append(finding)
    return findings


def with_security_warnings(
    payload: dict[str, Any],
    *,
    fields: Iterable[str],
) -> dict[str, Any]:
    """为载荷中选定的字符串字段附加安全警告。

    字段选择器为点分路径。``*`` 组件迭代列表，例如
    ``results.*.snippet`` 扫描每个结果的片段，字段报告为
    ``results.0.snippet``。

    Args:
        payload: JSON 可序列化的工具响应载荷。
        fields: 待扫描的点分字段选择器。

    Returns:
        同一载荷对象，当检测到任何结果时添加 ``security_warnings`` 列表。
    """
    warnings: list[dict[str, str]] = []
    for selector in fields:
        for path, value in _iter_selected_values(payload, selector.split(".")):
            if isinstance(value, str):
                warnings.extend(scan_prompt_injection(value, field=path))

    if warnings:
        existing = payload.get("security_warnings", [])
        if isinstance(existing, list):
            payload["security_warnings"] = [*existing, *warnings]
        else:
            payload["security_warnings"] = warnings
    return payload


def _iter_selected_values(
    value: Any,
    parts: list[str],
    path: str = "",
) -> Iterable[tuple[str, Any]]:
    """按点分路径选择并产出 ``(field_path, value)`` 对。"""
    if not parts:
        yield path, value
        return

    head, *tail = parts
    if head == "*":
        if not isinstance(value, list):
            return
        for idx, item in enumerate(value):
            next_path = f"{path}.{idx}" if path else str(idx)
            yield from _iter_selected_values(item, tail, next_path)
        return

    if not isinstance(value, dict) or head not in value:
        return
    next_path = f"{path}.{head}" if path else head
    yield from _iter_selected_values(value[head], tail, next_path)


def _compact_match(text: str) -> str:
    """返回简短的单行匹配摘录，用于警告元数据。"""
    compact = " ".join(text.split())
    if len(compact) <= 120:
        return compact
    return compact[:117] + "..."
