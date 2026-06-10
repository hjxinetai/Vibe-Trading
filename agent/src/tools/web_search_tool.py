"""网页搜索工具：通过 DuckDuckGo 搜索网页（免费，无需 API 密钥）。"""

from __future__ import annotations

import json
from typing import Any

from src.agent.tools import BaseTool
from src.security.scanner import with_security_warnings


class WebSearchTool(BaseTool):
    """通过 DuckDuckGo 搜索网页并返回热门结果。"""

    name = "web_search"

    @classmethod
    def check_available(cls) -> bool:
        """仅在安装了 ddgs 或 duckduckgo_search 时可用。"""
        try:
            try:
                import ddgs  # noqa: F401
            except ImportError:
                import duckduckgo_search  # noqa: F401
            return True
        except ImportError:
            return False
    description = (
        "Search the web via DuckDuckGo. Returns top results with title, URL, "
        "and snippet. Use this to find information, news, or URLs before "
        "reading them with read_url."
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Search query",
            },
            "max_results": {
                "type": "integer",
                "description": "Maximum number of results to return (default 5, max 10)",
                "default": 5,
            },
        },
        "required": ["query"],
    }
    repeatable = True

    def execute(self, **kwargs: Any) -> str:
        """运行 DuckDuckGo 搜索。

        Args:
            **kwargs: 必须包含 query；可选 max_results。

        Returns:
            包含搜索结果或错误的 JSON。
        """
        query = kwargs["query"]
        max_results = min(int(kwargs.get("max_results", 5)), 10)

        try:
            try:
                from ddgs import DDGS
            except ImportError:
                from duckduckgo_search import DDGS

            with DDGS() as ddgs:
                raw = list(ddgs.text(query, max_results=max_results))

            results = [
                {
                    "title": r.get("title", ""),
                    "url": r.get("href", ""),
                    "snippet": r.get("body", ""),
                }
                for r in raw
            ]
            payload = {"status": "ok", "query": query, "results": results}
            payload = with_security_warnings(
                payload,
                fields=("results.*.title", "results.*.snippet"),
            )
            return json.dumps(payload, ensure_ascii=False)
        except ImportError:
            return json.dumps(
                {
                    "status": "error",
                    "error": "DuckDuckGo search package not installed. Run: pip install ddgs",
                },
                ensure_ascii=False,
            )
        except Exception as exc:
            return json.dumps(
                {"status": "error", "error": str(exc)},
                ensure_ascii=False,
            )
