"""用于技能和内存文件的共享类 YAML frontmatter 解析器。"""

from __future__ import annotations

import re
from typing import Any, Dict


def parse_frontmatter(text: str) -> tuple[Dict[str, Any], str]:
    """从 Markdown 文件中解析类 YAML frontmatter 和正文。

    支持字符串、列表（``[a, b]``）和布尔值。

    参数：
        text：带有可选 ``---`` 分隔的 frontmatter 的 Markdown 文本。

    返回：
        元组 (元数据字典, 正文文本)。
    """
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)", text, re.DOTALL)
    if not match:
        return {}, text.strip()

    meta: Dict[str, Any] = {}
    for line in match.group(1).strip().split("\n"):
        line = line.strip()
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if value.startswith("[") and value.endswith("]"):
            items = [item.strip().strip("'\"") for item in value[1:-1].split(",")]
            meta[key] = [i for i in items if i]
        elif value.lower() in ("true", "false"):
            meta[key] = value.lower() == "true"
        else:
            meta[key] = value

    return meta, match.group(2).strip()
