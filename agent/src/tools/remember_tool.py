"""记忆工具：LLM 发起的持久化内存操作（保存 / 回忆 / 遗忘）。"""

from __future__ import annotations

import json
from typing import Any

from src.agent.tools import BaseTool
from src.memory.persistent import PersistentMemory


class RememberTool(BaseTool):
    """保存、回忆或遗忘跨会话的记忆。

    记忆持久化到 ~/.vibe-trading/memory/ 并在会话间保留。
    """

    name = "remember"
    description = (
        "Persistent cross-session memory. "
        "save: store user preferences, strategy insights, or project context. "
        "recall: search past memories by keyword. "
        "forget: remove a memory by title."
    )
    is_readonly = False
    parameters = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["save", "recall", "forget"],
                "description": "save | recall | forget",
            },
            "title": {
                "type": "string",
                "description": "Memory title (for save/forget)",
            },
            "content": {
                "type": "string",
                "description": "Memory content (for save)",
            },
            "memory_type": {
                "type": "string",
                "enum": ["user", "feedback", "project", "reference"],
                "description": "Memory category (default: project)",
            },
            "query": {
                "type": "string",
                "description": "Search query (for recall)",
            },
        },
        "required": ["action"],
    }
    repeatable = True

    def __init__(self, memory: PersistentMemory | None = None) -> None:
        """初始化 RememberTool。

        Args:
            memory: PersistentMemory 实例（省略时自动创建）。
        """
        self._memory = memory or PersistentMemory()

    def execute(self, **kwargs: Any) -> str:
        """执行记忆操作。

        Args:
            **kwargs: 必须包含 action；其他参数取决于操作类型。

        Returns:
            JSON 结果字符串。
        """
        action = kwargs.get("action", "save")

        if action == "save":
            return self._save(kwargs)
        if action == "recall":
            return self._recall(kwargs)
        if action == "forget":
            return self._forget(kwargs)
        return json.dumps({"status": "error", "error": f"Unknown action: {action}"})

    def _save(self, kwargs: dict) -> str:
        title = kwargs.get("title", "")
        content = kwargs.get("content", "")
        if not title or not content:
            return json.dumps({"status": "error", "error": "title and content required"})
        memory_type = kwargs.get("memory_type", "project")
        path = self._memory.add(title, content, memory_type, description=title)
        return json.dumps({"status": "ok", "message": f"Saved: {title}", "path": str(path)})

    def _recall(self, kwargs: dict) -> str:
        query = kwargs.get("query", "")
        if not query:
            return json.dumps({"status": "error", "error": "query required"})
        entries = self._memory.find_relevant(query)
        results = [
            {"title": e.title, "type": e.memory_type, "content": e.body[:2000]}
            for e in entries
        ]
        return json.dumps({"status": "ok", "count": len(results), "memories": results}, ensure_ascii=False)

    def _forget(self, kwargs: dict) -> str:
        title = kwargs.get("title", "")
        if not title:
            return json.dumps({"status": "error", "error": "title required"})
        removed = self._memory.remove(title)
        msg = f"Removed: {title}" if removed else f"Not found: {title}"
        return json.dumps({"status": "ok" if removed else "not_found", "message": msg})
