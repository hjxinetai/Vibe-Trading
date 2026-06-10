"""工作区内存：单次运行中跨工具调用的共享状态。

轻量级运行时状态——仅在单次 AgentLoop.run() 调用内有效。
跨会话持久化由 src.memory.persistent.PersistentMemory 处理。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional


@dataclass
class WorkspaceMemory:
    """单次代理运行期间工具间的共享工作区状态。

    属性：
        run_dir：当前运行目录路径。
        counters：工具调用计数器。
    """

    run_dir: Optional[str] = None
    counters: Dict[str, int] = field(default_factory=dict)

    def increment(self, key: str) -> int:
        """递增计数器并返回新值。

        参数：
            key：计数器键（通常是工具名称）。

        返回：
            更新后的计数值。
        """
        self.counters[key] = self.counters.get(key, 0) + 1
        return self.counters[key]

    def to_summary(self) -> str:
        """为 LLM 生成状态摘要。

        包含 run_dir 和工具计数器。
        此摘要能在上下文压缩后保留，帮助 LLM 记住
        它之前在做什么。

        返回：
            状态摘要文本。
        """
        lines: list[str] = []
        if self.run_dir:
            lines.append(f"- run_dir: {self.run_dir}")
        if self.counters:
            counter_parts = [f"{k}={v}" for k, v in self.counters.items()]
            lines.append(f"- counters: {', '.join(counter_parts)}")
        return "\n".join(lines) if lines else "(empty state)"
