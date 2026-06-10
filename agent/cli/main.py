"""Vibe-Trading 的交互式 CLI 入口。

职责：

1. 检测 ``~/.vibe-trading/.env`` 是否存在；若缺失，先运行
   引导向导（:mod:`cli.onboard`）。
2. 在交互式入口渲染启动横幅（:mod:`cli.intro`）。
3. 对于交互式入口（无子命令或 ``chat``），驱动基于
   :mod:`cli.input`、:mod:`cli.completer`、
   :mod:`cli.commands.slash_router`、:mod:`cli.components.working_indicator`、
   :mod:`cli.components.tool_event` 和 :mod:`cli.components.hint_bar`
   构建的 REPL。
4. 对于其他子命令，委托给 ``cli._legacy.main``，使 ``serve``、
   ``run``、``mcp``、``sessions``、``swarm`` 等长尾功能
   继续正常工作。

``pyproject.toml`` 中的控制台脚本入口（``vibe-trading = "cli:main"``）
指向 :func:`main`。
"""

from __future__ import annotations

import importlib
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from cli.intro import print_banner
from cli.onboard import run_onboarding
from cli.theme import Theme, get_console


def _register_live_slash_commands() -> None:
    """在共享注册表中展示连接器实时交易斜杠命令。

    可发现性修复（SPEC.md 授权 §4 + §9 审计）：``/connector``、
    ``/halt`` 和 ``/resume`` 是在 REPL 输入路径中拦截的特权
    终止开关 / 运行器表面动作（从不分派给模型），因此它们
    不在斜杠注册表中——意味着 ``/help``、预输入补全器和模糊
    匹配器从不列出它们。我们在此处、此模块的导入时追加它们，
    这在每次交互式启动时运行，*先于*延迟导入的
    ``cli.commands.help`` / ``cli.completer`` 首次读取注册表。
    这两者都读取 ``slash_router.SLASH_COMMANDS``（help）/调用
    ``match_commands``（completer），它们解析连接器模块属性，
    因此此处的单次重新赋值将在所有三个位置展示命令。

    注册表是冻结数据类的元组，因此我们构建新元组而非原地修改。
    注册是幂等的——重新导入（例如在测试中）不会重复行。
    """
    from cli.commands import slash_router

    existing = {cmd.name for cmd in slash_router.SLASH_COMMANDS}
    additions = (
        slash_router.Command(
            "connector", "Trading connector profiles (status / start / halt)", "cli.main"
        ),
        slash_router.Command(
            "halt", "Kill switch — halt ALL live trading now", "cli.main"
        ),
        slash_router.Command(
            "resume", "Clear the kill switch (re-enable live trading)", "cli.main"
        ),
    )
    new = tuple(cmd for cmd in additions if cmd.name not in existing)
    if not new:
        return
    # 在 ``quit`` 之前插入连接器组（惯例的最后一行），使
    # 终止开关与其他安全相关命令放在一起。
    commands = list(slash_router.SLASH_COMMANDS)
    quit_idx = next(
        (i for i, c in enumerate(commands) if c.name == "quit"), len(commands)
    )
    commands[quit_idx:quit_idx] = list(new)
    slash_router.SLASH_COMMANDS = tuple(commands)
    # ``/stop`` 是 ``/halt`` 的终止开关别名（SPEC 授权 §4），使
    # 模糊匹配器 / find_exact 可以解析它。
    if "stop" not in slash_router._ALIASES:
        slash_router._ALIASES = {**slash_router._ALIASES, "stop": "halt"}


_register_live_slash_commands()

_ENV_PATH = Path.home() / ".vibe-trading" / ".env"
# 尽力回退值，仅在探测真正失败时使用（缺少依赖、
# 安装损坏）。数字跟踪实际捆绑数量，使探测失败时
# 仍显示合理的横幅而非"0 loaded"。
_FALLBACK_SKILLS = 77
_FALLBACK_TOOLS = 31
_HISTORY_RETAINED_TURNS = 6  # 馈送给 Agent 循环的先前回合数

# 缓存的横幅统计和会话存储，使 ``/clear`` 和重复斜杠处理
# 不会重新执行重量级的 build_registry() / SessionStore 构建。
_BANNER_STATS_CACHE: Dict[str, Any] = {}
_SESSION_STORE_CACHE: Any = None


# ---------------------------------------------------------------------------
# 统计探测（尽力而为，永不阻塞）
# ---------------------------------------------------------------------------


