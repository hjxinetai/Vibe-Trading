"""聊天流程斜杠命令：``/model``、``/clear``、``/journal``、
``/shadow``、``/swarm``、``/debug``、``/quit``。

``/model`` 通过旧版 ``_show_settings`` 辅助函数渲染当前配置。
``/swarm`` 分发到旧版 ``_handle_swarm_command`` 以保持现有预设正常工作。
``/clear`` 清屏并重新打印横幅。``/journal``、``/shadow`` 和 ``/debug``
显示"即将推出"的占位面板，指向已有的回退工作流。
"""

from __future__ import annotations

import os
from typing import Any, Optional

from rich.console import Console
from rich.panel import Panel
from rich.text import Text

from cli.theme import get_console


def _resolve_console(console: Optional[Console] = None) -> Console:
    """返回共享的 CLI 控制台，或调用方提供的覆盖。"""
    if console is not None:
        return console
    return get_console()


def _coming_soon(command: str, *, hint: str) -> int:
    """为尚未接入的命令渲染占位面板。"""
    console = _resolve_console()
    body = Text()
    body.append(f"/{command} 尚未接入交互式 CLI。\n\n", style="dim")
    body.append("在此之前: ", style="dim")
    body.append(hint, style="bold")
    console.print(Panel(body, title=f"/{command}", border_style="dim", padding=(1, 2)))
    return 0


# --- /model ----------------------------------------------------------------


def cmd_model(ctx: Any = None, *args: str) -> int:  # noqa: ARG001 — ctx 未使用
    """打印当前的 provider/model 及如何重新运行向导。"""
    console = _resolve_console()
    try:
        from cli._legacy import _show_settings

        _show_settings()
    except Exception as exc:  # noqa: BLE001 — 部分安装时旧版可能不可用
        provider = os.getenv("LANGCHAIN_PROVIDER", "(未设置)")
        model = os.getenv("LANGCHAIN_MODEL_NAME", "(未设置)")
        console.print(Text(f"Provider: {provider}", style="bold"))
        console.print(Text(f"Model:    {model}", style="bold"))
        console.print(Text(f"(旧版 _show_settings 不可用: {exc})", style="dim"))

    console.print()
    console.print(
        Text(
            "运行 `vibe-trading init` 以切换 provider、model 或凭据。",
            style="dim",
        )
    )
    return 0


# --- /clear, /journal, /shadow, /swarm, /debug, /quit ----------------------


def cmd_clear(ctx: Any = None, *args: str) -> int:  # noqa: ARG001
    """清屏并重新打印欢迎横幅。"""
    console = _resolve_console()
    try:
        console.clear()
    except Exception:  # noqa: BLE001 — 在哑终端上 clear 可能失败
        pass
    # 尽力重新打印横幅，使对话看起来是全新的。
    # 复用启动时填充的缓存统计，使重绘的横幅显示真实的
    # skills / tools / sessions 计数，而非零。
    try:
        from cli.intro import print_banner
        from cli.main import _collect_banner_stats

        print_banner(console, **_collect_banner_stats())
    except Exception:  # noqa: BLE001
        console.print(Text("对话已清空。", style="dim"))
    # 调用方还应清除内存中的对话历史。
    if ctx is not None and hasattr(ctx, "history"):
        try:
            ctx.history.clear()
        except Exception:  # noqa: BLE001
            pass
    return 0


def _queue_prompt(ctx: Any, prompt: str) -> bool:
    """将 ``prompt`` 暂存到 ``ctx.pending_prompt`` 供循环消费。

    如果上下文暴露了可写的 ``pending_prompt`` 属性则返回 ``True``，
    否则返回 ``False``（例如小型测试桩）——调用方在此情况下
    回退为打印规范指令。
    """
    if ctx is None or not hasattr(ctx, "pending_prompt"):
        return False
    try:
        ctx.pending_prompt = prompt
        return True
    except Exception:  # noqa: BLE001 — 永不让斜杠分发崩溃
        return False


