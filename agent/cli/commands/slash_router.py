"""斜杠命令注册表 + 模糊匹配器。

``docs/2026-05-19_session02_uiux_design_proposal.md`` §3.4 中定义的
15 个面向用户的斜杠命令的单一事实来源。

每个 :class:`Command` 是一个冻结数据类——注册表条目不可变，
因此调用方可以缓存过滤切片而无需担心突变。
``match_commands`` 为 :mod:`agent.cli.completer` 中的预输入提供支持。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Command:
    """单个斜杠命令条目。

    Attributes:
        name: 命令关键字，不含前导 ``/``。
        description: 补全菜单中显示的单行暗淡描述。
        handler_module: 暴露 ``run(ctx, *args)`` 的模块点分路径。
    """

    name: str
    description: str
    handler_module: str


# 此处的顺序 = 裸 ``/`` 预输入中显示的顺序。按使用频率分组，
# 使最常用的命令排在前面（help/model/memory/history 位居前列）。
SLASH_COMMANDS: tuple[Command, ...] = (
    Command("help",    "Show keyboard shortcuts and command list",   "cli.commands.help"),
    Command("model",   "Switch LLM provider and model",              "cli.commands.chat"),
    Command("memory",  "Show / manage persistent memory",            "cli.commands.memory"),
    Command("history", "Browse and resume prior sessions",           "cli.commands.session"),
    Command("goal",    "Start / inspect a finance research goal",    "cli.commands.goal"),
    Command("search",  "Full-text search across all sessions",       "cli.commands.session"),
    Command("swarm",   "Multi-agent presets (committee / quant / risk)", "cli.commands.chat"),
    Command("skill",   "List / load / unload skills",                "cli.commands.show"),
    Command("show",    "Show prior run by id",                       "cli.commands.show"),
    Command("clear",   "Clear current conversation",                 "cli.commands.chat"),
    Command("pine",    "Export current strategy as Pine Script",     "cli.commands.show"),
    Command("journal", "Analyze trade journal CSV",                  "cli.commands.chat"),
    Command("shadow",  "Train / view shadow account",                "cli.commands.chat"),
    Command("export",  "Export current session (md / json)",         "cli.commands.session"),
    Command("debug",   "Toggle debug panel (token usage / latency)", "cli.commands.chat"),
    Command("quit",    "Exit (also: q, exit, :q)",                   "cli.commands.chat"),
)


# 别名——同一处理器，不同的表面关键字。与主注册表分开，
# 以便预输入不会出现重复行。
_ALIASES: dict[str, str] = {
    "q":    "quit",
    "exit": "quit",
    ":q":   "quit",
    "?":    "help",
}


def _parse_token(input_text: str) -> str:
    """去除前导 ``/`` 并提取命令 token。

    >>> _parse_token("/me arg")
    'me'
    >>> _parse_token("/")
    ''
    >>> _parse_token("not a slash")
    ''
    """
    text = input_text.lstrip()
    if not text.startswith("/"):
        return ""
    # ``/foo bar`` → ``foo``。使用 ``split(None, 1)`` 处理任意空白。
    parts = text[1:].split(None, 1)
    return parts[0] if parts else ""


def _fuzzy_score(needle: str, name: str) -> int:
    """返回 ``needle`` 匹配 ``name`` 的启发式得分。

    越高越好。``0`` 表示无匹配。

    得分顺序（边界友好，类似 dexter 的斜杠匹配器）：
        前缀匹配 → 100 + 长度加成
        子串匹配 → 50 + 长度加成
        子序列匹配（字符按顺序） → 10 + 匹配字符数
        否则 → 0
    """
    if not needle:
        return 1  # 裸 ``/`` 按注册表顺序显示所有命令
    needle_l = needle.lower()
    name_l = name.lower()
    if name_l.startswith(needle_l):
        return 100 + len(needle_l)
    if needle_l in name_l:
        return 50 + len(needle_l)
    # 子序列匹配：needle 的每个字符按顺序出现在 name 中
    j = 0
    for ch in name_l:
        if j < len(needle_l) and ch == needle_l[j]:
            j += 1
    if j == len(needle_l):
        return 10 + j
    return 0


def match_commands(input_text: str) -> list[Command]:
    """返回模糊匹配 ``input_text`` 的命令。

    仅当修剪后的输入以 ``/`` 开头时匹配。前导斜杠和任何
    尾随参数在评分前被去除；仅命令 token 参与匹配。

    结果按最佳匹配优先排序，同分按注册表顺序打破。

    Args:
        input_text: 原始输入行，可能为空。

    Returns:
        新列表——调用方可自由修改而不会产生副作用。
    """
    token = _parse_token(input_text)
    if not input_text.lstrip().startswith("/"):
        return []

    # 提前解析别名，使 ``/q`` 显示 ``quit`` 行。
    if token in _ALIASES:
        token = _ALIASES[token]

    scored: list[tuple[int, int, Command]] = []
    for idx, cmd in enumerate(SLASH_COMMANDS):
        score = _fuzzy_score(token, cmd.name)
        if score > 0:
            # 负 idx 使同分时按降序排序优先选择较早的注册表位置。
            scored.append((score, -idx, cmd))
    scored.sort(reverse=True)
    return [cmd for _score, _idx, cmd in scored]


def find_exact(name: str) -> Command | None:
    """解析精确的命令名称或别名。

    无匹配时返回 ``None``——调用方自行处理"未知命令"
    响应，使错误用户体验保持一致。
    """
    key = name.lstrip("/").strip()
    key = _ALIASES.get(key, key)
    for cmd in SLASH_COMMANDS:
        if cmd.name == key:
            return cmd
    return None
