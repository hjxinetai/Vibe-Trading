"""``/history``、``/search``、``/export`` —— 会话生命周期命令。

* ``/history`` 列出最近的会话（旧版 ``cmd_sessions``）。
* ``/search <query>`` 通过 :class:`src.session.search.SessionSearchIndex`
  在会话存储中运行 FTS5 全文搜索。
* ``/export`` 是占位符——富导出功能位于 Web 端。
"""

from __future__ import annotations

from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.text import Text

from cli.theme import get_console


def _resolve_console() -> Console:
    """返回共享的 CLI 控制台。"""
    return get_console()


def cmd_history(ctx: Any = None, *args: str) -> int:  # noqa: ARG001
    """通过旧版 ``cmd_sessions`` 列出最近的会话。"""
    console = _resolve_console()
    try:
        from cli._legacy import cmd_sessions

        cmd_sessions()
        return 0
    except Exception as exc:  # noqa: BLE001
        console.print(Text(f"/history 失败: {exc}", style="bold red"))
        return 1


def cmd_search(ctx: Any = None, *args: str) -> int:  # noqa: ARG001
    """跨已记录会话的全文搜索。"""
    console = _resolve_console()
    if not args:
        console.print(Text("用法: /search <查询>", style="bold red"))
        return 1

    query = " ".join(args)
    try:
        from src.session.search import get_shared_index

        index = get_shared_index()
        matches = index.search(query)
    except Exception as exc:  # noqa: BLE001
        console.print(Text(f"/search 失败: {exc}", style="bold red"))
        return 1

    if not matches:
        console.print(Text(f"未找到 '{query}' 的匹配项。", style="dim"))
        return 0

    for hit in matches:
        line = Text()
        line.append(str(hit.session_id), style="bold")
        line.append("  ")
        line.append(hit.title, style="dim")
        line.append("  ")
        line.append(hit.snippet or "", style="dim")
        console.print(line)
    return 0


def cmd_export(ctx: Any = None, *args: str) -> int:  # noqa: ARG001
    """占位符，待富导出功能上线。"""
    console = _resolve_console()
    body = Text()
    body.append("/export 尚未接入交互式 CLI。\n\n", style="dim")
    body.append("在此之前: ", style="dim")
    body.append("Web UI 可从消息页脚导出 md/json。", style="bold")
    console.print(Panel(body, title="/export", border_style="dim", padding=(1, 2)))
    return 0


_DISPATCH = {
    "history": cmd_history,
    "search": cmd_search,
    "export": cmd_export,
}


def run(ctx: Any = None, command: str = "history", *args: str) -> int:
    """分发 ``run("history")`` / ``run("search", ...)`` / ``run("export")``。"""
    handler = _DISPATCH.get(command)
    if handler is None:
        console = _resolve_console()
        console.print(Text(f"未知的 session 命令: /{command}", style="bold red"))
        return 1
    return handler(ctx, *args)


__all__ = ["run", "cmd_history", "cmd_search", "cmd_export"]