def cmd_journal(ctx: Any = None, *args: str) -> int:
    """将"分析我的交易日志 <path>"的 Agent 回合入队。

    带路径时：``/journal trades.csv`` 变为提示词
    ``Analyze my trade journal at trades.csv``，该提示词入队到
    ``ctx.pending_prompt``，由交互式循环在下一个 tick 执行。
    不带路径时，命令打印规范指令，用户可自行粘贴。
    """
    console = _resolve_console()
    path = " ".join(args).strip()
    if not path:
        body = Text()
        body.append("用法: ", style="dim")
        body.append("/journal <csv路径>\n", style="bold")
        body.append("示例: ", style="dim")
        body.append('/journal ~/Downloads/journal.csv\n\n', style="bold")
        body.append("或直接输入提示词: ", style="dim")
        body.append('"analyze my trade journal at <path>"', style="bold")
        console.print(Panel(body, title="/journal", border_style="dim", padding=(1, 2)))
        return 0

    prompt = f"Analyze my trade journal at {path}"
    if _queue_prompt(ctx, prompt):
        console.print(Text(f"→ 运行中: {prompt}", style="dim"))
        return 0
    # 上下文不支持入队时的回退（旧版调用方）。
    console.print(Text(f'输入: "{prompt}"', style="bold"))
    return 0


def cmd_shadow(ctx: Any = None, *args: str) -> int:
    """将 Shadow Account Agent 回合入队。

    ``/shadow`` 打开 / 检查影子账户。``/shadow <path>``
    从该路径的交易日志训练新的影子。两种形式都将规范的
    自然语言提示词入队到 ``ctx.pending_prompt``，使 ReAct
    循环选择正确的工具（``extract_shadow_strategy``、
    ``run_shadow_backtest``、``render_shadow_report``）。
    """
    console = _resolve_console()
    path = " ".join(args).strip()
    if path:
        prompt = f"Train a shadow account from my trade journal at {path}"
    else:
        prompt = "Open the shadow account dashboard and show the latest report"

    if _queue_prompt(ctx, prompt):
        console.print(Text(f"→ 运行中: {prompt}", style="dim"))
        return 0
    console.print(Text(f'输入: "{prompt}"', style="bold"))
    return 0


def cmd_swarm(ctx: Any = None, *args: str) -> int:  # noqa: ARG001
    """分发到旧版 swarm 处理器。"""
    try:
        from cli._legacy import _handle_swarm_command

        _handle_swarm_command(" ".join(args))
        return 0
    except Exception as exc:  # noqa: BLE001
        console = _resolve_console()
        console.print(Text(f"/swarm 失败: {exc}", style="bold red"))
        return 1


def cmd_debug(ctx: Any = None, *args: str) -> int:  # noqa: ARG001
    """切换每次 Agent 回合后打印的调试摘要。

    开启时，交互式循环在每次回合后追加一行暗淡的摘要行，包含
    ``iter``、``tools``、``elapsed`` 和近似的上下文大小估计——
    参见 :mod:`cli.main` 中的 ``_print_debug_summary``。
    关闭时，摘要被抑制。
    """
    console = _resolve_console()
    if ctx is not None and hasattr(ctx, "debug"):
        try:
            ctx.debug = not bool(getattr(ctx, "debug", False))
            state = "开启" if ctx.debug else "关闭"
            console.print(Text(f"调试摘要: {state}", style="bold"))
            if ctx.debug:
                console.print(
                    Text(
                        "每次回合后将打印一行摘要: "
                        "迭代次数、工具计数、耗时、近似上下文 token 数。",
                        style="dim",
                    )
                )
            return 0
        except Exception as exc:  # noqa: BLE001
            console.print(Text(f"/debug 切换失败: {exc}", style="bold red"))
            return 1
    return _coming_soon(
        "debug",
        hint="设置 `VIBE_TRADING_DEBUG=1` 并重启以获取详细日志。",
    )


def cmd_quit(ctx: Any = None, *args: str) -> int:  # noqa: ARG001
    """通过返回特定的退出码来发出退出信号。

    交互式循环将 ``2`` 解释为"用户请求退出"，并执行
    会话持久化 + 最终告别后终止。
    """
    return 2


# --- 模块级分发表 -----------------------------------------

_DISPATCH = {
    "model": cmd_model,
    "clear": cmd_clear,
    "journal": cmd_journal,
    "shadow": cmd_shadow,
    "swarm": cmd_swarm,
    "debug": cmd_debug,
    "quit": cmd_quit,
}


def run(ctx: Any = None, command: str = "model", *args: str) -> int:
    """将 ``run("model")`` / ``run("clear")`` / ... 分发到对应的处理器。"""
    handler = _DISPATCH.get(command)
    if handler is None:
        console = _resolve_console()
        console.print(Text(f"未知的 chat 命令: /{command}", style="bold red"))
        return 1
    return handler(ctx, *args)


__all__ = [
    "run",
    "cmd_model",
    "cmd_clear",
    "cmd_journal",
    "cmd_shadow",
    "cmd_swarm",
    "cmd_debug",
    "cmd_quit",
]
