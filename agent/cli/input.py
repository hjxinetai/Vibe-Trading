"""prompt_toolkit 输入编辑器 + ``SafeFileHistory``。

包装一个 :class:`PromptSession`，提供：
    * 斜杠 :class:`~cli.completer.SlashCompleter`
    * 多行编辑 — 仅当缓冲区处于未闭合括号中时 Enter 插入换行；
      Alt+Enter / Esc-Enter 无条件插入换行；平衡缓冲区上普通 Enter 提交。
    * Ctrl+C 三态语义（清空缓冲区 → 退出提示 → 退出）
    * 适用于 Windows 用户的代理安全 :class:`FileHistory` 子类
    * Windows 上重新配置 UTF-8 stdout，使品牌字形 ``●`` 和 Rich 制表符
      字符可以正常打印而不会 ``UnicodeEncodeError``

生成期间取消逻辑不在此输入循环中——由 :mod:`cli.main` 中的
Agent 运行器负责。此处仅处理*输入编辑*和*空闲*状态。
"""

from __future__ import annotations

import sys
import shutil
import time
from pathlib import Path
from typing import Optional

from prompt_toolkit import PromptSession
from prompt_toolkit.formatted_text import FormattedText
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout.containers import Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.layout.dimension import Dimension
from prompt_toolkit.styles import Style


# Ctrl+C 路径抛出的哨兵，使调用方可以区分"用户在空行按了 Ctrl+C"
# 和真正的 EOF。我们复用 :class:`EOFError` 以保持 prompt_toolkit 的
# 现有管道正常工作；调用方通过时间间隔决定是"显示提示"还是"退出"。
_EXIT_HINT_GAP_SEC = 2.0


# ---------------------------------------------------------------- 历史记录 ----


class SafeFileHistory(FileHistory):
    """:class:`FileHistory` 子类，去除无效的代理代码点。

    背景:
        Windows 终端偶尔会在粘贴的 Unicode（emoji、混合脚本 CJK）
        中注入孤立的代理半位。prompt_toolkit 的默认 ``store_string``
        使用系统编码直接将行写入磁盘，这会引发 ``UnicodeEncodeError``
        并损坏历史文件。此子类通过 ``utf-16-le`` 的 ``surrogatepass``
        往返转换，然后再转回已净化的字符串，最后委托给父类实现。

    清理操作在每行上运行是安全的——仅包含有效代码点的已净化输入
    在往返转换后保持不变。
    """

    def store_string(self, string: str) -> None:  # type: ignore[override]
        super().store_string(_strip_surrogates(string))


def _strip_surrogates(text: str) -> str:
    """去除 ``text`` 中未配对的代理代码点。"""
    try:
        round_tripped = text.encode("utf-16-le", "surrogatepass").decode(
            "utf-16-le", "replace"
        )
    except UnicodeError:
        return "".join(ch for ch in text if not 0xD800 <= ord(ch) <= 0xDFFF)
    cleaned = round_tripped.encode("utf-8", "ignore").decode("utf-8", "ignore")
    return cleaned.replace("�", "")


# ---------------------------------------------------------------- 会话 ----


class _VibePromptSession(PromptSession):
    """紧贴编辑文本的提示高度的 PromptSession。"""

    def _create_layout(self):  # type: ignore[no-untyped-def]
        layout = super()._create_layout()
        # prompt_toolkit 的 bottom_toolbar 是屏幕底部的状态栏。
        # 在输入容器之后直接插入分隔线，使其紧贴提示。
        layout.container.children.insert(1, _prompt_divider_window())
        return layout

    def _get_default_buffer_control_height(self) -> Dimension:  # type: ignore[override]
        line_count = self.default_buffer.document.line_count
        return Dimension.exact(max(1, line_count))


def _prompt_divider_window() -> Window:
    return Window(
        FormattedTextControl(
            lambda: FormattedText([("class:prompt-border", _prompt_rule())])
        ),
        height=1,
        style="class:prompt-border",
        dont_extend_height=True,
    )


def _force_utf8_stdout() -> None:
    """在 Windows 上将 stdout 重新配置为 UTF-8，使品牌字形正常渲染。"""
    if sys.platform != "win32":
        return
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                # 尽力而为——重定向的管道可能拒绝编码切换。
                pass


