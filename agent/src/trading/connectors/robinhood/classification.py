"""Robinhood Agentic Trading 的精选读写分类映射。

分类梯队的第2层（:mod:`src.live.classification`）：以券商远程工具名称
为键的显式、版本控制映射。映射条目是权威的，当与第1层 ``annotations``
不一致时覆盖之（例如 ``place_order`` 上欺骗性的 ``readOnlyHint=True``
不能降级为精选的WRITE）。不在此映射中且未注解为只读的工具为UNKNOWN，
被视为WRITE（失败关闭）。

此映射是冻结的规范Robinhood目录（SPEC §7.5）：
``READ = {get_account, get_positions, get_quotes, list_orders}`` 和
``WRITE = {place_order, cancel_order}``。券商报告的任何不在此映射中
且未注解为只读的工具解析为UNKNOWN → 被视为WRITE（失败关闭），
因此无法识别的新券商工具永远不会作为普通读取操作通过。在此添加工具
只需对此字典进行局部编辑以及分类测试参数化列表。
"""

from __future__ import annotations

from src.live.classification import ToolClass

#: 冻结的规范Robinhood读写目录。
ROBINHOOD_TOOL_CLASS: dict[str, ToolClass] = {
    # 读取
    "get_account": ToolClass.READ,
    "get_positions": ToolClass.READ,
    "get_quotes": ToolClass.READ,
    "list_orders": ToolClass.READ,
    # 写入
    "place_order": ToolClass.WRITE,
    "cancel_order": ToolClass.WRITE,
}
