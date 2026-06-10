"""最小聊天日志渲染器——演示的占位实现。

遍历回合字典列表，以预期的元信息头打印用户/助手行。
将富功能（可折叠工具时间线、Markdown 渲染、操作页脚）推迟到
演示后的工作——它们属于 Web 气泡（Parcel C / D），不属于 CLI 回放。

回合结构:
    {
        "role": "user" | "assistant",
        "content": str,
        "timestamp": str | None,   # ISO 或格式化时钟
        "meta": str | None,        # "Vibe · 4.1s · 1.2k tokens · $0.003"
    }
"""

from __future__ import annotations

from typing import Iterable, Mapping, Optional

from rich.console import Console
from rich.text import Text


def _resolve_console(console: Optional[Console]) -> Console:
    """返回 ``console``（如果提供），否则返回共享的 CLI 控制台。"""
    if console is not None:
        return console
    from cli.theme import get_console

    return get_console()


def _render_turn(turn: Mapping[str, object]) -> Text:
    """为一个回合组合元信息头行。"""
    role = str(turn.get("role", "user"))
    timestamp = turn.get("timestamp")
    meta = turn.get("meta")
    header = Text()
    if role == "assistant":
        # "Vibe" 是助手回合的品牌标识——使用主色调
        header.append("Vibe", style="bold #d97706")
    else:
        header.append("you", style="bold")
    if timestamp:
        header.append(f"  {timestamp}", style="dim")
    if meta:
        header.append(f"  ·  {meta}", style="dim")
    return header


def render_history(
    turns: Iterable[Mapping[str, object]],
    *,
    console: Optional[Console] = None,
) -> None:
    """将过去的回合打印到 ``console``。

    Args:
        turns: 回合字典的可迭代对象（结构见模块文档字符串）。
        console: 覆盖；默认为共享的 CLI 控制台。

    无返回值——这是一个副作用渲染器。
    """
    cons = _resolve_console(console)
    for turn in turns:
        cons.print(_render_turn(turn))
        content = str(turn.get("content", ""))
        if content:
            # 正文有意以纯文本渲染——markdown / katex
            # / 语法高亮位于 Web 气泡中。CLI 保持
            # 正文为等宽字体以便 diff 友好的回放。
            cons.print(content)
        cons.print()  # 回合之间的空行


__all__ = ["render_history"]
