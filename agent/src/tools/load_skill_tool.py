"""加载技能工具：按名称加载完整技能文档。"""

from __future__ import annotations

import json
from typing import Any

from src.agent.skills import SkillsLoader
from src.agent.tools import BaseTool


class LoadSkillTool(BaseTool):
    """加载指定技能的完整文档。"""

    name = "load_skill"
    description = "Load full documentation for a named skill. Use this to learn about unfamiliar strategy patterns or workflows before starting."
    parameters = {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Skill name (e.g. 'strategy-generate', 'momentum')"},
        },
        "required": ["name"],
    }
    repeatable = True

    def __init__(self, skills_loader: SkillsLoader | None = None) -> None:
        """初始化 LoadSkillTool。

        Args:
            skills_loader: SkillsLoader 实例；省略时自动创建。
        """
        self._loader = skills_loader or SkillsLoader()

    def execute(self, **kwargs: Any) -> str:
        """加载技能文档。

        Args:
            **kwargs: 必须包含 name。

        Returns:
            完整技能文档或错误信息。
        """
        name = kwargs["name"]
        content = self._loader.get_content(name)
        return json.dumps({
            "status": "ok" if not content.startswith("Error:") else "error",
            "content": content,
        }, ensure_ascii=False)
