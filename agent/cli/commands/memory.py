"""``/memory`` —— 列出 / 显示持久化记忆片段。

委托给旧版 ``cmd_memory_list`` / ``cmd_memory_show`` /
``cmd_memory_search`` 可调用对象。不带参数的 ``/memory`` 列出列表；
带单个参数显示某一条；``search <q>`` 运行全文搜索；
``forget <name>`` 删除一条。
"""

from __future__ import annotations

from typing import Any

from rich.console import Console
from rich.text import Text

from cli.theme import get_console


def _resolve_console() -> Console:
    """返回共享的 CLI 控制台。"""
    return get_console()


def cmd_memory(ctx: Any = None, *args: str) -> int:  # noqa: ARG001
    """分发子操作：

    * ``/memory``              → 列表
    * ``/memory <name>``       → 显示
    * ``/memory search <q>``   → 全文搜索
    * ``/memory forget <name>``→ 删除片段
    """
    console = _resolve_console()

    if not args:
        try:
            from cli._legacy import cmd_memory_list

            return cmd_memory_list()
        except Exception as exc:  # noqa: BLE001
            console.print(Text(f"/memory 列表失败: {exc}", style="bold red"))
            return 1

    sub = args[0]
    rest = args[1:]
    try:
        if sub == "search" and rest:
            from cli._legacy import cmd_memory_search

            return cmd_memory_search(" ".join(rest))
        if sub == "forget" and rest:
            from cli._legacy import cmd_memory_forget

            return cmd_memory_forget(rest[0], yes=False)
        from cli._legacy import cmd_memory_show

        return cmd_memory_show(sub)
    except Exception as exc:  # noqa: BLE001
        console.print(Text(f"/memory 失败: {exc}", style="bold red"))
        return 1


def run(ctx: Any = None, *args: str) -> int:
    """斜杠路由器的单一入口封装。"""
    return cmd_memory(ctx, *args)


__all__ = ["run", "cmd_memory"]
