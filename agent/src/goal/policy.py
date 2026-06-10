"""金融研究目标的策略辅助函数。"""

from __future__ import annotations

import re

_EXECUTION_PATTERNS = (
    re.compile(r"\b(place|submit|execute|send)\b.{0,40}\b(order|trade)\b", re.I),
    re.compile(
        r"\b(buy|sell|short|long)\b.{0,40}\b(now|immediately|market order|limit order|shares?|contracts?|btc|eth|usdt)\b",
        re.I,
    ),
    re.compile(r"(下单|市价单|限价单|马上买|立即买|现在买|马上卖|立即卖|现在卖)"),
)


def normalize_required_text(value: str, field_name: str) -> str:
    """去除并验证必填文本字段。

    Args:
        value: 用户提供的文本。
        field_name: 用于错误消息的字段名。

    Returns:
        去除空白后的值。

    Raises:
        ValueError: 如果去除空白后的值为空。
    """
    text = value.strip()
    if not text:
        raise ValueError(f"{field_name} cannot be empty")
    return text


def reject_live_execution_objective(objective: str) -> None:
    """拒绝直接的实盘交易或下单执行目标文本。

    Args:
        objective: 研究目标。

    Raises:
        ValueError: 如果目标看起来像执行请求。
    """
    text = objective.strip()
    for pattern in _EXECUTION_PATTERNS:
        if pattern.search(text):
            raise ValueError("live trading or execution goals are not supported")
