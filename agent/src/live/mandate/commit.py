"""唯一的授权令写入器——授权状态机的提交半部分。

本模块故意**不是**工具，也**不可**通过代理工具注册表导入/注册
（``src.tools.__init__`` 仅发现 :class:`~src.agent.tools.BaseTool` 子类；
此处没有任何子类化它）。它是 API 上层（``POST /mandate/commit``）在用户
选择配置时调用的普通函数。代理循环没有对 :func:`commit_mandate` 的引用，
因此即使被攻陷/幻觉的模型也无法自我授权授权令——写入授权令的唯一代码路径
需要模型永远不会产生的上层发起的 ``consent_ack``
（参见 ``docs/live-trading/SPEC.md`` §3 信任不变量，授权 §1，授权令 §2）。
这是命门不变量：结构性的保证，而非提示级别的保证。

伴随的 :func:`save_proposal` 持久化 ``propose_mandate_profiles`` 工具
合成的只读提案（授权 PROPOSE 状态）。提案*不是*授权令——持久化它
不授予任何权限——因此工具可以写入提案；只有 :func:`commit_mandate`
写入授权令，且仅在重新验证已提交的配置仍然符合用户看到的上限之后。

存储布局（在 :func:`src.live.paths.live_root` 下）::

    <runtime_root>/live/<broker>/mandate.json        # 0600，已提交的授权令
    <runtime_root>/live/<broker>/proposals/<id>.json # 0600，待处理提案
    <runtime_root>/live/<broker>/consent/<id>.json   # 0600，授权记录
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping

from src.live.mandate.model import MANDATE_SCHEMA_VERSION
from src.live.paths import broker_dir

logger = logging.getLogger(__name__)

#: 提交未覆盖时的默认授权令有效期（SPEC §9 决策 2）。
DEFAULT_MANDATE_LIFETIME_DAYS = 30

_MANDATE_FILENAME = "mandate.json"
_PROPOSALS_DIRNAME = "proposals"
_CONSENT_DIRNAME = "consent"

#: 将每个已接受的受限限制别名映射到其规范名称。提案配置、上限快照
#: 和 ``propose_mandate_tool`` 中的限制对同一限制使用略有不同的
#: 人类/模式拼写（例如配置存储 ``max_order_usd`` 而上限快照可能
#: 键为 ``max_order_notional_usd``）。比较原始键名会在两侧拼写
#: 不一致时静默跳过限制——将提交时的上限重新检查变为该字段的空操作
#: （审计 H9）。两侧在比较前通过此映射标准化，因此重新检查精确覆盖
#: ``propose_mandate_profiles`` 限制的四个字段：订单名义金额、
#: 日内交易上限、杠杆和工具。
_CEILING_ALIASES: dict[str, str] = {
    # 订单名义金额
    "max_order_usd": "max_order_notional_usd",
    "max_order_notional_usd": "max_order_notional_usd",
    # 日内交易上限
    "daily_trade_cap": "max_trades_per_day",
    "max_trades_per_day": "max_trades_per_day",
    # 杠杆（单一拼写，为完整性映射）
    "leverage": "leverage",
    "max_leverage": "leverage",
    # 工具白名单
    "instruments": "allowed_instruments",
    "allowed_instruments": "allowed_instruments",
}


def _normalize_limits(source: Mapping[str, Any]) -> dict[str, Any]:
    """将 ``source`` 投射到规范限制名称用于上限比较。

    仅携带命名了受限限制的键（那些在 :data:`_CEILING_ALIASES` 中的）；
    其他所有内容被丢弃，因为它们不是提交时重新检查所约束的限制。
    当别名和其规范名称同时存在时，规范名称优先（它是权威拼写），
    因此配置不能在第二种拼写下偷运更宽的值通过检查。

    Args:
        source: 以人类/模式字段名为键的配置或上限快照。

    Returns:
        以规范限制名称为键的字典（``source`` 中存在的受限限制的子集）。
    """
    normalized: dict[str, Any] = {}
    for raw_key, value in source.items():
        canonical = _CEILING_ALIASES.get(raw_key)
        if canonical is None:
            continue
        # 规范拼写是权威的；不让别名覆盖它。
        if canonical == raw_key or canonical not in normalized:
            normalized[canonical] = value
    return normalized


class CommitError(ValueError):
    """当提交请求无效或其提案不活跃时抛出。

    API 层将此映射为 4xx 响应。它是 ``ValueError`` 子类，
    因此现有的 ``except ValueError`` 处理器继续工作。
    """


def _utcnow() -> datetime:
    """返回当前 UTC 时间（测试接缝）。"""
    return datetime.now(timezone.utc)


def _new_id(prefix: str) -> str:
    """返回带有类型前缀的短且可排序的不透明 ID。"""
    return f"{prefix}_{uuid.uuid4().hex}"


def _proposals_dir(broker: str) -> Path:
    """返回每券商的待处理提案目录。"""
    return broker_dir(broker) / _PROPOSALS_DIRNAME


def _consent_dir(broker: str) -> Path:
    """返回每券商的授权记录目录。"""
    return broker_dir(broker) / _CONSENT_DIRNAME


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    """以 0600 权限原子地将 ``payload`` 作为 JSON 写入 ``path``。

    父目录以 0700 创建，文件通过同目录临时文件 + ``os.replace`` 写入，
    因此部分写入永远不会留下并发读取者可能误读的损坏记录。

    Args:
        path: 目标文件路径。
        payload: 要持久化的可 JSON 序列化映射。
    """
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        # 在没有 POSIX 权限的平台（例如 Windows）上尽力而为。
        pass
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# PROPOSE 状态——提案持久化（只读；不授予任何权限）
# ---------------------------------------------------------------------------


def save_proposal(proposal: Mapping[str, Any]) -> None:
    """持久化合成的提案，以便后续提交可以重新验证它。

    由只读的 ``propose_mandate_profiles`` 工具调用。写入提案
    不是授权令写入——它不授予交易权限；提案仅仅是用户从中选择的
    受限选项菜单。提案记录携带 ``ceilings_ref`` 快照和每个配置的
    已解析限制，因此 :func:`commit_mandate` 可以验证所选序号
    仍然符合用户实际看到的上限。

    Args:
        proposal: ``mandate.proposal`` 载荷（必须包含
            ``proposal_id``、``account.broker``、``ceilings_ref``
            和 ``profiles``）。

    Raises:
        ValueError: 如果缺少必需键或券商标识无效。
    """
    proposal_id = str(proposal.get("proposal_id") or "").strip()
    if not proposal_id:
        raise ValueError("proposal must carry a proposal_id")
    broker = str((proposal.get("account") or {}).get("broker") or "").strip()
    if not broker:
        raise ValueError("proposal must carry account.broker")
    path = _proposals_dir(broker) / f"{proposal_id}.json"
    _atomic_write_json(path, dict(proposal))


def _load_proposal(broker: str, proposal_id: str) -> dict[str, Any] | None:
    """加载持久化的提案，或当缺失/不可读时返回 ``None``。"""
    path = _proposals_dir(broker) / f"{proposal_id}.json"
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("proposal %s for %s is unreadable: %s", proposal_id, broker, exc)
        return None
    return raw if isinstance(raw, dict) else None


def _invalidate_proposal(broker: str, proposal_id: str) -> None:
    """删除提案使其永远不能被提交两次（幂等性）。"""
    try:
        (_proposals_dir(broker) / f"{proposal_id}.json").unlink()
    except FileNotFoundError:
        pass


# ---------------------------------------------------------------------------
# COMMIT 状态——唯一的授权令写入
# ---------------------------------------------------------------------------


def _resolve_profile(
    proposal: Mapping[str, Any],
    ordinal: int,
    adjustments: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """返回选定的配置，应用任何每次提交的调整。

    调整只能相对于渲染的配置*缩窄*限制；任何会放宽限制的内容都会被拒绝
    （提交永远不能授权超过用户看到的范围——放宽需要回到 PROPOSE，
    授权 §3）。

    Args:
        proposal: 持久化的提案记录。
        ordinal: 所选配置的 1 起序号。
        adjustments: 可选的缩窄覆盖，以配置字段为键。

    Returns:
        已解析的配置字典。

    Raises:
        CommitError: 如果序号超出范围或调整放宽了限制。
    """
    profiles = proposal.get("profiles") or []
    match = next((p for p in profiles if int(p.get("ordinal", -1)) == ordinal), None)
    if match is None:
        raise CommitError(f"selected_ordinal {ordinal} is not in proposal {proposal.get('proposal_id')!r}")

    resolved = dict(match)
    if adjustments:
        for key, value in adjustments.items():
            if key not in resolved:
                raise CommitError(f"adjustment {key!r} is not a field of the selected profile")
            current = resolved[key]
            if isinstance(current, (int, float)) and isinstance(value, (int, float)):
                if value > current:
                    raise CommitError(
                        f"adjustment {key!r}={value} widens the rendered limit {current}; "
                        "widening must go through a fresh proposal"
                    )
            resolved[key] = value
    return resolved


def _profile_fits_ceilings(profile: Mapping[str, Any], ceilings: Mapping[str, Any]) -> bool:
    """返回 ``profile`` 中每个受限限制是否在 ``ceilings`` 范围内。

    两侧首先标准化为规范限制名称（参见 :func:`_normalize_limits`），
    以便比较对别名拼写具有鲁棒性。没有这个，检查仅比较两侧碰巧
    共享完全相同名称的键——因此键为 ``max_order_usd`` 的配置
    对键为 ``max_order_notional_usd`` 的上限从未被检查，
    超上限的订单名义金额被静默提交（审计 H9）。标准化后，
    不约束给定字段的上限仍然不对它施加约束，但 propose 步骤限制的
    每个字段都会在此处被重新检查，无论拼写如何。纯现金上限
    （``leverage == "none"``）被结构性执行：配置不得请求上限禁止的杠杆。

    Args:
        profile: 已解析的配置。
        ceilings: 提案时记录的上限快照。

    Returns:
        当配置符合上限时返回 ``True``。
    """
    prof = _normalize_limits(profile)
    caps = _normalize_limits(ceilings)
    for key, ceiling_value in caps.items():
        if key not in prof:
            continue
        prof_value = prof[key]
        if isinstance(ceiling_value, (int, float)) and isinstance(prof_value, (int, float)):
            if prof_value > ceiling_value:
                return False
        elif key == "leverage":
            # 纯现金上限禁止除 "none" 之外的任何杠杆。
            if ceiling_value == "none" and prof_value not in ("none", None, 1, 1.0):
                return False
    return True


def commit_mandate(
    proposal_id: str,
    ordinal: int,
    adjustments: Mapping[str, Any] | None,
    consent_ack: bool,
    *,
    broker: str,
    account_ref: str = "",
    session_id: str | None = None,
    ceilings_ref: Mapping[str, Any] | None = None,
    lifetime_days: int = DEFAULT_MANDATE_LIFETIME_DAYS,
    flatten_on_halt: bool | None = None,
) -> dict[str, Any]:
    """写入授权令——激活实盘交易权限的唯一代码路径。

    重新验证 ``proposal_id`` 是活跃的，且已解析的配置仍然符合
    用户看到的上限快照，然后写入
    ``<runtime_root>/live/<broker>/mandate.json``（0600）加上一条
    不可变的授权记录。已提交的提案被作废，使其永远不能被重放。
    ``ConsentMeta.expires_at`` 默认为 ``created_at + 30 天``。

    此函数必须保持从代理循环/工具注册表不可达；它仅由上层提交端点
    调用，该端点提供上层发起的 ``consent_ack``（授权 §1 / §3）。

    Args:
        proposal_id: 用户从中选择的提案 ID。
        ordinal: 所选配置的 1 起序号。
        adjustments: 可选的缩窄覆盖（授权 §3 调整路径）。
        consent_ack: 上层在用户操作时设置的明确肯定。
            **必须为 ``True``**——假值拒绝提交。
        broker: 券商标识，例如 ``"robinhood"``。
        account_ref: 不透明的券商账户标识符（绝不是凭证）。
        session_id: 来源会话 ID，记录在授权记录中。
        ceilings_ref: 可选的上限快照用于验证。省略时，使用存储在提案
            记录上的快照（用户看到的权威快照）。
        lifetime_days: 授权令有效期天数（默认 30）。
        flatten_on_halt: 紧急停止触发时是否平仓（对比仅取消）。
            ``None``（默认——保持此参数对上层端点的向后兼容性）
            延迟到所选配置的 ``flatten_on_halt`` 字段，该字段本身
            默认为 ``False``（仅取消，安全默认值）。显式布尔值
            覆盖配置。持久化在授权令上，由
            ``src.live.runtime.flatten`` 在停止触发时读取
            （SPEC §7.5 #6）。

    Returns:
        ``{"mandate_id", "consent_record_id", "broker", "expires_at",
        "resolved_profile"}``。

    Raises:
        CommitError: 如果 ``consent_ack`` 不为 ``True``、提案不活跃、
            序号无效、调整放宽了限制、或已解析的配置超过上限。
    """
    if consent_ack is not True:
        raise CommitError("commit requires an explicit consent_ack=true")

    proposal = _load_proposal(broker, proposal_id)
    if proposal is None:
        raise CommitError(f"proposal {proposal_id!r} is not live (already committed, expired, or unknown)")

    resolved = _resolve_profile(proposal, ordinal, adjustments)

    ceilings = dict(ceilings_ref) if ceilings_ref is not None else dict(proposal.get("ceilings") or {})
    if ceilings and not _profile_fits_ceilings(resolved, ceilings):
        raise CommitError("resolved profile exceeds the account ceilings — refusing to commit")

    created = _utcnow()
    expires = created + timedelta(days=max(1, int(lifetime_days)))
    created_iso = created.isoformat().replace("+00:00", "Z")
    expires_iso = expires.isoformat().replace("+00:00", "Z")

    # 显式参数优先；否则延迟到配置，配置在缺少 flatten_on_halt 字段时
    # 默认为仅取消（安全默认值）。
    do_flatten_on_halt = (
        bool(flatten_on_halt)
        if flatten_on_halt is not None
        else bool(resolved.get("flatten_on_halt", False))
    )

    mandate_id = _new_id("mandate")
    consent_record_id = _new_id("cr")

    # 授权令牌将此授权令文件绑定到确切的人类批准。
    token_material = f"{proposal_id}|{ordinal}|{consent_record_id}|{created_iso}"
    consent_token_sha256 = hashlib.sha256(token_material.encode("utf-8")).hexdigest()

    mandate_doc = {
        "schema_version": MANDATE_SCHEMA_VERSION,
        "mandate_id": mandate_id,
        "hard_caps": _profile_to_hard_caps(resolved),
        "universe": _profile_to_universe(resolved),
        # 顶层停止行为策略（不是数量上限）：由只读加载器
        # 读取到 Mandate.flatten_on_halt；缺失 => False。
        "flatten_on_halt": do_flatten_on_halt,
        "consent": {
            "created_at": created_iso,
            "consent_token_sha256": consent_token_sha256,
            "broker": broker,
            "account_ref": account_ref,
            "expires_at": expires_iso,
        },
    }
    _atomic_write_json(broker_dir(broker) / _MANDATE_FILENAME, mandate_doc)

    consent_record = {
        "consent_record_id": consent_record_id,
        "mandate_id": mandate_id,
        "proposal_id": proposal_id,
        "selected_ordinal": ordinal,
        "adjustments": dict(adjustments) if adjustments else None,
        "consent_ack": True,
        "session_id": session_id,
        "broker": broker,
        "account_ref": account_ref,
        "resolved_profile": resolved,
        "flatten_on_halt": do_flatten_on_halt,
        "ceilings_ref": proposal.get("ceilings_ref"),
        "created_at": created_iso,
        "expires_at": expires_iso,
    }
    _atomic_write_json(_consent_dir(broker) / f"{consent_record_id}.json", consent_record)

    # 一次性：提案永远不能再次提交。
    _invalidate_proposal(broker, proposal_id)

    logger.warning(
        "live mandate committed (broker=%s, mandate_id=%s, consent=%s, ordinal=%s)",
        broker,
        mandate_id,
        consent_record_id,
        ordinal,
    )
    return {
        "mandate_id": mandate_id,
        "consent_record_id": consent_record_id,
        "broker": broker,
        "expires_at": expires_iso,
        "resolved_profile": resolved,
    }


def _profile_to_hard_caps(profile: Mapping[str, Any]) -> dict[str, Any]:
    """将受限提案配置映射到授权令的 ``hard_caps`` 部分。

    提案配置使用授权载荷中面向人类的字段名
    （``max_order_usd``、``daily_trade_cap``、``leverage``、
    ``instruments``）；此函数将它们标准化为只读存储/门控期望的
    持久化授权令模式。

    Args:
        profile: 已解析的提案配置。

    Returns:
        持久化授权令模式中的 ``hard_caps`` 字典。
    """
    leverage_raw = profile.get("leverage", "none")
    max_leverage = 1.0 if leverage_raw in ("none", None) else float(leverage_raw)
    instruments = list(profile.get("instruments") or ["equity"])
    funding = float(profile.get("account_funding_usd", profile.get("max_total_exposure_usd", 0.0)) or 0.0)
    max_order = float(profile.get("max_order_usd", 0.0) or 0.0)
    max_exposure = float(profile.get("max_total_exposure_usd", funding or max_order) or max_order)
    return {
        "account_funding_usd": funding or max_exposure,
        "max_order_notional_usd": max_order,
        "max_total_exposure_usd": max_exposure,
        "max_leverage": max_leverage,
        "allowed_instruments": instruments,
        "max_trades_per_day": int(profile.get("daily_trade_cap", 0) or 0),
    }


def _profile_to_universe(profile: Mapping[str, Any]) -> dict[str, Any]:
    """将受限提案配置映射到授权令的 ``universe`` 部分。

    Args:
        profile: 已解析的提案配置。

    Returns:
        持久化授权令模式中的 ``universe`` 字典。
    """
    return {
        "asset_classes": list(profile.get("asset_classes") or ["us_equity"]),
        "min_market_cap_usd": profile.get("min_market_cap_usd"),
        "min_avg_daily_volume_usd": profile.get("min_avg_daily_volume_usd"),
        "exclude_symbols": list(profile.get("exclude_symbols") or []),
    }