def _probe_model_name() -> str:
    """返回已配置的 LLM 模型 ID，或占位符。"""
    name = os.environ.get("LANGCHAIN_MODEL_NAME") or os.environ.get("OPENAI_MODEL")
    if name:
        return name
    try:
        text = _ENV_PATH.read_text(encoding="utf-8")
        for line in text.splitlines():
            if line.startswith("LANGCHAIN_MODEL_NAME="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return "unset (use /model to pick one)"


def _probe_tool_count() -> int:
    """统计已注册的工具，不因导入错误阻塞启动。"""
    try:
        from src.tools import build_registry

        return len(build_registry())
    except Exception:  # noqa: BLE001 — never block startup on stats
        return _FALLBACK_TOOLS


def _probe_skill_count() -> int:
    """统计捆绑 + 用户技能，不因导入错误阻塞启动。

    直接读取 ``SkillsLoader.skills``——这是由 :meth:`SkillsLoader._load`
    从捆绑的 ``agent/skills/`` 和 ``~/.vibe-trading/skills/user/``
    填充的权威列表。
    """
    try:
        from src.agent.skills import SkillsLoader

        loader = SkillsLoader()
        return len(loader.skills)
    except Exception:  # noqa: BLE001
        return _FALLBACK_SKILLS


def _probe_session_count() -> int:
    """从 SQLite 存储统计已记录的会话数。"""
    db_path = Path.home() / ".vibe-trading" / "sessions.db"
    if not db_path.exists():
        return 0
    try:
        import sqlite3

        with sqlite3.connect(str(db_path)) as conn:
            row = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()
            return int(row[0]) if row else 0
    except Exception:  # noqa: BLE001
        return 0


def _collect_banner_stats(*, refresh: bool = False) -> Dict[str, Any]:
    """返回四个横幅统计值，最多计算一次。

    交互式启动路径同步运行每个探测（用户已在等待提示符）。
    后续调用方（``/clear`` 重渲染、``/debug`` 摘要）复用缓存值，
    以免每次按键都重新导入工具注册表。

    参数:
        refresh: 为 True 时重新计算并覆盖缓存。

    返回:
        ``{"model": str, "skills": int, "tools": int, "sessions": int}``。
    """
    if _BANNER_STATS_CACHE and not refresh:
        return dict(_BANNER_STATS_CACHE)
    stats: Dict[str, Any] = {
        "model": _probe_model_name(),
        "skills": _probe_skill_count(),
        "tools": _probe_tool_count(),
        "sessions": _probe_session_count(),
    }
    _BANNER_STATS_CACHE.clear()
    _BANNER_STATS_CACHE.update(stats)
    return dict(stats)


# ---------------------------------------------------------------------------
# 路由辅助
# ---------------------------------------------------------------------------


def _is_interactive_invocation(argv: Sequence[str]) -> bool:
    """判断此调用是否应驱动交互式循环。

    交互式入口要求：

    * stdin 和 stdout 都是 TTY（无管道/重定向 I/O）。
    * 无参数，或恰好 ``chat`` 子命令。

    其他情况——标志（``-p``、``--json``、``--help``）、已知子命令
    （``serve``、``run``、``alpha``、``hypothesis`` ...）或未知位置
    参数——都委托给 ``_legacy.main``，让 argparse 分派或产生标准的
    "无法识别的参数"错误。此处路由错误会使用户静默落入聊天，
    这比 argparse 错误更糟糕。

    参数:
        argv: 传给 :func:`main` 的参数列表，*不含* ``sys.argv[0]``。

    返回:
        若调用方应驱动交互式循环则为 ``True``。
    """
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        return False
    if not argv:
        return True
    if argv[0].startswith("-"):
        return False
    return _is_supported_chat_invocation(argv)


def _is_supported_chat_invocation(argv: Sequence[str]) -> bool:
    """对于由交互式入口处理的聊天调用返回 True。"""
    if not argv or argv[0] != "chat":
        return False
    if len(argv) == 1:
        return True
    if len(argv) == 2 and argv[1].startswith("--max-iter="):
        try:
            int(argv[1].split("=", 1)[1])
            return True
        except ValueError:
            return False
    if len(argv) == 3 and argv[1] == "--max-iter":
        try:
            int(argv[2])
            return True
        except ValueError:
            return False
    return False


def _maybe_run_onboarding() -> bool:
    """当 ``.env`` 缺失时运行首次启动向导。

    返回:
        若启动应继续则为 ``True``，若用户干净地取消了向导则为 ``False``。
    """
    if _ENV_PATH.exists():
        return True
    console = get_console()
    written = run_onboarding(console=console)
    if written is None:
        return False
    # 重新加载环境变量，使下游代码获取新的凭据。
    try:
        from dotenv import load_dotenv

        load_dotenv(written, override=True)
    except Exception:  # noqa: BLE001 — legacy will load again later
        pass
    return True


def _show_banner() -> None:
    """使用尽力统计探测打印欢迎横幅。"""
    stats = _collect_banner_stats()
    console = get_console()
    print_banner(console, **stats)
    # 可发现性一行提示（SPEC.md §9 审计）：指向连接器通道
    # 及其 CLI 表面。实时配置文件是可选的且默认只读，
    # 因此这是一个指引，而非启用。
    console.print(
        "  [dim]Live trading (opt-in, read-only by default): "
        "[/dim][bold]/connector[/bold][dim] in chat · "
        "[/dim][bold]vibe-trading connector --help[/bold][dim] · "
        "[/dim][bold]/halt[/bold][dim] = kill switch.[/dim]"
    )
    console.print()


# ---------------------------------------------------------------------------
# 交互式上下文
# ---------------------------------------------------------------------------


@dataclass
class InteractiveContext:
    """传递给斜杠命令处理程序和运行循环的状态包。

    属性:
        session_id: 活动会话 ID（在首次回合时延迟填充）。
        history: 紧凑转录（角色/内容对），反馈给 Agent
            作为后续上下文。
        max_iter: ReAct 迭代上限。
        debug: ``/debug`` 面板当前是否显示。
        last_recap_history_len: 最近一次打印确定性回顾所覆盖的
            历史消息数。
        pending_prompt: 斜杠处理程序（``/journal``、``/shadow``）
            排队的可选提示，循环应作为下一个用户回合执行。
            由 :func:`_interactive_loop` 消费并清空。
        pending_proposal: 本会话中 Agent 最近发出的实时交易
            ``mandate.proposal`` 载荷，等待用户选择或调整回复。
            数字选择在 REPL 输入路径中拦截，并通过提交端点
            直接提交——模型永远看不到选择（SPEC.md 授权 §2）。
            无未决提案时为 ``None``。
    """

    session_id: Optional[str] = None
    history: List[Dict[str, str]] = field(default_factory=list)
    max_iter: int = 50
    debug: bool = False
    last_recap_history_len: int = 0
    pending_prompt: Optional[str] = None
    pending_proposal: Optional[Dict[str, Any]] = None


# ---------------------------------------------------------------------------
# 会话存储集成
# ---------------------------------------------------------------------------


def _session_store() -> Any:
    """返回进程级的 :class:`SessionStore`，根目录为 ``agent/sessions``。

    缓存在模块上，使重复的 ``_append_message`` / ``_new_session``
    调用不会每次回合都重新导入 ``src.session.store``。
    """
    global _SESSION_STORE_CACHE
    if _SESSION_STORE_CACHE is None:
        from cli._legacy import SESSIONS_DIR  # 文件系统路径常量
        from src.session.store import SessionStore

        _SESSION_STORE_CACHE = SessionStore(base_dir=SESSIONS_DIR)
    return _SESSION_STORE_CACHE


def _new_session(prompt_preview: str) -> Optional[str]:
    """创建新的会话记录。返回 ID，失败时返回 None。

    双写到文件系统 :class:`SessionStore`（``agent/sessions/`` 下的
    规范 JSONL 日志）*和* SQLite FTS5 搜索索引
    （``~/.vibe-trading/sessions.db``），使通过
    :class:`SessionSearchIndex` 的跨会话搜索能找到从交互式
    循环记录的回合。与 :class:`SessionService` 中的模式匹配。
    """
    title = prompt_preview[:60] or "untitled"
    try:
        from src.session.models import Session, SessionStatus

        store = _session_store()
        session = Session(
            title=title,
            status=SessionStatus.ACTIVE,
        )
        store.create_session(session)
    except Exception:  # noqa: BLE001 — never block the turn on persistence
        return None

    # 在 SQLite 中索引以支持 FTS5 跨会话搜索。尽力而为——若搜索
    # 索引不可用，永不阻塞回合。
    try:
        from src.session.search import get_shared_index

        get_shared_index().index_session(session.session_id, title)
    except Exception:  # noqa: BLE001
        pass
    return session.session_id


def _append_message(session_id: str, role: str, content: str) -> None:
    """向会话 JSONL 日志 + FTS5 索引追加单条消息。

    双写：

    * 规范：通过文件系统 :class:`SessionStore` 将 :class:`Message`
      追加到 ``messages.jsonl``。``_maybe_resume_last_session``
      和旧版 ``sessions`` CLI 都从这里读取。
    * 搜索索引：将同一行插入 SQLite FTS5 索引，使
      ``SessionSearchTool`` 能找到它。CLAUDE.md 承诺的
      跨会话全文搜索所必需。

    参数:
        session_id: 活动会话 ID。为空时跳过。
        role: ``"user"`` / ``"assistant"`` / ``"tool"``。
        content: 消息文本。空/空白字符串被跳过。
    """
    if not session_id or not content:
        return
    try:
        from src.session.models import Message

        store = _session_store()
        store.append_message(
            Message(session_id=session_id, role=role, content=content)
        )
    except Exception:  # noqa: BLE001 — persistence is best-effort
        pass

    # FTS5 跨会话搜索。独立的 try/except，使成功的 JSONL 写入
    # 不会因搜索索引失败而重试。
    try:
        from src.session.search import get_shared_index

        get_shared_index().index_message(session_id, role, content)
    except Exception:  # noqa: BLE001
        pass


def _maybe_resume_last_session(console: Any) -> Optional[Dict[str, Any]]:
    """提示恢复最近的会话（若存在）。

    返回:
        用户选择恢复时返回字典
        ``{"session_id": str, "history": list[dict], "title": str}``，
        否则返回 ``None``（新会话）。
    """
    try:
        store = _session_store()
        sessions = store.list_sessions(limit=1)
    except Exception:  # noqa: BLE001
        return None
    if not sessions:
        return None

    last = sessions[0]
    title = last.title or "(untitled)"
    console.print()
    console.print(
        f"[dim]Resume last session ({title})? (r)esume / (n)ew (default: new)[/dim]"
    )
    try:
        choice = input("> ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return None
    if choice not in {"r", "resume", "y", "yes"}:
        return None

    try:
        messages = store.get_messages(last.session_id, limit=_HISTORY_RETAINED_TURNS * 2)
    except Exception:  # noqa: BLE001
        messages = []
    history = [
        {"role": m.role, "content": m.content}
        for m in messages
        if m.role in {"user", "assistant"} and m.content.strip()
    ]
    return {
        "session_id": last.session_id,
        "history": history[-_HISTORY_RETAINED_TURNS:],
        "title": title,
    }


# ---------------------------------------------------------------------------
# 异步预检
# ---------------------------------------------------------------------------


def _start_preflight_async() -> threading.Thread:
    """在守护线程中运行 ``src.preflight.run_preflight``。

    欢迎横幅在此运行时已绘制完毕，因此用户立即看到有用的内容，
    同时凭据/网络探测在后台进行。我们吞掉异常，因为旧版路径
    在任何 Agent 调用前会再次运行预检——此预热是机会性的。
    审计项 11。
    """
    def _worker() -> None:
        try:
            from src.preflight import run_preflight

            run_preflight(get_console())
        except Exception:  # noqa: BLE001
            pass

    thread = threading.Thread(target=_worker, daemon=True, name="vibe-preflight")
    thread.start()
    return thread


# ---------------------------------------------------------------------------
# 斜杠分派
# ---------------------------------------------------------------------------


# 通过 ``run(ctx, name, *args)`` 扇出到多个命令的模块路径。
_MULTI_COMMAND_MODULES = frozenset({
    "cli.commands.chat",
    "cli.commands.show",
    "cli.commands.session",
})


def _suggest_commands(unknown: str) -> List[str]:
    """为 ``unknown`` 返回最多三个"你是不是想输入"建议。

    使用 :func:`difflib.get_close_matches`（基于编辑距离）作为
    主信号，使单字符拼写错误如 ``/historu`` → ``/history``
    或 ``/jurnal`` → ``/journal`` 被捕获——``slash_router.match_commands``
    中的子序列评分器对换位排名较差，此处仅作为填充剩余
    空位的回退。

    参数:
        unknown: 裸命令令牌（无前导 ``/``）。

    返回:
        去重的命令名称，编辑距离建议优先，最多三个条目。
    """
    import difflib

    from cli.commands.slash_router import SLASH_COMMANDS, match_commands

    all_names = [cmd.name for cmd in SLASH_COMMANDS]
    primary = difflib.get_close_matches(unknown, all_names, n=3, cutoff=0.6)

    # 从子序列评分器填充剩余空位，使极短的拼写错误
    # （``/hi`` → ``/history``）在 difflib 未找到足够接近的
    # 匹配时仍能显示。
    suggestions: list[str] = list(primary)
    if len(suggestions) < 3:
        for cmd in match_commands("/" + unknown):
            if cmd.name not in suggestions:
                suggestions.append(cmd.name)
                if len(suggestions) >= 3:
                    break
    return suggestions[:3]


def _dispatch_slash(line: str, ctx: InteractiveContext) -> int:
    """将斜杠命令行路由到其处理程序。

    返回:
        处理程序的退出码。``2`` 是惯例的"用户请求退出"哨兵
        （参见 ``cmd_quit``）。其他任何值视为继续循环。
    """
    from cli.commands.slash_router import find_exact

    console = get_console()
    stripped = line.lstrip().lstrip("/")
    parts = stripped.split()
    if not parts:
        console.print("[dim]Type /help to see available commands.[/dim]")
        return 0
    name, *args = parts
    cmd = find_exact(name)
    if cmd is None:
        # 使用编辑距离建议（difflib），使单字符拼写错误
        # 显示正确命令——``slash_router.match_commands`` 中的
        # 子序列评分器不处理换位。
        suggestions = _suggest_commands(name)
        console.print(f"[bold red]Unknown command:[/] /{name}")
        if suggestions:
            preview = ", ".join(f"/{s}" for s in suggestions)
            console.print(f"[dim]Did you mean: {preview}?[/dim]")
        console.print("[dim]Type /help to see available commands.[/dim]")
        return 0

    try:
        module = importlib.import_module(cmd.handler_module)
    except ImportError as exc:
        console.print(
            f"[bold red]Failed to load /{cmd.name} handler ({exc})[/bold red]"
        )
        return 0

    try:
        if cmd.handler_module in _MULTI_COMMAND_MODULES:
            return int(module.run(ctx, cmd.name, *args))
        return int(module.run(ctx, *args))
    except SystemExit as exc:
        # 将规范的"用户退出"代码（0 / 2 / None）视为
        # 循环中断；其他是真正的处理程序失败，应保持
        # REPL 活跃以便用户恢复。
        code = exc.code
        if code in (None, 0, 2):
            return 2
        console.print(f"[bold red]/{cmd.name} exited with code {code}[/]")
        return 0
    except Exception as exc:  # noqa: BLE001 — never let a handler kill the loop
        console.print(f"[bold red]/{cmd.name} raised {type(exc).__name__}: {exc}[/]")
        return 0


# ---------------------------------------------------------------------------
# 交互式循环
# ---------------------------------------------------------------------------


def _summarise_tool_result(tool: str, status: str, preview: str) -> str:
    """工具事件完成后渲染的短后缀。"""
    if status != "ok":
        return preview[:48].replace("\n", " ")
    # 委托给旧版预览辅助，它已了解回测夏普率 / 影子 ID 等。
    try:
        from cli._legacy import _format_tool_result_preview, _strip_rich_tags

        return _strip_rich_tags(_format_tool_result_preview(tool, status, preview))[:48]
    except Exception:  # noqa: BLE001
        return ""


def _print_debug_summary(
    console: Any,
    result: Dict[str, Any],
    elapsed: float,
    ctx: InteractiveContext,
) -> None:
    """在回合后渲染一行 ``[debug]`` 摘要。

    从 ``result`` 读取迭代次数（由 :class:`src.agent.loop.AgentLoop`
    填充），当存在 ``react_trace`` 时统计工具事件，并从
    ``ctx.history`` 近似估算回合后上下文大小。尽力而为——
    任何缺失字段回退到 ``?``，使摘要仍能打印。
    """
    iterations = result.get("iterations", "?")
    trace = result.get("react_trace") or []
    if isinstance(trace, list):
        tools = sum(
            1
            for entry in trace
            if isinstance(entry, dict) and entry.get("type") == "tool_result"
        )
    else:
        tools = "?"
    history_chars = sum(len(m.get("content", "")) for m in ctx.history)
    # 粗略字符到令牌比（与循环的估算器匹配）。
    approx_tokens = history_chars // 4
    console.print(
        f"[dim][debug] iter={iterations} tools={tools} "
        f"elapsed={elapsed:.1f}s ctx≈{approx_tokens}tok ({history_chars}ch)[/dim]"
    )


def _run_one_turn(user_input: str, ctx: InteractiveContext) -> None:
    """使用 Rich 仪表板执行单个 Agent 回合。

    通过 :func:`cli._legacy._run_agent` 路由，使所有工具回调、
    持久化内存和 ReAct 引擎保持不变——我们仅替换 Rich 仪表板
    并将回合持久化到 ``SessionStore``。
    """
    from cli._legacy import _RunDashboard, _run_agent
    from rich.live import Live

    console = get_console()

    if ctx.session_id is None:
        ctx.session_id = _new_session(user_input)
    _append_message(ctx.session_id or "", "user", user_input)

    start = time.perf_counter()
    dashboard = _RunDashboard(user_input, ctx.max_iter)
    # 捕获本回合最新发出的实时交易授权提案，使
    # REPL 可以在模型之前拦截用户的选择（SPEC.md 授权 §2）。
    captured_proposal: Dict[str, Any] = {}

    def _capture_proposal(payload: Dict[str, Any]) -> None:
        captured_proposal.clear()
        captured_proposal.update(payload)

    # ``transient=False`` — 运行完成后保持最终时间线可见。
    # 审计项 4。
    try:
        with Live(
            dashboard.render(),
            console=console,
            refresh_per_second=6,
            transient=False,
        ) as live:
            dashboard.live = live
            result = _run_agent(
                user_input,
                history=ctx.history[-_HISTORY_RETAINED_TURNS:],
                max_iter=ctx.max_iter,
                dashboard=dashboard,
                session_id=ctx.session_id or "",
                proposal_sink=_capture_proposal,
            )
            dashboard.finish(result, time.perf_counter() - start)
    except (KeyboardInterrupt, BrokenPipeError):
        dashboard.close()
        # BrokenPipe：调用方执行了 ``vibe-trading chat | head``，下游
        # 管道在渲染中途关闭。打印本身可能在已关闭的 fd 上失败，
        # 因此也防御性地吞掉。
        try:
            console.print("\n[yellow]Interrupted[/yellow]")
        except (BrokenPipeError, OSError):
            pass
        return

    elapsed = time.perf_counter() - start
    _print_interactive_result(console, result, elapsed)

    # 在 Live 仪表板关闭后渲染授权提案，使编号选择块
    # 不会被实时区域覆盖，并武装 REPL 以拦截下一个回复
    # （SPEC.md 授权 §2）。
    if captured_proposal:
        ctx.pending_proposal = dict(captured_proposal)
        _render_mandate_proposal(console, ctx.pending_proposal)

    ctx.history.append({"role": "user", "content": user_input})
    answer = (result.get("content") or "").strip()
    if answer:
        ctx.history.append({"role": "assistant", "content": answer})
        _append_message(ctx.session_id or "", "assistant", answer)

    if ctx.debug:
        _print_debug_summary(console, result, elapsed, ctx)


def _print_interactive_result(console: Any, result: Dict[str, Any], elapsed: float) -> None:
    """在轨道后打印助手答案，不带框式运行面板。"""

    from cli.ui.transcript import render_answer, render_elapsed_status

    content = (result.get("content") or "").strip()
    if content:
        console.print(render_answer(content))
        console.print()
    console.print(render_elapsed_status(elapsed))
    run_id = result.get("run_id")
    if run_id:
        console.print(f"[dim]/show {run_id} · {elapsed:.1f}s[/dim]")


def _print_recap_if_needed(console: Any, ctx: InteractiveContext) -> None:
    """每个完成的回合打印一次暗淡回顾。"""

    if len(ctx.history) <= ctx.last_recap_history_len:
        return
    from cli.ui.transcript import render_recap

    recap = render_recap(ctx.history)
    if recap is not None:
        console.print()
        console.print(recap)
    ctx.last_recap_history_len = len(ctx.history)


def _print_input_hint(console: Any, hint: str) -> None:
    """以暗淡样式渲染底部提示栏。"""
    from cli.components.hint_bar import render_hint_bar

    console.print(render_hint_bar(left=hint, right="Ctrl+D · /quit to exit"))


# ---------------------------------------------------------------------------
# 实时交易通道 — REPL 拦截（SPEC.md 授权 §2, §4）
#
# 两个特权表面动作在 REPL 输入路径中、Agent 循环进入之前被拦截，
# 因此两者都不依赖于模型配合：
#
#   1. 终止开关——单独的"停"/"stop"/"kill"回合，或 /halt /stop 斜杠
#      命令，直接触发 HALT 哨兵。模型永远看不到它们。
#   2. 授权选择——当 `mandate.proposal` 未决时，单独的数字
#      回复（"1"/"2"/"3"）是 COMMIT：直接调用提交端点，
#      模型永远看不到选择。"按 2，但…"-风格的调整回复
#      重新路由到 Agent（PROPOSE 重渲染），不提交。
# ---------------------------------------------------------------------------

#: 单独输入时触发终止开关的裸回合（不区分大小写）。
_HALT_WORDS = frozenset({"停", "停止", "stop", "kill", "halt", "停手"})

_DEFAULT_LIVE_BROKER = "robinhood"


def _is_halt_turn(text: str) -> bool:
    """若 ``text`` 是裸终止开关回合则返回 True。

    匹配整个内容（修剪后、去除尾标点、小写化）为
    :data:`_HALT_WORDS` 之一的回合。仅*提及*"stop"的
    较长句子不是终止回合——它正常路由到 Agent。

    参数:
        text: 原始用户输入行（已去除两端空格）。

    返回:
        若回合应触发终止开关则为 ``True``。
    """
    token = text.strip().strip(".!。！ ").lower()
    return token in _HALT_WORDS


def _trip_halt_from_repl(console: Any, *, reason: str) -> None:
    """从 REPL 触发全局终止开关并打印通知。

    这是裸"停"/"stop"回合和 ``/halt`` / ``/stop`` 斜杠命令
    背后的表面动作。通过 :func:`src.live.halt.trip_halt` 写入
    HALT 哨兵——独立于 Agent 循环，因此即使在流式传输中
    也能工作。

    参数:
        console: Rich 控制台，用于确认通知。
        reason: 记录在哨兵中的人类可读原因。
    """
    try:
        from src.live.halt import trip_halt

        path = trip_halt(by="cli", reason=reason)
    except Exception as exc:  # noqa: BLE001 — never let a halt failure kill the loop
        console.print(f"[bold red]Failed to trip kill switch:[/bold red] {exc}")
        return
    console.print(
        "[bold red]Live trading halted[/bold red] — all live order tools are now "
        "disabled until you run [bold]/resume[/bold] or [bold]vibe-trading connector resume[/bold]."
    )
    console.print(f"[dim]HALT sentinel: {path}[/dim]")


def _clear_halt_from_repl(console: Any) -> None:
    """从 REPL 清除全局终止开关（``/resume``）。

    清除终止是特权表面动作——显式重新启用，从不由 Agent 工具
    执行（SPEC.md 授权 §4）。在输入路径中拦截，因此模型永远
    不执行此操作。镜像 ``vibe-trading connector resume``，
    无 broker（全局范围）。

    参数:
        console: Rich 控制台，用于确认通知。
    """
    try:
        from src.live.halt import clear_halt

        cleared = clear_halt()
    except Exception as exc:  # noqa: BLE001 — never let a resume failure kill the loop
        console.print(f"[bold red]Failed to clear kill switch:[/bold red] {exc}")
        return
    if cleared:
        console.print(
            "[green]Live trading re-enabled[/green] — the global kill switch is cleared."
        )
    else:
        console.print("[dim]No active global halt to clear.[/dim]")


def _run_connector_command_from_repl(console: Any, args: list[str]) -> None:
    """从 REPL 通过分派器运行 ``/connector ...`` 子命令。

    ``/connector`` 是 ``vibe-trading connector`` 子命令组
    （SPEC.md §9 决策 1）的轻量 REPL 内桥接：``/connector status``、
    ``/connector start``、``/connector stop``、``/connector halt`` 等。
    它通过与非交互式 CLI 相同的 argparse 表面解析参数，并分派
    到相同的特权处理程序——其中没有一个是 Agent 工具。
    裸 ``/connector`` 默认为 ``status``，使最常见的读取操作
    只需一次按键。

    参数:
        console: Rich 控制台，用于错误消息。
        args: ``/connector`` 之后的令牌（如 ``["status", "robinhood-live-mcp"]``）。
    """
    from cli._legacy import _build_parser, _dispatch_connector

    argv = ["connector", *(args or ["status"])]
    parser = _build_parser()
    try:
        parsed = parser.parse_args(argv)
    except SystemExit:
        # argparse 已将用法打印到 stderr；保持 REPL 活跃。
        console.print("[dim]Usage: /connector [list|status|start|stop|halt|resume|revoke][/dim]")
        return
    try:
        _dispatch_connector(parsed)
    except Exception as exc:  # noqa: BLE001 — never let a connector command kill the loop
        console.print(f"[bold red]/connector failed:[/bold red] {exc}")


def _is_numeric_pick(text: str) -> Optional[int]:
    """若 ``text`` 是裸数字选择则返回选中的序号，否则返回 None。

    只有*恰好*是正整数的回合（如 ``"2"``）才算作选择。
    带有额外词语的（"按 2 但每日笔数提到 10"）是调整回复，
    不是选择，必须路由回 PROPOSE。

    参数:
        text: 原始用户输入行。

    返回:
        1 基序号，或 ``None``（当 ``text`` 不是裸选择时）。
    """
    token = text.strip().strip(".。 ")
    if token.isdigit():
        value = int(token)
        if value >= 1:
            return value
    return None


def _render_mandate_proposal(console: Any, proposal: Dict[str, Any]) -> None:
    """打印编号的授权提案选择块（SPEC.md 授权 §2）。

    将 Agent 的候选授权配置文件渲染为带有具体限制的编号列表，
    加上资金说明和终止开关说明。用户回复裸数字以提交，
    或回复调整语句以重新提案。

    参数:
        console: Rich 控制台。
        proposal: ``mandate.proposal`` 事件载荷。
    """
    intent = proposal.get("intent_normalized") or "live trading"
    account = proposal.get("account") or {}
    acct_type = account.get("type")
    acct_suffix = f" ({acct_type} account)" if acct_type else ""
    profiles = proposal.get("profiles") or []

    console.print()
    if proposal.get("reauth_for"):
        console.print(
            f'[bold]AI proposes widening your mandate for "{intent}"{acct_suffix}:[/bold]'
        )
    else:
        console.print(
            f'[bold]AI proposes {len(profiles)} mandate(s) for "{intent}"{acct_suffix}:[/bold]'
        )
    console.print()

    for profile in profiles:
        ordinal = profile.get("ordinal", "?")
        label = profile.get("label", "")
        universe = profile.get("universe")
        if isinstance(universe, (list, tuple)):
            universe = "/".join(str(s) for s in universe)
        bits = []
        if universe:
            bits.append(f"univ: {universe}")
        if profile.get("max_order_usd") is not None:
            bits.append(f"≤${profile['max_order_usd']}/order")
        if profile.get("daily_trade_cap") is not None:
            bits.append(f"{profile['daily_trade_cap']} trades/day")
        leverage = profile.get("leverage")
        if leverage in (None, "none", "None", 1, 1.0):
            bits.append("no leverage")
        elif leverage is not None:
            bits.append(f"leverage {leverage}")
        line = "  · ".join(bits)
        console.print(f"  [bold cyan][{ordinal}][/bold cyan] {label}  {line}")
        notes = profile.get("notes")
        if notes:
            console.print(f"      [dim]{notes}[/dim]")

    console.print()
    funding_note = proposal.get("funding_note") or (
        "Funding is set by YOU in the broker; the agent cannot move money."
    )
    halt_note = proposal.get("halt_note") or '随时一句 "停" = kill switch, halts everything.'
    console.print(f"  [dim]{funding_note}[/dim]")
    console.print(f"  [dim]{halt_note}[/dim]")
    console.print(
        '  [bold]Pick a number to commit, or say "按 2 但每日笔数提到 10" to adjust.[/bold]'
    )
    console.print()


def _commit_mandate(proposal: Dict[str, Any], selected_ordinal: int) -> Dict[str, Any]:
    """通过表面提交端点提交授权选择。

    这是激活授权的单一特权写入。选择是表面动作——它直接
    发送到 ``POST /mandate/commit``（由提交端点包拥有），
    永不馈送给模型。此处设置 ``consent_ack``，因为用户的
    按键*就是*肯定性授权。

    端点基础 URL 从 ``VIBE_TRADING_API_URL`` 读取（回退到
    ``http://127.0.0.1:8000``）；不接受来自提案载荷的
    按请求覆盖，使模型无法重定向提交。

    参数:
        proposal: 未决的 ``mandate.proposal`` 载荷（通过 ``proposal_id``
            将提交绑定到精确渲染的选项）。
        selected_ordinal: 用户选择的 1 基配置文件。

    返回:
        解码后的提交响应（成功时为 ``mandate_id`` / ``consent_record_id``），
        或失败时的 ``{"status": "error", ...}`` 信封。
    """
    import httpx

    base = os.environ.get("VIBE_TRADING_API_URL", "http://127.0.0.1:8000").rstrip("/")
    body = {
        "proposal_id": proposal.get("proposal_id"),
        "selected_ordinal": selected_ordinal,
        "adjustments": None,
        "session_id": proposal.get("session_id"),
        "consent_ack": True,
    }
    try:
        response = httpx.post(f"{base}/mandate/commit", json=body, timeout=30.0)
        response.raise_for_status()
        return response.json()
    except Exception as exc:  # noqa: BLE001 — surface a clean error to the user
        return {"status": "error", "error": str(exc)}


def _handle_proposal_reply(text: str, ctx: InteractiveContext) -> bool:
    """当授权提案未决时拦截回复。

    仅在 ``ctx.pending_proposal`` 已设置时调用。裸数字选择是
    COMMIT（直接调用端点，模型永远看不到）；任何其他回复是
    ADJUST，路由回 Agent 以获取新提案。

    参数:
        text: 原始用户输入行。
        ctx: 交互式上下文（成功选择时清除提案）。

    返回:
        若回复是数字选择且已在此处理则为 ``True``（调用方
        不得将其路由到 Agent）。调整回复返回 ``False``，
        调用方正常路由到 Agent（保持提案未决直到新提案
        替换它）。
    """
    console = get_console()
    ordinal = _is_numeric_pick(text)
    if ordinal is None:
        # 调整路径——通过 PROPOSE 重新渲染。保持提案未决；
        # Agent 将发出新提案覆盖它。
        return False

    proposal = ctx.pending_proposal or {}
    profiles = proposal.get("profiles") or []
    valid_ordinals = {p.get("ordinal") for p in profiles}
    if valid_ordinals and ordinal not in valid_ordinals:
        console.print(
            f"[yellow]No option [{ordinal}] in this proposal.[/yellow] "
            f"Pick one of: {', '.join(str(o) for o in sorted(o for o in valid_ordinals if o is not None))}, "
            "or type an adjust sentence."
        )
        return True

    console.print(f"[dim]Committing mandate option [{ordinal}]…[/dim]")
    result = _commit_mandate(proposal, ordinal)
    if result.get("status") == "error":
        console.print(f"[red]Commit failed:[/red] {result.get('error')}")
        console.print("[dim]The proposal is still open — pick again once the issue is resolved.[/dim]")
        return True

    # 成功——清除提案，使后续回合正常路由。
    ctx.pending_proposal = None
    mandate_id = result.get("mandate_id") or "?"
    console.print(f"[green]Mandate {mandate_id} active.[/green]")
    return True


def _interactive_loop(max_iter: int) -> int:
    """驱动新的交互式 REPL。

    返回:
        进程退出码（干净退出时始终为 ``0``）。
    """
    console = get_console()

    # 保持首帧提示符不受竞争。预检渲染器写入 stdout，
    # 因此在此处运行会在冷启动时与 prompt_toolkit 竞争，
    # 可能使提示符仅在用户按 Enter 后才出现。

    ctx = InteractiveContext(max_iter=max_iter)

    # 提供恢复最近会话的选项。审计项 8。
    resume = _maybe_resume_last_session(console)
    if resume is not None:
        ctx.session_id = resume["session_id"]
        ctx.history = list(resume["history"])
        console.print(
            f"[dim]Resumed session: {resume['title']} ({len(ctx.history)} prior turns)[/dim]"
        )

    # 构建一次提示会话，使历史 + 补全器持久化。
    try:
        from cli.input import ctrl_c_within_window, get_user_input, make_session
    except Exception as exc:  # noqa: BLE001 — fall back gracefully if prompt_toolkit broken
        console.print(f"[red]Failed to initialise input layer: {exc}[/red]")
        console.print("[dim]Falling back to legacy interactive loop.[/dim]")
        from cli._legacy import cmd_interactive

        try:
            cmd_interactive(max_iter)
        except Exception:  # noqa: BLE001
            return 1
        return 0

    session = make_session()

    while True:
        _print_recap_if_needed(console, ctx)
        try:
            user_input = get_user_input(session=session)
        except KeyboardInterrupt:
            # 不应到达此处——按键绑定改为抛出 EOFError。
            continue
        except EOFError:
            # 两种解释：Ctrl+D（始终退出），或在空行上
            # Ctrl+C（显示提示，第二次按下退出）。
            #
            # ``ctrl_c_within_window`` 读取按键绑定缓存的按下时刻
            # 决定：True 当且仅当*前一次* Ctrl+C 按下与*本次*
            # 的间隔 < 2 秒。首次按下 → False（无前次按下）→
            # 打印提示并继续。窗口内的第二次按下 → True → 中断。
            if ctrl_c_within_window(session, window_sec=2.0):
                break
            console.print(
                "[dim]Press Ctrl+C again within 2s, Ctrl+D, or type /quit to exit[/dim]"
            )
            continue

        text = user_input.strip()
        if not text:
            continue

        # 终止开关——在 Agent 循环之前拦截裸"停"/"stop"/"kill"回合，
        # 使其即使在回合流式传输中也能触发，且永远不依赖于
        # 模型配合（SPEC.md 授权 §4）。
        if _is_halt_turn(text):
            _trip_halt_from_repl(console, reason=f"repl turn: {text}")
            ctx.pending_proposal = None
            continue

        # 授权选择——当提案未决时，裸数字回复是
        # 在此处理的 COMMIT（模型永远看不到）。调整回复
        # 穿透到 Agent 以获取新提案（SPEC.md 授权 §2）。
        if ctx.pending_proposal is not None and not text.startswith("/"):
            if _handle_proposal_reply(text, ctx):
                continue

        # 斜杠命令路径。
        if text.startswith("/"):
            # /halt /stop /resume /connector 是在输入路径中处理的
            # 特权实时交易表面动作，从不分派给模型
            # （SPEC.md 授权 §4 / §9 决策 1）。
            slash_tokens = text.lstrip("/").split()
            slash_name = slash_tokens[0].lower() if slash_tokens else ""
            if slash_name in {"halt", "stop"}:
                _trip_halt_from_repl(console, reason=f"/{slash_name}")
                ctx.pending_proposal = None
                continue
            if slash_name == "resume":
                _clear_halt_from_repl(console)
                continue
            if slash_name == "connector":
                _run_connector_command_from_repl(console, slash_tokens[1:])
                continue
            rc = _dispatch_slash(text, ctx)
            if rc == 2:
                break
            # 处理程序可能排队一个 Agent 提示（``/journal <path>``、
            # ``/shadow ...``）。在此排空，使斜杠命令变成真正的
            # 回合，无需通过 stdin 往返。
            queued = ctx.pending_prompt
            if queued:
                ctx.pending_prompt = None
                _run_one_turn(queued, ctx)
            continue

        # 自然语言路径——驱动 Agent。
        _run_one_turn(text, ctx)

    console.print("[dim]Goodbye[/dim]")
    return 0


# ---------------------------------------------------------------------------
# 公共入口点
# ---------------------------------------------------------------------------


def main(argv: Optional[list[str]] = None) -> int:
    """CLI 入口点，返回进程退出码。

    行为:

    * 交互式入口（无子命令，或 ``chat`` + TTY）：显示横幅，
      若需要则运行引导向导，然后进入由 ``cli/input.py``、
      ``cli/completer.py`` 和 ``cli/commands/*`` 驱动的
      交互式循环。
    * 非交互式入口（``serve``、``run -p ...``、``mcp``、
      ``swarm``、管道 stdin 等）：传递给 ``cli._legacy.main``，
      使每个现有子命令继续正常工作。

    参数:
        argv: 可选参数列表（默认为 ``sys.argv[1:]``）。

    返回:
        进程退出码。
    """
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    interactive = _is_interactive_invocation(raw_argv)

    if interactive:
        if not _maybe_run_onboarding():
            return 0
        _show_banner()
        # 去除可选的 ``chat`` 令牌 + 任何 ``--max-iter`` 标志，
        # 使新循环可以直接读取而无需重新解析 argv。
        max_iter = _extract_max_iter(raw_argv, default=50)
        return _interactive_loop(max_iter)

    # 将其他所有路径委托给旧版分派器。
    try:
        from cli import _legacy
    except ImportError as exc:  # pragma: no cover — packaging error
        get_console().print(
            f"  Internal error: cannot import cli._legacy ({exc}).",
            style=Theme.danger,
        )
        return 2

    return int(_legacy.main(raw_argv))


def _extract_max_iter(argv: Sequence[str], *, default: int) -> int:
    """从 ``argv`` 中提取 ``--max-iter <N>``（或 ``--max-iter=N``）。

    旧版 argparse 设置在顶层和 ``chat --max-iter`` 两处都接受
    ``--max-iter``。我们只需要整数；``chat`` 的存在/缺失
    已在上游确定。
    """
    it = iter(range(len(argv)))
    for i in it:
        token = argv[i]
        if token == "--max-iter" and i + 1 < len(argv):
            try:
                return int(argv[i + 1])
            except ValueError:
                return default
        if token.startswith("--max-iter="):
            try:
                return int(token.split("=", 1)[1])
            except ValueError:
                return default
    return default


def _entrypoint() -> None:
    """薄包装器，使控制台脚本和 ``python -m cli.main`` 一致。"""
    sys.exit(main())


# ---------------------------------------------------------------------------
# 可选 typer 集成（仅用于 ``python -m cli.main --help``）
# ---------------------------------------------------------------------------


def _build_typer_app():  # type: ignore[no-untyped-def]
    """构建镜像旧版表面的 typer 应用。仅尽力而为。"""
    try:
        import typer
    except ImportError:
        return None

    app = typer.Typer(
        add_completion=False,
        no_args_is_help=False,
        help="Vibe-Trading — natural-language finance research agent.",
        rich_markup_mode=None,
    )

    @app.callback(invoke_without_command=True)
    def _default(ctx: typer.Context) -> None:  # noqa: ANN001
        if ctx.invoked_subcommand is None:
            sys.exit(main(ctx.args))

    @app.command("chat", help="Start the interactive ReAct chat loop.")
    def _chat(
        max_iter: int = typer.Option(50, "--max-iter", help="Maximum ReAct iterations."),
    ) -> None:
        sys.exit(main(["chat", "--max-iter", str(max_iter)]))

    @app.command("serve", help="Start the FastAPI server.")
    def _serve(
        host: str = typer.Option("0.0.0.0", "--host"),
        port: int = typer.Option(8000, "--port"),
        dev: bool = typer.Option(False, "--dev", help="Also boot the Vite dev server."),
    ) -> None:
        forwarded = ["serve", "--host", host, "--port", str(port)]
        if dev:
            forwarded.append("--dev")
        sys.exit(main(forwarded))

    @app.command("list", help="List recent runs.")
    def _list(limit: int = typer.Option(20, "--limit")) -> None:
        sys.exit(main(["list", "--limit", str(limit)]))

    @app.command("show", help="Show a recorded run by id.")
    def _show(run_id: str = typer.Argument(...)) -> None:
        sys.exit(main(["show", run_id]))

    @app.command("init", help="Re-run the interactive setup wizard.")
    def _init() -> None:
        run_onboarding(console=get_console())

    return app


# ``python -m cli.main`` 支持——若可用则使用 typer 帮助，否则使用 main()。
if __name__ == "__main__":
    typer_app = _build_typer_app()
    if typer_app is not None:
        typer_app()
    else:
        _entrypoint()


__all__ = ["main", "InteractiveContext"]
