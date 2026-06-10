"""SkillsLoader：从 skills/ 目录加载场景指南。

采用渐进式披露：
- 系统提示仅注入一行摘要（get_descriptions）。
- 完整文档按需加载（get_content，由 load_skill 工具调用）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class Skill:
    """单个技能定义。

    属性：
        name：技能名称。
        description：技能描述。
        category：用于分组显示的技能类别。
        body：SKILL.md 正文文本。
        dir_path：技能目录路径（用于按需加载辅助文件）。
        metadata：解析后的 frontmatter 元数据。
    """

    name: str
    description: str = ""
    category: str = "other"
    body: str = ""
    dir_path: Optional[Path] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def load_support_file(self, filename: str) -> Optional[str]:
        """按需加载辅助文件。

        参数：
            filename：文件名（如 examples.md）。

        返回：
            文件内容或 None。
        """
        if not self.dir_path:
            return None
        path = self.dir_path / filename
        if not path.exists():
            return None
        try:
            return path.read_text(encoding="utf-8")
        except Exception:
            return None


from src.agent.frontmatter import parse_frontmatter as _parse_frontmatter  # 共享工具函数


def _load_skill_dir(dir_path: Path) -> Optional[Skill]:
    """从目录加载技能。

    参数：
        dir_path：技能目录路径（必须包含 SKILL.md）。

    返回：
        Skill 实例或 None。
    """
    skill_file = dir_path / "SKILL.md"
    if not skill_file.exists():
        return None
    try:
        text = skill_file.read_text(encoding="utf-8")
    except Exception:
        return None

    meta, body = _parse_frontmatter(text)
    name = meta.get("name", dir_path.name)
    if not name:
        return None

    return Skill(
        name=name,
        description=meta.get("description", ""),
        category=meta.get("category", "other"),
        body=body,
        dir_path=dir_path,
        metadata=meta,
    )


USER_SKILLS_DIR = Path.home() / ".vibe-trading" / "skills" / "user"


class SkillsLoader:
    """从内置 skills/ 目录和用户技能目录加载技能。

    属性：
        skills：已加载的技能列表（内置 + 用户创建）。
    """

    def __init__(self, skills_dir: Optional[Path] = None,
                 user_skills_dir: Optional[Path] = None) -> None:
        """初始化 SkillsLoader。

        参数：
            skills_dir：内置技能目录路径；默认为 agent/skills/。
            user_skills_dir：用户创建的技能目录；默认为 ~/.vibe-trading/skills/user/。
        """
        self.skills_dir = skills_dir or Path(__file__).resolve().parents[1] / "skills"
        self._user_skills_dir = user_skills_dir or USER_SKILLS_DIR
        self.skills: List[Skill] = []
        self._load()

    def _load(self) -> None:
        """从用户目录和内置目录加载所有技能子目录。

        用户技能优先加载，以便覆盖同名内置技能
       （例如 patch_skill 复制并修改内置技能后）。
        """
        seen_names: set[str] = set()
        for directory in (self._user_skills_dir, self.skills_dir):
            if not directory or not directory.exists():
                continue
            for path in sorted(directory.iterdir()):
                if path.is_dir() and (path / "SKILL.md").exists():
                    skill = _load_skill_dir(path)
                    if skill and skill.name not in seen_names:
                        self.skills.append(skill)
                        seen_names.add(skill.name)

    # 类别的显示顺序（未列出的类别排在末尾）。
    _CATEGORY_ORDER = [
        "data-source", "strategy", "analysis", "asset-class",
        "crypto", "flow", "tool", "other",
    ]

    def get_descriptions(self) -> str:
        """返回按类别分组的技能，用于系统提示。

        返回：
            带类别标题的分组技能列表。
        """
        if not self.skills:
            return "(no skills)"

        groups: Dict[str, List[Skill]] = {}
        for skill in self.skills:
            groups.setdefault(skill.category, []).append(skill)

        ordered_cats = [c for c in self._CATEGORY_ORDER if c in groups]
        ordered_cats += [c for c in sorted(groups) if c not in ordered_cats]

        lines: List[str] = []
        for cat in ordered_cats:
            lines.append(f"\n### {cat}")
            for skill in groups[cat]:
                lines.append(f"  - {skill.name}: {skill.description}")
        return "\n".join(lines)

    def get_content(self, name: str) -> str:
        """返回技能的完整文档（由 load_skill 工具使用）。

        对于会话中途创建的用户技能，回退到磁盘查找。

        参数：
            name：技能名称。

        返回：
            XML 包裹的完整技能文档，或错误消息。
        """
        for skill in self.skills:
            if skill.name == name:
                return f'<skill name="{name}">\n{skill.body}\n</skill>'

        # 回退：检查磁盘上的用户技能目录（会话中途创建的技能）
        if self._user_skills_dir:
            skill = _load_skill_dir(self._user_skills_dir / name)
            if skill:
                self.skills.append(skill)
                return f'<skill name="{name}">\n{skill.body}\n</skill>'

        available = ", ".join(s.name for s in self.skills)
        return f"Error: Unknown skill '{name}'. Available: {available}"
