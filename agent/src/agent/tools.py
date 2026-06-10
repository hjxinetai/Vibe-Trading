"""BaseTool + ToolRegistry：工具基础设施。"""

from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)
from typing import Any, Dict, List, Optional


class BaseTool(ABC):
    """工具基类。

    属性：
        name：唯一工具标识符。
        description：展示给 LLM 的工具描述。
        parameters：JSON Schema 格式的参数定义。
        repeatable：该工具是否可以被多次调用。
    """

    name: str = ""
    description: str = ""
    parameters: Dict[str, Any] = {}
    repeatable: bool = False
    is_readonly: bool = True

    @classmethod
    def check_available(cls) -> bool:
        """检查此工具的依赖是否满足。

        在子类中重写以检查 API 密钥、包等。
        返回 False 的工具会被排除在注册表之外。
        """
        return True

    @abstractmethod
    def execute(self, **kwargs: Any) -> str:
        """执行工具并返回 JSON 字符串。"""

    def to_openai_schema(self) -> Dict[str, Any]:
        """转换为 OpenAI 函数调用格式。"""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters or {"type": "object", "properties": {}, "required": []},
            },
        }


class ToolRegistry:
    """工具注册表。"""

    def __init__(self) -> None:
        self._tools: Dict[str, BaseTool] = {}

    def register(self, tool: BaseTool) -> None:
        """注册一个工具。"""
        self._tools[tool.name] = tool

    def get(self, name: str) -> Optional[BaseTool]:
        """按名称检索工具。"""
        return self._tools.get(name)

    def get_definitions(self) -> List[Dict[str, Any]]:
        """以 OpenAI 函数调用格式返回所有工具。"""
        return [t.to_openai_schema() for t in self._tools.values()]

    def execute(self, name: str, params: Dict[str, Any]) -> str:
        """执行工具并保证返回有效的 JSON 值。"""
        tool = self._tools.get(name)
        if not tool:
            return json.dumps({"status": "error", "error": f"Tool '{name}' not found"}, ensure_ascii=False)
        try:
            return tool.execute(**params)
        except Exception as exc:
            logger.exception("Tool %s failed", name)
            return json.dumps({
                "status": "error", "tool": name,
                "error": str(exc),
            }, ensure_ascii=False)

    @property
    def tool_names(self) -> List[str]:
        return list(self._tools.keys())

    def __len__(self) -> int:
        return len(self._tools)

    def __contains__(self, name: str) -> bool:
        return name in self._tools
