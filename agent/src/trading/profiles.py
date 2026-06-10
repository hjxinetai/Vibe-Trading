"""交易连接器配置文件注册表和已选配置文件存储。"""

from __future__ import annotations

import json
from pathlib import Path

from src.config.paths import get_runtime_root
from src.trading.connectors.ibkr.profiles import IBKR_PROFILES
from src.trading.connectors.robinhood.profiles import ROBINHOOD_PROFILES
from src.trading.types import TradingProfile

CONFIG_FILENAME = "trading-connections.json"
DEFAULT_PROFILE_ID = "ibkr-paper-local"

BUILTIN_PROFILES: tuple[TradingProfile, ...] = (
    *IBKR_PROFILES,
    *ROBINHOOD_PROFILES,
)


def config_path() -> Path:
    """返回交易连接器配置路径。"""
    return get_runtime_root() / CONFIG_FILENAME


def list_profiles() -> list[TradingProfile]:
    """返回内置的交易连接器配置文件。"""
    return list(BUILTIN_PROFILES)


def profile_by_id(profile_id: str | None = None) -> TradingProfile:
    """解析配置文件ID或已保存的选定配置文件。

    参数:
        profile_id: 可选的显式配置文件ID。

    返回:
        匹配的配置文件。

    异常:
        ValueError: 如果配置文件ID未知。
    """
    target = (profile_id or load_selected_profile_id()).strip().lower()
    for profile in BUILTIN_PROFILES:
        if profile.id == target:
            return profile
    raise ValueError(f"unknown trading connector profile: {target}")


def load_selected_profile_id() -> str:
    """加载已选定的交易配置文件ID。"""
    path = config_path()
    if not path.exists():
        return DEFAULT_PROFILE_ID
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return DEFAULT_PROFILE_ID
    selected = str(payload.get("selected_profile") or DEFAULT_PROFILE_ID).strip().lower()
    return selected or DEFAULT_PROFILE_ID


def save_selected_profile_id(profile_id: str) -> Path:
    """持久化已选定的交易配置文件ID。"""
    profile = profile_by_id(profile_id)
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"selected_profile": profile.id}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return path
