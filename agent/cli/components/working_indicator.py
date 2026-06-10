"""思考加载动画——进入时随机选择动词，退出时隐藏。

使用 ``transient=True`` 包装 :class:`rich.live.Live`，使加载动画
在上下文退出时自动擦除——留下整洁的答案打印（nanobot 在其
StreamRenderer 文档字符串中指出的问题：transient=True 可避免
"幽灵加载动画"重复）。

如果 :mod:`agent.cli.utils.thinking_verbs` 尚未就绪（Parcel α
发布它），则回退到 ``"Pondering…"`` 使演示构建仍能正常工作。
"""

from __future__ import annotations

import random
from types import TracebackType
from typing import Optional

from rich.console import Console
from rich.live import Live
from rich.spinner import Spinner
from rich.text import Text


_FALLBACK_VERBS: tuple[str, ...] = (
    "Pondering…",
    "Analyzing…",
    "Reasoning…",
    "Thinking…",
    "Investigating…",
)


def _pick_verb() -> str:
    """通过共享辅助函数选择思考动词，带有本地回退。"""
    try:
        from cli.utils.thinking_verbs import pick_thinking_verb

        verb = pick_thinking_verb()
        if isinstance(verb, str) and verb:
            return verb
    except Exception:  # noqa: BLE001 — 永不因辅助函数问题阻塞加载动画
        pass
    return random.choice(_FALLBACK_VERBS)


def _resolve_console() -> Console:
    """返回共享的 CLI 控制台。"""
    from cli.theme import get_console

    return get_console()


class ThinkingSpinner:
    """显示 Rich 加载动画 + 思考动词的上下文管理器。

    用法:
        with ThinkingSpinner() as spinner:
            spinner.update_verb("回测中…")   # 可选的运行中替换
            ... 执行 Agent 工作 ...

    加载动画为 ``transient=True``，因此在块退出时消失。
    使用 :meth:`pause` 临时隐藏加载动画以打印辅助行
    （例如工具事件行）——借鉴自 nanobot 的 StreamRenderer 模式。
    """

    def __init__(
        self,
        verb: Optional[str] = None,
        *,
        console: Optional[Console] = None,
        spinner_name: str = "dots",
    ) -> None:
        self._verb = verb or _pick_verb()
        self._console = console or _resolve_console()
        self._spinner_name = spinner_name
        self._live: Optional[Live] = None

    # --------------------------------------------------------- 生命周期 ----
    def __enter__(self) -> "ThinkingSpinner":
        self._live = Live(
            self._renderable(),
            console=self._console,
            transient=True,
            refresh_per_second=12,
        )
        self._live.__enter__()
        return self

    def __exit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc: Optional[BaseException],
        tb: Optional[TracebackType],
    ) -> None:
        live, self._live = self._live, None
        if live is not None:
            live.__exit__(exc_type, exc, tb)

    # ------------------------------------------------------------- 辅助 --
    def _renderable(self) -> Spinner:
        # ``Spinner.text`` 接受 Rich Text 用于样式——保持动词使用
        # 暗淡样式，使实时区域不突兀。
        return Spinner(self._spinner_name, text=Text(self._verb, style="dim"))

    def update_verb(self, verb: str) -> None:
        """运行中替换动词（例如工具触发后改为 ``"回测中…"``）。"""
        self._verb = verb
        if self._live is not None:
            self._live.update(self._renderable())

    def pause(self) -> "_SpinnerPause":
        """返回一个上下文管理器，在其块内隐藏加载动画。

        当调用方需要 ``console.print`` 工具事件行而不让加载动画帧
        与打印竞争 stdout 时很有用。
        """
        return _SpinnerPause(self)


class _SpinnerPause:
    """由 :meth:`ThinkingSpinner.pause` 返回的内部上下文管理器。"""

    def __init__(self, parent: ThinkingSpinner) -> None:
        self._parent = parent
        self._saved_live: Optional[Live] = None

    def __enter__(self) -> None:
        # 暂存 live，使外部加载动画的 __exit__ 在暂停期间不做任何操作；
        # 退出时重新启动。
        if self._parent._live is not None:
            self._parent._live.__exit__(None, None, None)
            self._saved_live = self._parent._live
            self._parent._live = None

    def __exit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        if self._saved_live is not None:
            self._parent._live = self._saved_live
            self._parent._live.__enter__()
            self._saved_live = None


__all__ = ["ThinkingSpinner"]
