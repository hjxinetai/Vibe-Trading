"""PersistentMemory：基于文件的跨会话持久化内存，零外部依赖。

存储布局：
    ~/.vibe-trading/memory/
    +-- MEMORY.md          # 索引（< 200 行）
    +-- user_prefs.md      # 带 YAML frontmatter 的独立内存条目
    +-- project_btc.md
    +-- ...
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from src.agent.frontmatter import parse_frontmatter as _parse_frontmatter
from typing import List, Optional

logger = logging.getLogger(__name__)

MEMORY_BASE = Path.home() / ".vibe-trading" / "memory"
MAX_INDEX_LINES = 200
MAX_ENTRY_CHARS = 8000
MAX_RESULTS = 5
METADATA_WEIGHT = 2.0
MEMORY_TYPES = ("user", "feedback", "project", "reference")

# 在字符级别进行分词和 slug 化的脚本范围（无词边界空白）。
# 阿拉伯语/希伯来语缩窄为字母块，以排除双向控制字符和组合标记
# 出现在磁盘 slug 中。
_NON_LATIN_SCRIPT_RANGES = (
    "一-鿿"   # CJK Unified Ideographs   (U+4E00-U+9FFF)
    "㐀-䶿"   # CJK Extension A          (U+3400-U+4DBF)
    "฀-๿"   # Thai                     (U+0E00-U+0E7F)
    "ؠ-ي"   # Arabic letters           (U+0620-U+064A)
    "א-ת"   # Hebrew letters           (U+05D0-U+05EA)
    "Ѐ-ӿ"   # Cyrillic                 (U+0400-U+04FF)
)

_TOKEN_RE = re.compile(rf"[a-zA-Z0-9]{{3,}}|[{_NON_LATIN_SCRIPT_RANGES}]")
_SLUG_DISALLOWED_RE = re.compile(rf"[^a-z0-9_\-{_NON_LATIN_SCRIPT_RANGES}]")


@dataclass(frozen=True)
class MemoryEntry:
    """磁盘上的单个内存条目。

    Attributes:
        path: 文件路径。
        title: 内存标题。
        description: 单行描述（用于检索评分）。
        memory_type: 类别（user/feedback/project/reference）。
        body: 正文文本内容。
        modified_at: 文件修改时间戳。
    """

    path: Path
    title: str
    description: str
    memory_type: str
    body: str
    modified_at: float


def _tokenize(text: str) -> set[str]:
    """将文本拆分为可搜索的 token。

    ASCII 单词 >= 3 个字符 + ``_NON_LATIN_SCRIPT_RANGES`` 中列出的
    非拉丁脚本的独立字符（CJK、泰语、阿拉伯语、希伯来语、西里尔语）。
    下划线被视为词边界，因此 snake_case 标题（如 ``mcp_wiring_test``）
    既能匹配自然语言查询（"mcp wiring"），也能匹配精确查找。

    Args:
        text: 输入文本。

    Returns:
        token 集合。
    """
    return set(_TOKEN_RE.findall(text.lower()))


# 从用户提供的正文内容中剥离 C0（U+0000-U+001F，除 \t \n 外）和
# C1（U+0080-U+009F）字节。这些字节不会携带来自代理写入的有效载荷，
# 但可能通过 `memory show` 回放到用户终端中注入 ANSI 转义序列
# （见 issue #108）。
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")

# 当内容超过 MAX_ENTRY_CHARS 时追加的截断标记。读取语义不变
# （在 MAX_ENTRY_CHARS 处裁剪），但标记使静默裁剪对直接检查文件
# 的人可见（见 issue #109）。
_TRUNCATION_MARKER = "\n\n[truncated at {limit} chars]\n"


def _sanitize_body(content: str) -> str:
    """从 `content` 中剥离 C0/C1 控制字节，保留 ``\n`` 和 ``\t``。"""
    return _CONTROL_CHAR_RE.sub("", content)


def _truncate_body(content: str, limit: int = None) -> str:
    """将 `content` 裁剪至 `limit` 字符总数，为标记预留空间。

    标记在限额内预留（而非追加在上方），因此磁盘正文长度保持
    <= MAX_ENTRY_CHARS，且标记能在 `_scan_entries` 的匹配读取端
    裁剪中存活。检查 `entry.body` 的调用方可看到标记；超出头部
    窗口的原始尾部内容被丢弃。
    """
    if limit is None:
        limit = MAX_ENTRY_CHARS
    if len(content) <= limit:
        return content
    marker = _TRUNCATION_MARKER.format(limit=limit)
    head_len = max(0, limit - len(marker))
    return content[:head_len] + marker


def _coerce_str(value: object, default: str = "") -> str:
    """将 frontmatter 值强制转换为显示字符串。

    ``parse_frontmatter`` 对 ``[a, b]`` 语法返回列表，对
    ``true``/``false`` 返回布尔值。``MemoryEntry`` 将这些字段标注
    为 ``str``，使调用方（CLI 渲染、召回评分）可依赖字符串操作。
    """
    if value is None:
        return default
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return str(value)


class PersistentMemory:
    """跨会话存活的基于文件的持久化内存。

    设计：
        - 在会话开始时注入冻结快照到系统提示（保留提示缓存）。
        - 通过 add()/remove() 进行磁盘写入会立即更新文件，但不改变快照。
        - 下次会话获取更新后的状态。

    Attributes:
        snapshot: 用于系统提示注入的冻结内存索引文本。
    """

    def __init__(self, memory_dir: Optional[Path] = None) -> None:
        """初始化 PersistentMemory。

        Args:
            memory_dir: 覆盖内存目录（默认：~/.vibe-trading/memory/）。
        """
        self._dir = memory_dir or MEMORY_BASE
        self._dir.mkdir(parents=True, exist_ok=True)
        self._index_path = self._dir / "MEMORY.md"
        self._snapshot: str = ""
        self._load_snapshot()

    def _load_snapshot(self) -> None:
        """加载索引为冻结快照。在初始化时调用一次。"""
        if self._index_path.exists():
            try:
                text = self._index_path.read_text(encoding="utf-8")
                lines = text.split("\n")[:MAX_INDEX_LINES]
                self._snapshot = "\n".join(lines)
            except OSError:
                self._snapshot = ""

    @property
    def snapshot(self) -> str:
        """用于系统提示注入的冻结内存索引。"""
        return self._snapshot

    def _scan_entries(self) -> List[MemoryEntry]:
        """扫描所有 .md 文件（MEMORY.md 除外）并解析 frontmatter。

        Returns:
            解析后的内存条目列表。
        """
        entries: List[MemoryEntry] = []
        for path in sorted(self._dir.glob("*.md")):
            if path.name == "MEMORY.md":
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            meta, body = _parse_frontmatter(text)
            entries.append(MemoryEntry(
                path=path,
                title=_coerce_str(meta.get("name"), default=path.stem),
                description=_coerce_str(meta.get("description")),
                memory_type=_coerce_str(meta.get("type"), default="project"),
                body=body[:MAX_ENTRY_CHARS],
                modified_at=path.stat().st_mtime,
            ))
        return entries

    def list_entries(self) -> List[MemoryEntry]:
        """返回所有持久化的内存条目，按文件名排序。"""
        return self._scan_entries()

    def find(self, name: str) -> Optional[MemoryEntry]:
        """按精确标题解析内存，然后按磁盘文件名主干解析。

        主干回退同时接受完整的 ``{type}_{slug}`` 形式和裸
        ``slug`` 后缀，以便用户可从索引中粘贴任一形式。
        """
        needle = name.strip()
        if not needle:
            return None
        entries = self._scan_entries()
        for entry in entries:
            if entry.title == needle:
                return entry
        for entry in entries:
            stem = entry.path.stem
            if stem == needle or stem.endswith(f"_{needle}"):
                return entry
        return None

    def remove_entry(self, entry: MemoryEntry) -> bool:
        """删除已解析的条目，无需重新扫描查找。"""
        try:
            entry.path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("Failed to remove memory entry %s: %s", entry.path, exc)
            return False
        self._rebuild_index()
        return True

    def find_relevant(self, query: str, max_results: int = MAX_RESULTS) -> List[MemoryEntry]:
        """跨所有内存条目的关键词搜索。

        评分：metadata_hits * 2.0 + body_hits * 1.0。

        Args:
            query: 搜索查询。
            max_results: 最大返回条目数。

        Returns:
            得分最高的内存条目。
        """
        query_tokens = _tokenize(query)
        if not query_tokens:
            return []

        scored: list[tuple[float, MemoryEntry]] = []
        for entry in self._scan_entries():
            meta_tokens = _tokenize(f"{entry.title} {entry.description}")
            body_tokens = _tokenize(entry.body)
            score = len(query_tokens & meta_tokens) * METADATA_WEIGHT + len(query_tokens & body_tokens)
            if score > 0:
                scored.append((score, entry))

        scored.sort(key=lambda x: (-x[0], -x[1].modified_at))
        return [entry for _, entry in scored[:max_results]]

    def add(self, name: str, content: str, memory_type: str = "project",
            description: str = "") -> Path:
        """保存新的内存条目并更新索引。

        Args:
            name: 内存名称（用作文件名 slug）。空或仅含空白的名称
                会被拒绝。
            content: 内存正文文本。C0/C1 控制字节（除 ``\n`` 和
                ``\t`` 外）会被剥离；正文截断至 ``MAX_ENTRY_CHARS``
                并附加可见标记。
            memory_type: user/feedback/project/reference 之一。
            description: 用于检索评分的单行描述。

        Returns:
            创建的内存文件路径。

        Raises:
            ValueError: 如果 `name` 为空或仅含空白。
        """
        # 拒绝空/仅含空白的名称，避免它们全部折叠为相同的
        # `{type}_.md` 文件名并静默互相覆盖（issue #110）。
        stripped_name = name.strip()
        if not stripped_name:
            raise ValueError("memory name must not be empty or whitespace-only")

        # 在 slug 中保留非拉丁脚本字符——将它们全部折叠为 ``_``
        # 会导致两个等长的非拉丁名称共享文件名并静默互相覆盖
        #（PR #95 + #104）。
        slug = _SLUG_DISALLOWED_RE.sub("_", stripped_name.lower())[:60]

        # 如果 slug 归一化为全下划线（仅含 emoji、仅含标点等），
        # 磁盘文件名仍会在任意两个此类名称之间冲突。追加短确定性
        # 哈希使不同输入产生不同文件（issue #110）。
        if slug.strip("_") == "":
            digest = hashlib.sha256(stripped_name.encode("utf-8")).hexdigest()[:6]
            slug = f"{slug}_{digest}" if slug else digest

        filename = f"{memory_type}_{slug}.md"
        path = self._dir / filename

        safe_name = stripped_name.replace("\n", " ").replace("\r", " ")
        safe_desc = (description or stripped_name).replace("\n", " ").replace("\r", " ")

        # 在截断（#109）之前剥离控制字节（#108），使标记基于
        # 用户可见的内容长度计算。
        clean_content = _truncate_body(_sanitize_body(content))

        frontmatter = (
            f"---\nname: {safe_name}\n"
            f"description: {safe_desc}\n"
            f"type: {memory_type}\n---\n\n"
            f"{clean_content}"
        )
        path.write_text(frontmatter, encoding="utf-8")
        self._update_index(stripped_name, filename, description or stripped_name)
        return path

    def remove(self, name: str) -> bool:
        """按名称移除内存条目。

        Args:
            name: 要移除的内存名称。

        Returns:
            如果找到并移除则返回 True。
        """
        for entry in self._scan_entries():
            if entry.title == name:
                entry.path.unlink(missing_ok=True)
                self._rebuild_index()
                return True
        return False

    def _update_index(self, title: str, filename: str, description: str) -> None:
        """在 MEMORY.md 中追加或更新条目。"""
        new_line = f"- [{title}]({filename}) — {description}"

        if self._index_path.exists():
            lines = self._index_path.read_text(encoding="utf-8").split("\n")
            updated = False
            for i, line in enumerate(lines):
                if f"[{title}]" in line:
                    lines[i] = new_line
                    updated = True
                    break
            if not updated:
                lines.append(new_line)
            text = "\n".join(lines[:MAX_INDEX_LINES])
        else:
            text = new_line

        self._index_path.write_text(text, encoding="utf-8")

    def _rebuild_index(self) -> None:
        """从所有现有条目文件重建 MEMORY.md。"""
        entries = self._scan_entries()
        lines = [f"- [{e.title}]({e.path.name}) — {e.description}" for e in entries]
        self._index_path.write_text("\n".join(lines[:MAX_INDEX_LINES]), encoding="utf-8")
