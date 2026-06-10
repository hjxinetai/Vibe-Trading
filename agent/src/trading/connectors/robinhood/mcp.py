"""Robinhood远程MCP通用操作映射。"""

from __future__ import annotations

from typing import Any

_REMOTE_TOOL_NAMES = {
    "account": "get_account",
    "positions": "get_positions",
    "orders": "list_orders",
    "quote": "get_quotes",
}

_RUNNER_TOOL_NAMES = {
    "account": "get_account",
    "positions": "get_positions",
    "orders": "list_orders",
    "quote": "get_quotes",
    "submit_order": "place_order",
    "cancel_order": "cancel_order",
}


def remote_tool_name(operation: str) -> str | None:
    """返回通用操作对应的Robinhood远程工具名称。"""
    return _REMOTE_TOOL_NAMES.get(operation)


def runner_tool_name(operation: str) -> str | None:
    """返回实时运行器管道使用的Robinhood远程工具名称。"""
    return _RUNNER_TOOL_NAMES.get(operation)


def remote_arguments(operation: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """为Robinhood远程MCP操作规范化通用参数。"""
    if operation == "quote":
        symbol = arguments.get("symbol")
        symbols = arguments.get("symbols")
        return {"symbols": symbols or ([symbol] if symbol else [])}
    return {}
