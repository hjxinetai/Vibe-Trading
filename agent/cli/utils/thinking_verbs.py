"""流式加载动画的随机"思考"动词。

状态栏在 Agent 生成期间显示一个动词，以传达即使第一个 token
尚未到达，工作也正在进行中。借鉴自 dexter CLI：动词在每个
Agent 回合重新选择，让用户感知到不同运行之间的多样性，而非
单一的硬编码标签。
"""

from __future__ import annotations

import random
from typing import Final, Tuple

THINKING_VERBS: Final[Tuple[str, ...]] = (
    "Pondering",
    "Analyzing",
    "Reasoning",
    "Investigating",
    "Synthesizing",
    "Cross-checking",
)


def pick_thinking_verb(*, seed: int | None = None) -> str:
    """随机选择一个动词并附加省略号。

    Args:
        seed: 可选的确定性种子（测试使用）。当 ``None`` 时使用
            模块级的 :func:`random.choice`。

    Returns:
        ``"Pondering…"``、``"Analyzing…"`` 等。
    """

    if seed is not None:
        rng = random.Random(seed)
        return f"{rng.choice(THINKING_VERBS)}…"
    return f"{random.choice(THINKING_VERBS)}…"


__all__ = ["pick_thinking_verb", "THINKING_VERBS"]
