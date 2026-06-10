"""交互式 CLI 的流式渲染器 + 思考加载动画。

单 Agent 模式（Parcel α 演示的唯一模式）：一个短生命周期的
``Rich.Live``（``transient=True``）在模型思考时驱动加载动画；
工具事件和最终答案以*静态*打印方式发出，使其在实时区域
擦除后仍保留在屏幕上。这避免了困扰 Vibe-Trading 早期基于
Live 仪表板的"幽灵重绘"Bug（nanobot 教训，设计提案 §3.5）。

Swarm 模式是存根：调用方应回退到 ``cli/_legacy.py`` 中的
旧版 Rich Live 仪表板。完整的多 Agent 网格在 Parcel β 中实现。

工具事件使用 dexter 风格的 ``⏺ Tool Name (args)  duration · summary``
格式。工具名称自动首字母大写，带有一个小型缩写白名单。
"""

from __future__ import annotations

import re
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterator, Optional

from rich.console import Console
from rich.live import Live
from rich.text import Text

from cli.theme import Theme, get_console
from cli.utils.format import format_duration
from cli.utils.thinking_verbs import pick_thinking_verb

_PREFIX_RE = re.compile(r"^(get|run|do|fetch|load|build|compute|calc(?:ulate)?)_")

# 规范缩写，应渲染为大写而非首字母大写。
# 使用白名单（而非"len <= 3"启发式），使 "web" 等常见词保持 "Web"。
_ACRONYMS: frozenset[str] = frozenset({
    "api", "url", "csv", "json", "yaml", "sql", "tsv", "pdf",
    "ai", "ml", "dcf", "fcf", "roe", "roi", "pe", "pb", "iv",
    "btc", "eth", "usd", "cny", "id",
})


def beautify_tool_name(raw: str) -> str:
    """``get_market_data`` → ``Market Data``。白名单中的缩写大写。"""
    if not raw:
        return raw
    parts = _PREFIX_RE.sub("", raw).split("_")
    out: list[str] = []
    for part in parts:
        if not part:
            continue
        out.append(part.upper() if part.lower() in _ACRONYMS else part.capitalize())
    return " ".join(out) if out else raw


def summarize_args(args: dict | str | None, *, max_len: int = 60) -> str:
    """紧凑的单行预览。优先显示 query/symbol/url；截断过长内容。"""
    if not args:
        return ""
    if isinstance(args, str):
        return _truncate(args, max_len)
    if not isinstance(args, dict):
        return _truncate(str(args), max_len)
    for priority_key in ("query", "prompt", "url", "symbol", "ticker", "code"):
        if priority_key in args and args[priority_key]:
            return f'"{_truncate(str(args[priority_key]), max_len - 2)}"'
    pieces: list[str] = []
    used = 0
    for k, v in args.items():
        token = f"{k}={_truncate(str(v), 20)}"
        if used + len(token) + 2 > max_len:
            pieces.append("…"); break
        pieces.append(token); used += len(token) + 2
    return ", ".join(pieces)


def _truncate(value: str, max_len: int) -> str:
    if len(value) <= max_len:
        return value
    if max_len <= 1:
        return "…"
    return value[: max_len - 1] + "…"


# ---------------------------------------------------------------------------
# ThinkingSpinner
# ---------------------------------------------------------------------------


@dataclass
class _SpinnerState:
    verb: str
    started_at: float
    paused: bool = False
    stopped: bool = False
    extra: str = ""


