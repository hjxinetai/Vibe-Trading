"""影子账户持久化（~/.vibe-trading/shadow_accounts/）。

布局:
    ~/.vibe-trading/shadow_accounts/<shadow_id>.json   ShadowProfile
    ~/.vibe-trading/shadow_runs/<shadow_id>/           回测运行目录
    ~/.vibe-trading/shadow_reports/<shadow_id>.pdf     渲染的报告
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.shadow_account.models import ShadowProfile, ShadowRule


def _root() -> Path:
    """返回影子账户根目录（自动创建）。"""
    root = Path.home() / ".vibe-trading"
    root.mkdir(parents=True, exist_ok=True)
    return root


def profiles_dir() -> Path:
    d = _root() / "shadow_accounts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def runs_dir(shadow_id: str) -> Path:
    d = _root() / "shadow_runs" / shadow_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def reports_dir() -> Path:
    d = _root() / "shadow_reports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def new_shadow_id() -> str:
    """生成新的shadow_id。"""
    return f"shadow_{uuid.uuid4().hex[:8]}"


def hash_journal(journal_path: Path | str) -> str:
    """对原始日志字节进行SHA1哈希，用于幂等提取。"""
    p = Path(journal_path)
    h = hashlib.sha1()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def now_iso() -> str:
    """UTC ISO8601时间戳（秒精度）。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def save_profile(profile: ShadowProfile) -> Path:
    """将ShadowProfile持久化为JSON到磁盘。"""
    path = profiles_dir() / f"{profile.shadow_id}.json"
    path.write_text(
        json.dumps(profile.to_dict(), ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    return path


def load_profile(shadow_id: str) -> ShadowProfile:
    """从磁盘加载ShadowProfile。

    异常:
        FileNotFoundError: 没有该ID的配置文件。
    """
    path = profiles_dir() / f"{shadow_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"Shadow profile not found: {shadow_id}")
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    rules = tuple(
        ShadowRule(
            rule_id=r["rule_id"],
            human_text=r["human_text"],
            entry_condition=r["entry_condition"],
            exit_condition=r["exit_condition"],
            holding_days_range=tuple(r["holding_days_range"]),
            support_count=r["support_count"],
            coverage_rate=r["coverage_rate"],
            sample_trades=tuple(r["sample_trades"]),
            weight=r.get("weight", 1.0),
        )
        for r in data["rules"]
    )
    return ShadowProfile(
        shadow_id=data["shadow_id"],
        created_at=data["created_at"],
        journal_hash=data["journal_hash"],
        source_market=data["source_market"],
        profitable_roundtrips=data["profitable_roundtrips"],
        total_roundtrips=data["total_roundtrips"],
        date_range=tuple(data["date_range"]),
        profile_text=data["profile_text"],
        rules=rules,
        preferred_markets=tuple(data["preferred_markets"]),
        typical_holding_days=tuple(data["typical_holding_days"]),
    )


def find_by_journal_hash(journal_hash: str) -> ShadowProfile | None:
    """返回共享此journal_hash的最新配置文件，否则返回None。"""
    latest: ShadowProfile | None = None
    for path in profiles_dir().glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if data.get("journal_hash") != journal_hash:
            continue
        candidate = load_profile(data["shadow_id"])
        if latest is None or candidate.created_at > latest.created_at:
            latest = candidate
    return latest