def _has_unbalanced_brackets(text: str) -> bool:
    """若 ``text`` 包含未闭合的 ``()``/``[]``/``{}`` 对则返回 True。

    用于决定普通 Enter 应提交还是插入换行。跳过 ``"..."`` / ``'...``
    内的字符串，以免用户输入 ``"hello (world)"`` 时卡在多行模式。
    """
    stack: list[str] = []
    pairs = {")": "(", "]": "[", "}": "{"}
    openers = set(pairs.values())
    in_str: Optional[str] = None
    escape = False
    for ch in text:
        if escape:
            escape = False
            continue
        if ch == "\\":
            escape = True
            continue
        if in_str is not None:
            if ch == in_str:
                in_str = None
            continue
        if ch in ("'", '"'):
            in_str = ch
            continue
        if ch in openers:
            stack.append(ch)
        elif ch in pairs:
            if not stack or stack[-1] != pairs[ch]:
                return True
            stack.pop()
    return bool(stack) or in_str is not None


class _CtrlCState:
    """跟踪 Ctrl+C 按下次数，以便外层循环实现双击退出。

    属性:
        previous_press_ts: 最近一次按下*之前*的那次按下的单调时间戳。
            ``0.0`` 表示"没有之前的按下"。
        last_window_hit: 由 :meth:`record_press_and_check_window` 设置——
            当且仅当刚发生的按下在相对于 ``previous_press_ts`` 的配置
            时间窗口内时为 ``True``。缓存此值以便 :func:`ctrl_c_within_window`
            不需要重新读取时钟并独立于按键绑定做出判断。

    双击语义在此处（而非外层循环），因为按键绑定在 EOFError
    传播*之前*触发，我们希望外层循环对"是否在窗口内？"的判断
    反映精确按下时刻的决定——而非几微秒后 ``time.monotonic()``
    读取的值。
    """

    __slots__ = ("previous_press_ts", "last_window_hit")

    def __init__(self) -> None:
        self.previous_press_ts: float = 0.0
        self.last_window_hit: bool = False

    def record_press_and_check_window(self, window_sec: float = _EXIT_HINT_GAP_SEC) -> bool:
        """记录当前按下，若在窗口内则返回 True。

        参数:
            window_sec: 双击窗口时间（秒）。

        返回:
            首次按下返回 ``False``（``previous_press_ts == 0``）。
            若前一次按下与本次的间隔低于 ``window_sec`` 则返回 ``True``。
            否则返回 ``False``（视为新一轮的首次按下）。
        """
        now = time.monotonic()
        prev = self.previous_press_ts
        self.previous_press_ts = now
        if prev == 0.0:
            self.last_window_hit = False
            return False
        hit = (now - prev) < window_sec
        self.last_window_hit = hit
        return hit


def _build_keybindings(state: _CtrlCState) -> KeyBindings:
    """绑定 Ctrl+C + 多行提交语义。

    状态机（空闲 / 输入中）：

        Ctrl+C 有文本     → 清空缓冲区并停留在提示符
        Ctrl+C 空行（首次）→ 以 ``EOFError`` 退出；调用方打印提示
                              并记录按下时间戳。
        Ctrl+C 空行（两次）→ 调用方检测到时间戳在 2 秒内并
                              实际退出循环。

        Enter 平衡缓冲区    → 提交
        Enter 未平衡缓冲区  → 插入换行
        Alt-Enter / Esc-Enter → 无条件插入换行
    """
    kb = KeyBindings()

    @kb.add("c-c")
    def _(event) -> None:  # noqa: ANN001 — prompt_toolkit event
        buf = event.app.current_buffer
        if buf.text:
            buf.reset()
            event.app.invalidate()
            return
        # 空缓冲区 → 记录按下（更新状态使外层循环的双击检测
        # 拥有正确的前次时间戳）并传播 EOF，以便外层循环决定
        # 是打印退出提示还是实际退出。
        state.record_press_and_check_window(_EXIT_HINT_GAP_SEC)
        event.app.exit(exception=EOFError())

    @kb.add("enter")
    def _(event) -> None:  # noqa: ANN001
        buf = event.app.current_buffer
        text = buf.text
        if _has_unbalanced_brackets(text):
            buf.insert_text("\n")
            return
        buf.validate_and_handle()

    # Alt+Enter / Esc-Enter — 无条件插入换行。
    @kb.add("escape", "enter")
    def _(event) -> None:  # noqa: ANN001
        event.app.current_buffer.insert_text("\n")

    return kb


