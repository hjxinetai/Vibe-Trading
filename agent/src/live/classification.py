"""实盘通道远程 MCP 工具的读/写分类。

我们不拥有券商的工具名称或模式——它们是在运行时从我们无法控制的服务器
发现的，并且受邀请门控，因此分类必须由发现数据加上维护者策划的映射驱动，
绝不能盲目硬编码名称匹配而让未识别的工具静默通过。每个发现的工具通过
严格的优先级阶梯解析为三种分类之一（参见 ``docs/live-trading/SPEC.md`` §7.2）：

第 1 层——MCP 工具 ``annotations``（建议性的，服务器声明的）：
    * ``readOnlyHint is True``  → READ
    * ``readOnlyHint is False`` → WRITE（仅追加的订单仍然是写入）
    * ``readOnlyHint is None``  → 继续向下（缺失 ≠ 读取）
第 2 层——策划的每券商映射：显式的名称→分类映射。**映射优先于标注**——
    当映射命名了工具时，服务器用 ``readOnlyHint=True`` 撒谎的 ``place_order``
    不能降级策划的 WRITE。标注只能*捕获*映射遗漏的写入，不能*豁免*写入。
第 3 层——默认拒绝：既未标注为只读也不在映射中的任何内容为 UNKNOWN，
    下游与 WRITE 完全相同处理（门控包装，绝不作为普通读取工具）。

诚实性警告（来自 ``mcp.types.ToolAnnotations`` 自身的文档字符串）：
*"客户端不应基于从不受信任服务器接收的 ToolAnnotations 做出工具使用决策。"*
因此第 1 层的 READ 是放松安全的必要但非充分条件——它仅向下倾向于读取，
且仅当策划映射尚未将工具固定为 WRITE 时。
"""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING, Mapping

if TYPE_CHECKING:
    from mcp.types import ToolAnnotations


class ToolClass(str, Enum):
    """远程 MCP 工具的读/写分类。

    Attributes:
        READ: 观察为只读——包装为普通 ``MCPRemoteTool``。
        WRITE: 修改券商状态（下单/取消）——门控包装。
        UNKNOWN: 未识别——故障闭合，与 WRITE 相同处理。
    """

    READ = "read"
    WRITE = "write"
    UNKNOWN = "unknown"


def classify_tool(
    name: str,
    annotations: "ToolAnnotations | None",
    curated: Mapping[str, ToolClass] | None = None,
) -> ToolClass:
    """通过 3 层优先级阶梯对一个远程工具进行分类。

    策划映射是权威的：当它命名了工具时，无论任何标注如何，其分类都会
    被返回（欺骗性的 ``readOnlyHint`` 不能覆盖策划的 WRITE）。否则，
    显式的 ``readOnlyHint`` 决定；缺失的提示不被视为读取。其余为 UNKNOWN。

    Args:
        name: 远程工具名称（券商的未加前缀的名称）。
        annotations: 工具的 ``mcp.types.ToolAnnotations``，或当服务器
            未提供时为 ``None``。
        curated: 每券商的名称→:class:`ToolClass` 映射（第 2 层）。
            省略时，仅适用第 1 层和第 3 层（因此无标注的工具为 UNKNOWN）。

    Returns:
        解析后的 :class:`ToolClass`。
    """
    # 第 2 层：当映射命名了工具时优先。
    if curated is not None:
        pinned = curated.get(name)
        if pinned is not None:
            return pinned

    # 第 1 层：显式标注。缺失（None）提示继续向下。
    if annotations is not None:
        hint = getattr(annotations, "readOnlyHint", None)
        if hint is True:
            return ToolClass.READ
        if hint is False:
            return ToolClass.WRITE

    # 第 3 层：默认拒绝。
    return ToolClass.UNKNOWN
