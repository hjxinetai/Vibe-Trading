"""纯代码的持久化研究假设注册表。

注册表刻意保持小型：本地 JSON 存储、确定性读取，
不依赖 LLM 或实盘交易服务。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HYPOTHESIS_STATUSES = (
    "exploring",
    "testing",
    "validated",
    "rejected",
    "monitoring",
)
_STATUS_SET = set(HYPOTHESIS_STATUSES)
_ENV_PATH = "VIBE_TRADING_HYPOTHESES_PATH"
_TOKEN_RE = re.compile(r"[a-zA-Z0-9]{2,}|[\u4e00-\u9fff]")


def default_hypotheses_path() -> Path:
    """返回已配置的假设 JSON 路径。

    Returns:
        当设置了 ``VIBE_TRADING_HYPOTHESES_PATH`` 时返回环境变量覆盖路径，
        否则返回 ``~/.vibe-trading/hypotheses.json``。
    """
    override = os.environ.get(_ENV_PATH, "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".vibe-trading" / "hypotheses.json"


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _coerce_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, list):
        return [str(item) for item in value if str(item)]
    return [str(value)]


def _tokenize(text: str) -> set[str]:
    return set(_TOKEN_RE.findall(text.lower()))


def _new_hypothesis_id(title: str, created_at: str, existing_ids: set[str]) -> str:
    seed = f"{title.strip().lower()}|{created_at}"
    base = "hyp_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]
    if base not in existing_ids:
        return base
    idx = 2
    while f"{base}_{idx}" in existing_ids:
        idx += 1
    return f"{base}_{idx}"


def _validate_status(status: str) -> str:
    normalized = str(status).strip().lower()
    if normalized not in _STATUS_SET:
        allowed = ", ".join(HYPOTHESIS_STATUSES)
        raise ValueError(f"unknown hypothesis status '{status}'. Allowed: {allowed}")
    return normalized


@dataclass
class Hypothesis:
    """跨分析和回测跟踪的研究假设。

    Attributes:
        hypothesis_id: 稳定的注册表标识符。
        title: 简短的人类可读标题。
        thesis: 研究论点或依据。
        status: 生命周期状态。
        universe: 目标范围、市场或资产集。
        signal_definition: 纯文本信号逻辑。
        data_sources: 预期或已使用的数据源。
        skills: 相关的 Vibe-Trading 技能。
        run_cards: 关联的回测/运行卡片产物。
        invalidation_notes: 描述拒绝或证伪逻辑的备注。
        created_at: UTC 创建时间戳。
        updated_at: UTC 最后更新时间戳。
    """

    hypothesis_id: str
    title: str
    thesis: str
    status: str = "exploring"
    universe: str = ""
    signal_definition: str = ""
    data_sources: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    run_cards: list[dict[str, Any]] = field(default_factory=list)
    invalidation_notes: str = ""
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        """将假设序列化为纯 JSON 兼容数据。"""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Hypothesis":
        """从持久化的 JSON 数据构建假设。

        Args:
            data: 从存储加载的原始字典。

        Returns:
            解析后的假设，缺失的 MVP 字段使用默认值。
        """
        now = _utc_now()
        return cls(
            hypothesis_id=str(data.get("hypothesis_id", "")),
            title=str(data.get("title", "")),
            thesis=str(data.get("thesis", "")),
            status=_validate_status(str(data.get("status", "exploring"))),
            universe=str(data.get("universe", "")),
            signal_definition=str(data.get("signal_definition", "")),
            data_sources=_coerce_str_list(data.get("data_sources")),
            skills=_coerce_str_list(data.get("skills")),
            run_cards=list(data.get("run_cards") or data.get("backtests") or []),
            invalidation_notes=str(data.get("invalidation_notes", "")),
            created_at=str(data.get("created_at") or now),
            updated_at=str(data.get("updated_at") or data.get("created_at") or now),
        )


class HypothesisRegistry:
    """基于文件的研究假设注册表。"""

    def __init__(self, path: Path | None = None) -> None:
        """初始化注册表。

        Args:
            path: 可选的存储路径。默认为环境变量覆盖或
                ``~/.vibe-trading/hypotheses.json``。
        """
        self.path = path or default_hypotheses_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def create(
        self,
        *,
        title: str,
        thesis: str,
        status: str = "exploring",
        universe: str = "",
        signal_definition: str = "",
        data_sources: list[str] | None = None,
        skills: list[str] | None = None,
        invalidation_notes: str = "",
    ) -> Hypothesis:
        """创建并持久化新假设。

        Args:
            title: 简短的假设标题。
            thesis: 研究论点或依据。
            status: 初始生命周期状态。
            universe: 目标市场或资产范围。
            signal_definition: 信号逻辑。
            data_sources: 数据源名称。
            skills: 相关的 Vibe-Trading 技能。
            invalidation_notes: 初始证伪备注。

        Returns:
            创建的假设。

        Raises:
            ValueError: 如果 title/thesis/status 无效。
        """
        title = title.strip()
        thesis = thesis.strip()
        if not title:
            raise ValueError("title is required")
        if not thesis:
            raise ValueError("thesis is required")

        records = self.list()
        now = _utc_now()
        hyp = Hypothesis(
            hypothesis_id=_new_hypothesis_id(title, now, {h.hypothesis_id for h in records}),
            title=title,
            thesis=thesis,
            status=_validate_status(status),
            universe=universe.strip(),
            signal_definition=signal_definition.strip(),
            data_sources=_coerce_str_list(data_sources),
            skills=_coerce_str_list(skills),
            invalidation_notes=invalidation_notes.strip(),
            created_at=now,
            updated_at=now,
        )
        records.append(hyp)
        self._save(records)
        return hyp

    def update(
        self,
        hypothesis_id: str,
        *,
        title: str | None = None,
        thesis: str | None = None,
        status: str | None = None,
        universe: str | None = None,
        signal_definition: str | None = None,
        data_sources: list[str] | None = None,
        skills: list[str] | None = None,
        invalidation_notes: str | None = None,
    ) -> Hypothesis:
        """更新现有假设。

        Args:
            hypothesis_id: 注册表标识符。
            title: 可选的替换标题。
            thesis: 可选的替换论点。
            status: 可选的生命周期状态。
            universe: 可选的替换范围。
            signal_definition: 可选的替换信号定义。
            data_sources: 可选的替换数据源列表。
            skills: 可选的替换技能列表。
            invalidation_notes: 可选的替换证伪备注。

        Returns:
            更新后的假设。

        Raises:
            KeyError: 如果假设不存在。
            ValueError: 如果状态未知。
        """
        records = self.list()
        hyp = self._find_required(records, hypothesis_id)
        if title is not None:
            hyp.title = title.strip()
        if thesis is not None:
            hyp.thesis = thesis.strip()
        if status is not None:
            hyp.status = _validate_status(status)
        if universe is not None:
            hyp.universe = universe.strip()
        if signal_definition is not None:
            hyp.signal_definition = signal_definition.strip()
        if data_sources is not None:
            hyp.data_sources = _coerce_str_list(data_sources)
        if skills is not None:
            hyp.skills = _coerce_str_list(skills)
        if invalidation_notes is not None:
            hyp.invalidation_notes = invalidation_notes.strip()
        hyp.updated_at = _utc_now()
        self._save(records)
        return hyp

    def link_backtest(
        self,
        hypothesis_id: str,
        *,
        run_card_path: str = "",
        backtest_run_dir: str = "",
        metrics: dict[str, Any] | None = None,
        notes: str = "",
    ) -> Hypothesis:
        """将运行卡片或回测产物关联到假设。

        Args:
            hypothesis_id: 注册表标识符。
            run_card_path: 可选的 run_card.json 路径。
            backtest_run_dir: 可选的回测运行目录。
            metrics: 可选的指标摘要。
            notes: 可选的关联备注。

        Returns:
            更新后的假设。

        Raises:
            KeyError: 如果假设不存在。
            ValueError: 如果未提供运行卡片或运行目录。
        """
        if not run_card_path and not backtest_run_dir:
            raise ValueError("run_card_path or backtest_run_dir is required")
        records = self.list()
        hyp = self._find_required(records, hypothesis_id)
        hyp.run_cards.append({
            "run_card_path": run_card_path,
            "backtest_run_dir": backtest_run_dir,
            "metrics": metrics or {},
            "notes": notes,
            "linked_at": _utc_now(),
        })
        hyp.updated_at = _utc_now()
        self._save(records)
        return hyp

    def search(
        self,
        *,
        query: str = "",
        status: str | None = None,
        limit: int = 10,
    ) -> list[Hypothesis]:
        """按文本和/或状态搜索假设。

        Args:
            query: 对标题、论点、范围、信号、数据源、技能、备注
                和链接的文本查询。
            status: 可选的状态筛选。
            limit: 最大结果数。

        Returns:
            按得分排序后按最近更新排序的匹配假设。

        Raises:
            ValueError: 如果状态未知。
        """
        status_filter = _validate_status(status) if status else None
        query_tokens = _tokenize(query)
        scored: list[tuple[int, Hypothesis]] = []
        for hyp in self.list():
            if status_filter and hyp.status != status_filter:
                continue
            haystack = json.dumps(hyp.to_dict(), ensure_ascii=False, sort_keys=True)
            if not query_tokens:
                score = 1
            else:
                hay_tokens = _tokenize(haystack)
                score = len(query_tokens & hay_tokens)
            if score > 0:
                scored.append((score, hyp))
        scored.sort(key=lambda item: (item[0], item[1].updated_at), reverse=True)
        return [hyp for _, hyp in scored[: max(1, min(int(limit), 100))]]

    def list(self) -> list[Hypothesis]:
        """从存储加载所有假设。"""
        if not self.path.exists():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid hypotheses storage JSON: {self.path}") from exc
        if not isinstance(raw, list):
            raise ValueError("hypotheses storage must contain a JSON list")
        return [Hypothesis.from_dict(item) for item in raw if isinstance(item, dict)]

    def _save(self, records: list[Hypothesis]) -> None:
        payload = [hyp.to_dict() for hyp in sorted(records, key=lambda h: h.created_at)]
        tmp_path = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        tmp_path.replace(self.path)

    @staticmethod
    def _find_required(records: list[Hypothesis], hypothesis_id: str) -> Hypothesis:
        for hyp in records:
            if hyp.hypothesis_id == hypothesis_id:
                return hyp
        raise KeyError(f"hypothesis not found: {hypothesis_id}")