def _default_history_path() -> Path:
    """``~/.vibe-trading/history`` 的默认路径。"""
    home = Path.home() / ".vibe-trading"
    return home / "history"


def make_session(history_path: Optional[Path] = None) -> PromptSession:
    """构造已配置的 :class:`PromptSession`。

    参数:
        history_path: 持久化历史文件的覆盖路径。``None``
            使用 ``~/.vibe-trading/history``。

    返回:
        一个已绑定斜杠补全器、Ctrl+C 绑定、多行编辑和代理安全
        历史文件的即用 ``PromptSession``。该会话在返回对象上
        暴露 ``vibe_ctrl_c_state``，以便调用方实现双击退出确认。
    """
    _force_utf8_stdout()

    path = history_path or _default_history_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # 触摸文件，使 FileHistory 的首次读取不会在全新安装时失败。
    if not path.exists():
        path.touch(mode=0o600)

    # 延迟导入，使单元测试可以在不实例化斜杠注册表副作用的情况下
    # 导入此模块。
    from cli.completer import SlashCompleter

    ctrl_c_state = _CtrlCState()
    session = _VibePromptSession(
        history=SafeFileHistory(str(path)),
        completer=SlashCompleter(),
        complete_while_typing=True,
        key_bindings=_build_keybindings(ctrl_c_state),
        enable_history_search=True,
        mouse_support=False,
        multiline=True,
        reserve_space_for_menu=0,
        style=Style.from_dict(
            {
                "prompt": "#258bff bold",
                "prompt-border": "#4b5563",
            }
        ),
    )
    # 暴露状态，使外层循环可以实现双击退出。
    setattr(session, "vibe_ctrl_c_state", ctrl_c_state)
    return session


# ---------------------------------------------------------------- 辅助 ----


def get_user_input(
    prompt_message: str = "❯ ",
    *,
    session: Optional[PromptSession] = None,
) -> str:
    """使用已配置的会话提示用户并返回输入。

    一次性调用方的便捷函数。提供 ``session`` 时复用该会话，使
    持久化历史和补全器跨调用保留——否则构建（并销毁）新会话。

    抛出:
        EOFError: 用户按 Ctrl+D，或在空行按 Ctrl+C。
    """
    sess = session or make_session()
    formatted = FormattedText(
        [
            ("class:prompt-border", _prompt_rule() + "\n"),
            ("class:prompt", prompt_message),
        ]
    )
    return sess.prompt(formatted)


def _prompt_rule() -> str:
    cols = shutil.get_terminal_size((88, 24)).columns
    return "─" * max(10, cols)


def ctrl_c_within_window(session: PromptSession, window_sec: float = _EXIT_HINT_GAP_SEC) -> bool:
    """若最近一次 Ctrl+C 按下是"第二次按下"则返回 True。

    "第二次按下"意味着用户在空缓冲区上在 ``window_sec`` 内按了
    两次 Ctrl+C——这是实际退出的信号。该决定在*按下时刻*由
    :meth:`_CtrlCState.record_press_and_check_window` 做出并缓存
    在状态对象上；外层循环在此处读取缓存标志。

    对于以下两种情况回退到时间戳比较：

    * 直接设置 ``last_press_ts`` 的 ``SimpleNamespace`` 测试替身
      （旧版测试夹具早于双时间戳设计）。
    * ``vibe_ctrl_c_state`` 完全不存在（防御性——返回 ``False``，
      使调用方视为"不退出"）。

    参数:
        session: 活动的 prompt_toolkit 会话（或暴露
            ``vibe_ctrl_c_state`` 的鸭子类型替代品）。
        window_sec: 窗口长度（秒）。仅由上述回退路径使用；
            主路径信任已针对配置窗口计算并缓存的
            ``last_window_hit``。

    返回:
        若循环应退出则为 ``True``。
    """
    state = getattr(session, "vibe_ctrl_c_state", None)
    if state is None:
        return False
    # 主路径——按键绑定缓存了按下时刻的决定。
    if hasattr(state, "last_window_hit"):
        return bool(state.last_window_hit)
    # 仅设置 ``last_press_ts`` 的旧版测试替身的回退路径。
    last_ts = getattr(state, "last_press_ts", 0.0)
    if last_ts <= 0.0:
        return False
    return (time.monotonic() - last_ts) < window_sec


__all__ = [
    "SafeFileHistory",
    "make_session",
    "get_user_input",
    "ctrl_c_within_window",
]
