"""只读授权令加载器。

本模块仅暴露一个公共函数 :func:`load_mandate`。故意不提供
``save_mandate`` / ``set_mandate``——此处或任何可被代理循环导入/注册为工具的
模块中都没有——授权令写入仅在授权 UX 提交路径
（``src.live.mandate.commit``，由独立包拥有）中发生，该路径从
``loop.py`` / ``worker.py`` / 任何 ``BaseTool.execute()`` 均不可达。
这镜像了 #142 swarm 配置信任模板：受保护文件在启动时从固定的用户侧路径
解析，从不从调用者输入、代理工具参数或会话 ``variables`` 解析
（参见 ``docs/live-trading/SPEC.md`` §3 信任不变量，授权令 §2）。

加载是故障闭合的：缺失文件、格式错误的 JSON 或结构无效的记录
产生 ``None``，以便执行门控（P5）拒绝所有订单，而不是猜测未识别的合约。
``schema_version`` 按原样解析并返回；门控将其与
:data:`~src.live.mandate.model.MANDATE_SCHEMA_VERSION` 比较，
在不匹配时故障闭合（因此未知未来版本在门控处暴露，而非在此处静默强制转换）。
"""

from __future__ import annotations

import json
import logging

from src.live.mandate.model import (
    AssetClass,
    ConsentMeta,
    HardCaps,
    InstrumentType,
    Mandate,
    UniverseConstraint,
)
from src.live.paths import broker_dir

logger = logging.getLogger(__name__)

_MANDATE_FILENAME = "mandate.json"


def load_mandate(broker: str) -> Mandate | None:
    """从受保护存储加载 ``broker`` 的已提交授权令。

    读取 ``<runtime_root>/live/<broker>/mandate.json``（由授权提交路径
    以 0600 写入）。解析严格且故障闭合：任何缺失文件、不可读文件、
    格式错误的 JSON 或结构无效的记录返回 ``None``，以便门控拒绝。
    ``expires_at`` 和 ``schema_version`` 按原样传递供门控评估。

    Args:
        broker: 券商标识，例如 ``"robinhood"``。

    Returns:
        已提交的 :class:`~src.live.mandate.model.Mandate`，或当没有有效
        授权令时返回 ``None``。
    """
    path = broker_dir(broker) / _MANDATE_FILENAME
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("live mandate for %s is unreadable/invalid JSON: %s", broker, exc)
        return None
    try:
        return _parse_mandate(raw)
    except (KeyError, TypeError, ValueError) as exc:
        logger.warning("live mandate for %s failed structural validation: %s", broker, exc)
        return None


def _parse_mandate(raw: object) -> Mandate:
    """从解码后的 JSON 对象构建 :class:`Mandate`（严格）。

    Raises:
        KeyError: 缺少必需字段。
        TypeError: ``raw``（或嵌套部分）不是对象。
        ValueError: 枚举值或数字字段无法解析。
    """
    if not isinstance(raw, dict):
        raise TypeError("mandate root must be a JSON object")

    caps = _require_dict(raw["hard_caps"], "hard_caps")
    universe = _require_dict(raw["universe"], "universe")
    consent = _require_dict(raw["consent"], "consent")

    hard_caps = HardCaps(
        account_funding_usd=float(caps["account_funding_usd"]),
        max_order_notional_usd=float(caps["max_order_notional_usd"]),
        max_total_exposure_usd=float(caps["max_total_exposure_usd"]),
        max_leverage=float(caps["max_leverage"]),
        allowed_instruments=tuple(
            InstrumentType(value) for value in caps["allowed_instruments"]
        ),
        max_trades_per_day=int(caps["max_trades_per_day"]),
    )
    universe_constraint = UniverseConstraint(
        asset_classes=tuple(AssetClass(value) for value in universe["asset_classes"]),
        min_market_cap_usd=_opt_float(universe["min_market_cap_usd"]),
        min_avg_daily_volume_usd=_opt_float(universe["min_avg_daily_volume_usd"]),
        exclude_symbols=tuple(str(value) for value in universe["exclude_symbols"]),
    )
    consent_meta = ConsentMeta(
        created_at=str(consent["created_at"]),
        consent_token_sha256=str(consent["consent_token_sha256"]),
        broker=str(consent["broker"]),
        account_ref=str(consent["account_ref"]),
        expires_at=str(consent["expires_at"]),
    )
    return Mandate(
        schema_version=int(raw["schema_version"]),
        hard_caps=hard_caps,
        universe=universe_constraint,
        consent=consent_meta,
        # 可选的每授权令停止行为标志（SPEC §7.5 #6）。旧 mandate.json
        # 缺少此字段 → False（仅取消，安全默认值），保持读取的向后兼容性。
        # 由 src.live.runtime.flatten 在停止触发时读取。
        flatten_on_halt=bool(raw.get("flatten_on_halt", False)),
    )


def _require_dict(value: object, field: str) -> dict:
    """返回 ``value`` 作为字典，或抛出命名 ``field`` 的 ``TypeError``。"""
    if not isinstance(value, dict):
        raise TypeError(f"mandate field {field!r} must be a JSON object")
    return value


def _opt_float(value: object) -> float | None:
    """将可选数字字段强制转换为 ``float | None``。"""
    return None if value is None else float(value)
