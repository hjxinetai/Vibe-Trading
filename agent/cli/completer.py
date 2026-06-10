"""斜杠命令的 FuzzyCompleter。

仅当行以 ``/`` 开头时返回补全，因此普通散文输入不会被建议污染。
每个补全以暗淡样式展示命令描述，命令名称使用品牌主色调
（源自 :mod:`agent.cli.theme`；回退到 ``ansibrightyellow`` 以使
文件在 Parcel α 发布 ``theme.py`` 之前可导入）。
"""

from __future__ import annotations

from typing import Iterable

from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.document import Document
from prompt_toolkit.formatted_text import FormattedText

from .commands.slash_router import SLASH_COMMANDS, Command, match_commands


def _primary_style() -> str:
    """为 prompt_toolkit 解析品牌橙色的 ``style`` 字符串。

    Rich 和 prompt_toolkit 不共享样式语法，因此我们从
    :mod:`cli.theme`（单一事实来源）读取品牌十六进制值，
    并为 prompt_toolkit 的 ``fg:#xxxxxx`` 语法重写。
    NO_COLOR 用户选择无操作样式，使补全在没有颜色时仍可见。
    """
    try:
        from cli.theme import Theme

        brand = getattr(Theme, "brand_hex", None)
        if isinstance(brand, str) and brand:
            return f"fg:{brand} bold"
    except Exception:  # noqa: BLE001 — 永不因主题导入阻塞预输入
        pass
    # 回退近似品牌橙色，用于 256 色终端。
    return "fg:#d97706 bold"


def _muted_style() -> str:
    """为 prompt_toolkit 描述解析暗淡的 ``style`` 字符串。"""
    return "fg:#9ca3af"


class SlashCompleter(Completer):
    """模糊匹配斜杠注册表的 prompt_toolkit 补全器。

    行为镜像 dexter 的斜杠预输入：裸 ``/`` 列出所有命令，
    ``/m`` 按前缀/子串/子序列过滤。仅当光标位于行首第一个
    token 时才发出补全——一旦用户输入 ``/help ``（带尾部空格），
    我们就不再干扰，使其可以填写参数而菜单不再弹出。
    """

    def __init__(self, commands: Iterable[Command] = SLASH_COMMANDS) -> None:
        # 快照注册表；commands 是冻结数据类的元组，
        # 因此快照本身实际上是不可变的。
        self._commands = tuple(commands)

    # ----------------------------------------------------------------- API
    def get_completions(
        self,
        document: Document,
        complete_event: CompleteEvent,
    ) -> Iterable[Completion]:
        text = document.text_before_cursor
        stripped = text.lstrip()

        # 除非行以 ``/`` 开头且我们仍在输入命令 token（尚无空格），
        # 否则退出。这意味着 ``/help <输入参数>`` 在用户越过关键字后
        # 不再触发补全。
        if not stripped.startswith("/"):
            return
        # 找到斜杠位置（确认以 ``/`` 开头后，前导空白无关紧要）。
        slash_idx = text.index("/")
        token_zone = text[slash_idx + 1 :]
        if " " in token_zone or "\t" in token_zone:
            return

        matches = match_commands(stripped)
        if not matches:
            return

        # 计算替换窗口，使选中的补全覆盖用户在 ``/`` 之后输入的内容。
        start_position = -len(token_zone)

        # 右填充每个命令名称，使描述列对齐。
        name_width = max((len(c.name) for c in matches), default=0) + 2

        primary = _primary_style()
        muted = _muted_style()

        for cmd in matches:
            padded_name = cmd.name.ljust(name_width)
            display: FormattedText = FormattedText(
                [
                    (primary, f"/{padded_name}"),
                    (muted, cmd.description),
                ]
            )
            # ``text`` 是接受时插入的值（无前导斜杠——
            # 斜杠已在缓冲区的 ``slash_idx`` 位置）。
            yield Completion(
                text=cmd.name,
                start_position=start_position,
                display=display,
                display_meta=cmd.description,
            )


__all__ = ["SlashCompleter"]
