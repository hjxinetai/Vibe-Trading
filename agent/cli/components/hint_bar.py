"""底部提示栏——左对齐 + 右对齐。

渲染单行提示，其中右对齐的段落始终紧贴终端边缘，不受左段宽度影响。
镜像自 dexter 的 ``hint-bar.ts``。

用于展示键盘指引（"Tab 补全 · /help 查看命令"）和临时状态
（"输入已清空"、"已取消"）。
"""

from __future__ import annotations

import shutil

from rich.text import Text


def _terminal_width(default: int = 80) -> int:
    """尽力检测终端宽度（优雅回退）。"""
    try:
        size = shutil.get_terminal_size((default, 20))
        return max(20, size.columns)
    except (OSError, ValueError):
        return default


def render_hint_bar(left: str, right: str = "", *, width: int | None = None) -> Text:
    """返回一个包含 ``left`` 和右对齐 ``right`` 的 Rich :class:`Text` 行。

    提示栏始终适配终端宽度：
        * 如果 ``left + right`` 能放下，在两者之间填充空格
        * 否则截断左段并附加省略号，使右段提示保持可见
          （右侧提示通常携带*当前* Ctrl+C 语义——丢失它比丢失上下文更糟）

    Args:
        left: 左段内容（例如 ``"↑/↓ 导航 · Tab/⏎ 选择"``）。
        right: 右段内容（例如 ``"Esc 取消"``）；可为空。
        width: 覆盖终端宽度。默认自动检测。
    """
    cols = width if width is not None else _terminal_width()
    if right == "":
        # 仅左侧提示——截断并填充至宽度，全程使用暗淡样式。
        text = Text(left[:cols], style="dim")
        return text

    # 在左右段之间至少保留一个空格。
    available_for_left = cols - len(right) - 1
    if available_for_left < 1:
        # 仅右段就比终端宽——只显示右段。
        return Text(right[: cols].rjust(cols), style="dim")

    if len(left) > available_for_left:
        left = left[: max(1, available_for_left - 1)].rstrip() + "…"

    padding = cols - len(left) - len(right)
    if padding < 1:
        padding = 1
    bar = Text()
    bar.append(left, style="dim")
    bar.append(" " * padding)
    bar.append(right, style="dim")
    return bar


__all__ = ["render_hint_bar"]
