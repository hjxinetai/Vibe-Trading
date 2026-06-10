"""``/help`` —— 显示斜杠命令列表和键盘快捷键。

将 ``SLASH_COMMANDS`` 渲染为两列 Rich 表格（名称使用主色调，
描述使用暗淡样式），外加一个简短的键盘快捷键面板。
"""

from __future__ import annotations

from typing import Any

from rich.console import Console
from rich.table import Table
from rich.text import Text

from .slash_router import SLASH_COMMANDS


def _resolve_console() -> Console:
    """返回共享的 CLI 控制台。"""
    from cli.theme import get_console

    return get_console()


_SHORTCUTS: tuple[tuple[str, str], ...] = (
    ("⏎",            "发送"),
    ("Shift+⏎",      "换行"),
    ("Tab",          "接受补全"),
    ("↑/↓",          "浏览历史（或导航补全项）"),
    ("Ctrl+C",       "清空输入 · 然后显示退出提示"),
    ("Ctrl+D",       "退出（自动保存会话）"),
    ("/",            "打开斜杠命令预览"),
)


def run(ctx: Any = None, *args: str) -> int:  # noqa: ARG001 — 此处未使用 ctx
    """打印帮助界面。始终返回 0。"""
    console = _resolve_console()

    commands_table = Table.grid(padding=(0, 2))
    commands_table.add_column(style="bold #d97706", no_wrap=True)
    commands_table.add_column(style="dim")
    for cmd in SLASH_COMMANDS:
        commands_table.add_row(f"/{cmd.name}", cmd.description)

    console.print()
    console.print(Text("命令", style="bold"))
    console.print(commands_table)
    console.print()

    shortcuts_table = Table.grid(padding=(0, 2))
    shortcuts_table.add_column(style="bold", no_wrap=True)
    shortcuts_table.add_column(style="dim")
    for key, desc in _SHORTCUTS:
        shortcuts_table.add_row(key, desc)

    console.print(Text("键盘", style="bold"))
    console.print(shortcuts_table)
    console.print()

    return 0


__all__ = ["run"]
