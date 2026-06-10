"""``/show``、``/skill``、``/pine`` —— 只读检查命令。

三者均已作为功能完整的 ``cmd_*`` 可调用对象存在于 ``cli._legacy`` 中；
本模块是一个薄垫片，使斜杠路由器可以按命令名分发而无需导入旧版模块的
顶层（该模块很重——它会拉入 providers、swarm 等）。
"""

from __future__ import annotations

from typing import Any

from rich.console import Console
from rich.text import Text

from cli.theme import get_console


def _resolve_console() -> Console:
    """返回共享的 CLI 控制台。"""
    return get_console()


def cmd_show(ctx: Any = None, *args: str) -> int:  # noqa: ARG001
    """``/show <run_id>`` —— 通过旧版处理器回放先前的运行。"""
    console = _resolve_console()
    if not args:
        console.print(Text("用法: /show <run_id>", style="bold red"))
        return 1
    try:
        from cli._legacy import cmd_show as legacy_show

        legacy_show(args[0])
        return 0
    except Exception as exc:  # noqa: BLE001
        console.print(Text(f"/show 失败: {exc}", style="bold red"))
        return 1


def cmd_skill(ctx: Any = None, *args: str) -> int:  # noqa: ARG001
    """``/skill`` —— 列出内置 + 用户技能（旧版 ``cmd_skills``）。"""
    console = _resolve_console()
    try:
        from cli._legacy import cmd_skills

        cmd_skills()
        return 0
    except Exception as exc:  # noqa: BLE001
        console.print(Text(f"/skill 失败: {exc}", style="bold red"))
        return 1


def cmd_pine(ctx: Any = None, *args: str) -> int:  # noqa: ARG001
    """``/pine <run_id>`` —— 为先前的回测生成 Pine Script。"""
    console = _resolve_console()
    if not args:
        console.print(Text("用法: /pine <run_id>", style="bold red"))
        return 1
    try:
        from cli._legacy import cmd_pine as legacy_pine

        legacy_pine(args[0])
        return 0
    except Exception as exc:  # noqa: BLE001
        console.print(Text(f"/pine 失败: {exc}", style="bold red"))
        return 1


_DISPATCH = {
    "show": cmd_show,
    "skill": cmd_skill,
    "pine": cmd_pine,
}


def run(ctx: Any = None, command: str = "show", *args: str) -> int:
    """分发 ``run("show", run_id)`` / ``run("skill")`` 等。"""
    handler = _DISPATCH.get(command)
    if handler is None:
        console = _resolve_console()
        console.print(Text(f"未知的 show 命令: /{command}", style="bold red"))
        return 1
    return handler(ctx, *args)


__all__ = ["run", "cmd_show", "cmd_skill", "cmd_pine"]