class ThinkingSpinner:
    """可安全暂停/恢复的瞬态加载动画。

    ``pause()`` 是上下文管理器：停止底层 ``Live``（清除其行），
    yield 使调用方可以打印静态行，然后重新启动。这是 nanobot
    的模式，可避免 ANSI 转义交错。
    """

    def __init__(self, console: Console | None = None) -> None:
        self._console = console or get_console()
        self._state = _SpinnerState(
            verb=pick_thinking_verb(), started_at=time.monotonic()
        )
        self._live: Optional[Live] = None
        self._lock = threading.Lock()
        self._tick_thread: Optional[threading.Thread] = None

    def start(self, verb: str | None = None) -> None:
        """开始渲染。``verb`` 在未提供时每回合重新选择。"""
        with self._lock:
            if self._live is not None:
                return
            self._state.verb = verb or pick_thinking_verb()
            self._state.started_at = time.monotonic()
            self._state.paused = False
            self._state.stopped = False
            self._live = Live(self._render(), console=self._console,
                               refresh_per_second=10, transient=True)
            self._live.start(refresh=False)
            self._tick_thread = threading.Thread(target=self._tick, daemon=True)
            self._tick_thread.start()

    def stop(self) -> None:
        """停止并擦除加载动画行。"""
        with self._lock:
            self._state.stopped = True
            if self._live is not None:
                try:
                    self._live.stop()
                except Exception:  # noqa: BLE001 — Rich 关闭时可能存在竞争
                    pass
                self._live = None

    def set_extra(self, extra: str) -> None:
        """更新右侧后缀（例如 token / 成本预览）。"""
        self._state.extra = extra

    @contextmanager
    def pause(self) -> Iterator[None]:
        """暂停加载动画，使调用方可以安全地 ``console.print``。"""
        was_running = False
        with self._lock:
            if self._live is not None and not self._state.stopped:
                was_running = True
                self._state.paused = True
                try:
                    self._live.stop()
                except Exception:  # noqa: BLE001
                    pass
                self._live = None
        try:
            yield
        finally:
            if was_running and not self._state.stopped:
                with self._lock:
                    self._state.paused = False
                    self._live = Live(self._render(), console=self._console,
                                       refresh_per_second=10, transient=True)
                    self._live.start(refresh=False)

    def _render(self) -> Text:
        elapsed_ms = int((time.monotonic() - self._state.started_at) * 1000)
        text = Text()
        text.append(" ")
        text.append("●", style=Theme.warning)  # 脉冲锚点（无 emoji）
        text.append("  ")
        text.append(self._state.verb, style=Theme.primary_dim)
        text.append("   ")
        text.append(format_duration(elapsed_ms), style=Theme.muted)
        if self._state.extra:
            text.append("  · ", style=Theme.muted)
            text.append(self._state.extra, style=Theme.muted)
        return text

    def _tick(self) -> None:
        """每 100 ms 刷新时长标签。"""
        while not self._state.stopped:
            time.sleep(0.1)
            with self._lock:
                if self._live is not None and not self._state.paused:
                    try:
                        self._live.update(self._render(), refresh=True)
                    except Exception:  # noqa: BLE001
                        pass


# ---------------------------------------------------------------------------
# StreamRenderer
# ---------------------------------------------------------------------------


@dataclass
class ToolCall:
    """回合中观察到的单个工具调用。"""

    name: str
    args: dict | str | None
    started_at: float = field(default_factory=time.monotonic)
    finished_at: Optional[float] = None
    summary: str = ""

    @property
    def duration_ms(self) -> int | None:
        if self.finished_at is None:
            return None
        return int((self.finished_at - self.started_at) * 1000)


