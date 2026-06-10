"""``propose_mandate_profiles`` — 授权同意的只读 PROPOSE 半程。

当用户表达实盘交易意图（或授权额度违规需要扩展选项时），Agent 调用此工具。
它合成 2-4 个编号的候选授权配置文件，**每个都钳制在账户上限内**，
因此即使最激进的选项也不会请求超过券商允许的额度，持久化提案以便
界面提交端点可以重新验证，并返回 ``mandate.proposal`` 载荷（授权 §1 格式）。

设计上为只读：它写入的是 *提案*（一组钳制选项的菜单），
而非授权。持久化提案不授予任何交易权限 — 只有界面侧的
:func:`src.live.mandate.commit.commit_mandate`（Agent 循环无法触及）
才会写入授权，且仅在重新验证所选配置文件仍符合用户看到的上限之后。
这是结构性的"Agent 提议，用户决定"保证
（``docs/live-trading/SPEC.md`` §3，授权 §1）。
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from src.agent.tools import BaseTool
from src.live.mandate.commit import _normalize_limits, save_proposal

#: 当调用方未提供显式配置文件时合成的有序配置模板。
#: 每个都是资金上限的分数，因此始终向下钳制。
_PROFILE_TEMPLATES: tuple[dict[str, Any], ...] = (
    {"ordinal": 1, "label": "稳健", "order_fraction": 0.05, "daily_trade_cap": 2,
     "notes": "Smallest clips, fewest trades — capital-preservation tilt."},
    {"ordinal": 2, "label": "均衡", "order_fraction": 0.15, "daily_trade_cap": 5,
     "notes": "Moderate sizing, cash-only."},
    {"ordinal": 3, "label": "激进", "order_fraction": 0.30, "daily_trade_cap": 10,
     "notes": "Largest clips this account allows — still cash-only."},
)


class ProposeMandateProfilesTool(BaseTool):
    """合成钳制的有界自主授权配置文件供用户选择。

    只读：返回 ``mandate.proposal`` 载荷并持久化以供后续提交。
    永远不写入授权。
    """

    name = "propose_mandate_profiles"
    description = (
        "Propose 2-4 numbered bounded-autonomy live-trading mandate profiles for "
        "the user to pick from, each clamped to the account's hard ceilings. "
        "READ-ONLY: it returns options and does NOT activate any mandate — the "
        "user must explicitly commit one through the surface. Call this when the "
        "user expresses a live-trading intent, or (with reauth_for set) when an "
        "order breached the active mandate and the user may want to widen it."
    )
    parameters = {
        "type": "object",
        "properties": {
            "broker": {
                "type": "string",
                "description": "Broker key, e.g. 'robinhood'.",
            },
            "intent": {
                "type": "string",
                "description": "Normalized user intent, e.g. 'aggressive tech, ~$5000'.",
            },
            "ceilings": {
                "type": "object",
                "description": (
                    "Account hard-ceiling snapshot the profiles are clamped to "
                    "(e.g. account_funding_usd, max_total_exposure_usd, leverage, "
                    "instruments). Every proposed profile is bounded by these; the "
                    "tool can only clamp DOWN, never up."
                ),
            },
            "session_id": {
                "type": "string",
                "description": "Originating session id (echoed into the payload).",
            },
            "reauth_for": {
                "type": "object",
                "description": (
                    "Optional breach seed: when an order breached a quantitative "
                    "limit, pass {'breach_id', 'limit', 'attempted_value'} to bias "
                    "the proposed widening options. Still clamped to ceilings."
                ),
            },
            "flatten_on_halt": {
                "type": "boolean",
                "description": (
                    "Per-mandate opt-in: when true, a kill-switch trip flattens "
                    "open positions (submits closing orders) in addition to "
                    "cancelling resting orders. Defaults to false (cancel-only — "
                    "the safe default). Stamped onto every proposed profile so the "
                    "user's choice is carried through to commit (SPEC §7.5 #6)."
                ),
            },
        },
        "required": ["broker", "ceilings"],
    }
    repeatable = True
    is_readonly = True

    def execute(self, **kwargs: Any) -> str:
        """合成、持久化并返回 ``mandate.proposal`` 载荷。

        Args:
            **kwargs: 必须包含 ``broker`` 和 ``ceilings``；可选 ``intent``、
                ``session_id``、``reauth_for``、``flatten_on_halt``。

        Returns:
            ``mandate.proposal`` 载荷的 JSON 字符串，或错误信封。
        """
        broker = str(kwargs.get("broker") or "").strip().lower()
        if not broker:
            return json.dumps({"status": "error", "error": "broker is required"}, ensure_ascii=False)
        ceilings = kwargs.get("ceilings")
        if not isinstance(ceilings, dict):
            return json.dumps(
                {"status": "error", "error": "ceilings (object) is required"},
                ensure_ascii=False,
            )

        intent = str(kwargs.get("intent") or "").strip()
        session_id = kwargs.get("session_id")
        reauth_for = kwargs.get("reauth_for") if isinstance(kwargs.get("reauth_for"), dict) else None
        flatten_on_halt = bool(kwargs.get("flatten_on_halt", False))

        try:
            profiles = self._synthesize_profiles(ceilings, reauth_for, flatten_on_halt)
        except (TypeError, ValueError) as exc:
            return json.dumps(
                {"status": "error", "error": f"invalid ceilings: {exc}"},
                ensure_ascii=False,
            )

        proposal_id = f"mp_{uuid.uuid4().hex}"
        payload: dict[str, Any] = {
            "type": "mandate.proposal",
            "proposal_id": proposal_id,
            "session_id": session_id,
            "intent_normalized": intent,
            "account": {
                "broker": broker,
                "type": self._account_type(ceilings),
                "funded_by": "user",
            },
            "ceilings_ref": str(ceilings.get("ceilings_ref") or f"caps_{uuid.uuid4().hex}"),
            # 完整快照存储在记录上，以便提交时重新验证解析后的配置文件
            # 与用户当时看到的内容一致。
            "ceilings": dict(ceilings),
            "profiles": profiles,
            "funding_note": (
                "Funding is set by YOU inside the broker's dedicated trading "
                "account; the agent cannot move money."
            ),
            "halt_note": "随时一句『停』= kill switch, halts everything instantly.",
        }
        if reauth_for is not None:
            payload["reauth_for"] = reauth_for

        try:
            save_proposal(payload)
        except ValueError as exc:
            return json.dumps(
                {"status": "error", "error": f"could not persist proposal: {exc}"},
                ensure_ascii=False,
            )

        return json.dumps(payload, ensure_ascii=False)

    def _synthesize_profiles(
        self,
        ceilings: dict[str, Any],
        reauth_for: dict[str, Any] | None,
        flatten_on_halt: bool = False,
    ) -> list[dict[str, Any]]:
        """构建 2-4 个编号配置文件，每个限制都钳制到 ``ceilings``。

        Args:
            ceilings: 账户硬上限快照。
            reauth_for: 可选的违规种子，用于偏移扩展选项。
            flatten_on_halt: 每个授权的平仓选项，盖章到每个配置文件
                （默认 ``False`` == 仅取消）。

        Returns:
            钳制后的配置文件字典列表（授权 §1 格式）。
        """
        # 通过与提交时上限重新检查使用的相同规范别名映射读取四个钳制限制，
        # 以确保提议和提交在哪个上限约束哪个字段上达成一致，
        # 无论快照的拼写方式如何
        # （max_order_usd vs max_order_notional_usd、daily_trade_cap vs
        # max_trades_per_day、instruments vs allowed_instruments）。
        # 否则提议可能按一种拼写钳制，而提交按另一种拼写重新检查 —
        # 审计 H9 不匹配。
        canon = _normalize_limits(ceilings)
        funding = float(ceilings.get("account_funding_usd", ceilings.get("max_total_exposure_usd", 0.0)) or 0.0)
        ceil_order = canon.get("max_order_notional_usd")
        ceil_order = float(ceil_order) if ceil_order is not None else None
        ceil_exposure = ceilings.get("max_total_exposure_usd")
        ceil_exposure = float(ceil_exposure) if ceil_exposure is not None else funding
        ceil_daily = canon.get("max_trades_per_day")
        ceil_daily = int(ceil_daily) if ceil_daily is not None else None
        instruments = list(canon.get("allowed_instruments") or ["equity"])
        universe = ceilings.get("universe") or ["AAPL", "MSFT", "NVDA", "GOOGL"]
        # 杠杆始终钳制到上限；默认为纯现金。
        leverage = canon.get("leverage", "none")

        # 重新授权种子将顶部选项推向违规级别，仍然钳制：
        # 我们永远不会提议超过上限的值。
        bias = 1.0
        if reauth_for is not None:
            attempted = reauth_for.get("attempted_value")
            if isinstance(attempted, (int, float)) and ceil_order:
                bias = min(1.0, max(bias, float(attempted) / ceil_order))

        profiles: list[dict[str, Any]] = []
        for tpl in _PROFILE_TEMPLATES:
            raw_order = funding * tpl["order_fraction"] * bias
            max_order = round(raw_order, 2)
            if ceil_order is not None:
                max_order = min(max_order, ceil_order)
            daily = tpl["daily_trade_cap"]
            if ceil_daily is not None:
                daily = min(daily, ceil_daily)
            profile = {
                "ordinal": tpl["ordinal"],
                "label": tpl["label"],
                "universe": universe,
                "max_order_usd": max_order,
                "max_total_exposure_usd": ceil_exposure,
                "daily_trade_cap": daily,
                "leverage": leverage,
                "instruments": instruments,
                "flatten_on_halt": flatten_on_halt,
                "notes": tpl["notes"],
            }
            profiles.append(profile)
        return profiles

    @staticmethod
    def _account_type(ceilings: dict[str, Any]) -> str:
        """返回账户类型标签（除非上限允许杠杆，否则为 'cash'）。"""
        leverage = ceilings.get("leverage", "none")
        return "cash" if leverage in ("none", None, 1, 1.0) else "margin"
