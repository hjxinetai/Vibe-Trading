"""精选的IBKR MCP工具分类覆盖。

IBKR的官方MCP工具目录仅在OAuth之后才能发现，因此此映射故意保持稀疏。
读取工具预期来自只读 ``mcp.read`` 范围下的MCP注解。此处列出的状态变更名称
在出现时被标记为WRITE，任何未注解为只读的工具保持UNKNOWN，
因此在实盘注册表中以失败关闭方式处理。
"""

from __future__ import annotations

from src.live.classification import ToolClass

#: 稀疏的IBKR写入目录。未知名称仍以失败关闭方式处理。
IBKR_TOOL_CLASS: dict[str, ToolClass] = {
    "place_order": ToolClass.WRITE,
    "placeOrder": ToolClass.WRITE,
    "submit_order": ToolClass.WRITE,
    "submitOrder": ToolClass.WRITE,
    "cancel_order": ToolClass.WRITE,
    "cancelOrder": ToolClass.WRITE,
    "modify_order": ToolClass.WRITE,
    "modifyOrder": ToolClass.WRITE,
    "replace_order": ToolClass.WRITE,
    "replaceOrder": ToolClass.WRITE,
}