class StreamRenderer:
    """驱动单个 Agent 回合的流式显示。

    模式 ``"single"`` 是 Parcel α 的重点。模式 ``"swarm"`` 是存根
    ——调用方应检测并路由到 ``_legacy`` 的 swarm 渲染。
    """

    def __init__(self, *, mode: str = "single",
                  console: Console | None = None) -> None:
        if mode not in {"single", "swarm"}:
            raise ValueError(f"unknown StreamRenderer mode: {mode!r}")
        self._mode = mode
        self._console = console or get_console()
        self._spinner: Optional[ThinkingSpinner] = None
        self._active_calls: dict[str, ToolCall] = {}

    @property
    def mode(self) -> str:
        return self._mode

    @contextmanager
    def turn(self, *, verb: str | None = None) -> Iterator["StreamRenderer"]:
        """上下文管理器，包装一个 Agent 回合。管理加载动画的生命周期。"""
        if self._mode == "swarm":
            yield self
            return
        self._spinner = ThinkingSpinner(self._console)
        self._spinner.start(verb=verb)
        try:
            yield self
        finally:
            if self._spinner is not None:
                self._spinner.stop()
                self._spinner = None
            self._active_calls.clear()

    def on_tool_start(self, name: str, args: dict | str | None) -> None:
        """记录工具调用开始。仅在调用完成时才输出行。"""
        self._active_calls[name] = ToolCall(name=name, args=args)

    def on_tool_end(self, name: str, *, summary: str = "") -> None:
        """标记工具调用完成并输出其静态行。"""
        call = self._active_calls.pop(name, None)
        if call is None:
            call = ToolCall(name=name, args=None,
                             finished_at=time.monotonic(), summary=summary)
        else:
            call.finished_at = time.monotonic()
            call.summary = summary
        self._print_tool_line(call)

    def _print_tool_line(self, call: ToolCall) -> None:
        line = Text()
        line.append("●", style=Theme.success)
        line.append("  ")
        line.append(beautify_tool_name(call.name), style=Theme.label)
        args_preview = summarize_args(
            call.args if isinstance(call.args, (dict, str)) else None
        )
        if args_preview:
            line.append(" ")
            line.append(f"({args_preview})", style=Theme.muted)
        # 右侧填充，使时长列对齐到第 60 列。
        pad_to = 60
        current_len = len(line.plain)
        line.append(" " * max(2, pad_to - current_len))
        if call.duration_ms is not None:
            line.append(format_duration(call.duration_ms), style=Theme.muted)
        if call.summary:
            line.append(" · ", style=Theme.muted)
            line.append(call.summary, style=Theme.muted)
        self._emit_static(line)

    def _emit_static(self, renderable) -> None:  # type: ignore[no-untyped-def]
        """打印静态行，若加载动画正在运行则先暂停。"""
        if self._spinner is not None:
            with self._spinner.pause():
                self._console.print(renderable)
        else:
            self._console.print(renderable)

    def print_answer(self, body: str) -> None:
        """打印助手的最终答案，以品牌标记为前缀。"""
        if self._spinner is not None:
            self._spinner.stop()
            self._spinner = None
        lines = body.splitlines() or [""]
        head = Text()
        head.append("● ", style=Theme.primary)
        head.append(lines[0])
        self._console.print(head)
        for line in lines[1:]:
            self._console.print(Text("  " + line))
        self._console.print()

    def print_footer(self, *, run_id: str, tool_count: int,
                      duration_ms: int | float | None,
                      token_count: int | None, cost: float | None) -> None:
        """``/show <id> · N tool calls · 4.1s · 1.2k tokens · $0.003``."""
        from cli.utils.format import abbreviate_num, format_tokens

        line = Text("  ")
        line.append(f"/show {run_id}", style=Theme.info)
        line.append("  ·  ", style=Theme.muted)
        line.append(
            f"{tool_count} tool call{'s' if tool_count != 1 else ''}",
            style=Theme.muted,
        )
        line.append("  ·  ", style=Theme.muted)
        line.append(format_duration(duration_ms), style=Theme.muted)
        if token_count is not None:
            line.append("  ·  ", style=Theme.muted)
            line.append(format_tokens(token_count), style=Theme.muted)
        if cost is not None:
            line.append("  ·  ", style=Theme.muted)
            line.append(abbreviate_num(cost, currency="$"), style=Theme.muted)
        self._console.print(line)
        self._console.print()


__all__ = [
    "StreamRenderer",
    "ThinkingSpinner",
    "ToolCall",
    "beautify_tool_name",
    "summarize_args",
]
