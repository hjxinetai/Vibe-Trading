"""Robinhood订单意图提取器（SPEC.md 授权委托执行 §4）。

将Robinhood的 ``place_order`` 工具关键字参数映射到规范化的
:class:`~src.live.enforcement.OrderIntent`。针对冻结的Robinhood
目录固定：唯一的下单WRITE工具是 ``place_order``（``cancel_order``
是WRITE但不是*下单操作*——它不携带需要执行的名义金额/数量，
因此在此不作为订单意图工具）。

``place_order`` 通过 ``symbol`` + ``side`` 加上恰好一个（或防御性处理两个）
``notional_usd`` / ``quantity``（``dollar_amount`` 作为名义金额别名）来确定大小。
提取器映射这些具体字段，并在任何缺失或模糊时返回 ``None``
（→ DENY）——它从不猜测，因此门控默认为安全状态。未知的额外键被忽略。
当名义金额和数量同时存在时，提取器会同时暴露两者；门控将它们
协调为较大的执行名义金额（关闭名义金额+数量绕过漏洞）。
"""

from __future__ import annotations

from src.live.enforcement import OrderIntent
from src.live.mandate.model import InstrumentType

#: 此提取器识别为下单操作的远程工具名称。冻结为
#: 规范目录：``place_order`` 是唯一的下单WRITE工具
#: （``cancel_order`` 不携带需要确定大小的订单意图）。
_ORDER_TOOLS = frozenset({"place_order"})

#: 接受的方向拼写 → 规范化的 ``"buy"`` / ``"sell"``。
_SIDE_ALIASES = {
    "buy": "buy",
    "b": "buy",
    "long": "buy",
    "sell": "sell",
    "s": "sell",
    "short": "sell",
}

#: 券商工具类型拼写 → :class:`InstrumentType`。
_INSTRUMENT_ALIASES = {
    "equity": InstrumentType.EQUITY,
    "stock": InstrumentType.EQUITY,
    "stocks": InstrumentType.EQUITY,
    "etf": InstrumentType.ETF,
    "option": InstrumentType.OPTION,
    "options": InstrumentType.OPTION,
    "crypto": InstrumentType.CRYPTO,
    "cryptocurrency": InstrumentType.CRYPTO,
}

#: 名义金额路径的订单大小键（``dollar_amount`` 是Robinhood
#: 基于美元的订单字段；``notional_usd`` 是规范化名称）。
_NOTIONAL_KEYS = ("notional_usd", "notional", "dollar_amount", "amount")

#: 股票/合约/币种数量路径的订单大小键。
_QUANTITY_KEYS = ("quantity", "qty", "shares", "units")


def extract_order_intent(remote_name: str, kwargs: dict) -> OrderIntent | None:
    """将Robinhood ``place_order`` 关键字参数解析为规范化的 :class:`OrderIntent`。

    当工具不是已识别的下单工具、必需字段缺失或字段模糊/无效时，
    返回 ``None``（→ DENY）。从不猜测；未知的额外键被忽略。

    参数:
        remote_name: 券商未加前缀的远程工具名称（例如
            ``"place_order"``）。
        kwargs: 代理传递给下单工具的原始工具调用参数。

    返回:
        规范化的 :class:`OrderIntent`，或当订单无法无歧义解析时返回 ``None``。
    """
    if remote_name not in _ORDER_TOOLS:
        return None
    if not isinstance(kwargs, dict):
        return None

    symbol = _extract_symbol(kwargs)
    if symbol is None:
        return None

    side = _extract_side(kwargs)
    if side is None:
        return None

    instrument = _extract_instrument(kwargs)
    if instrument is None:
        return None

    notional, quantity = _extract_size(kwargs)
    # 需要名义金额/数量中的至少一个来确定订单大小。两者同时存在是
    # 允许的并会被暴露——门控将协调为较大的执行名义金额。
    if notional is None and quantity is None:
        return None

    return OrderIntent(
        symbol=symbol,
        side=side,
        notional_usd=notional,
        quantity=quantity,
        instrument_type=instrument,
    )


def _extract_symbol(kwargs: dict) -> str | None:
    """返回规范化的大写代码，缺失时返回 ``None``。"""
    for key in ("symbol", "ticker", "instrument"):
        value = kwargs.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip().upper()
    return None


def _extract_side(kwargs: dict) -> str | None:
    """返回规范化的 ``"buy"`` / ``"sell"``，模糊时返回 ``None``。"""
    for key in ("side", "action", "direction"):
        value = kwargs.get(key)
        if isinstance(value, str):
            normalized = _SIDE_ALIASES.get(value.strip().lower())
            if normalized is not None:
                return normalized
    return None


def _extract_instrument(kwargs: dict) -> InstrumentType | None:
    """返回映射的 :class:`InstrumentType`，缺失/未知时返回 ``None``。

    缺失/未知的工具类型是模糊的 → DENY（失败关闭），从不使用静默默认值。
    """
    for key in ("instrument_type", "asset_class", "type", "instrument_class"):
        value = kwargs.get(key)
        if isinstance(value, str):
            mapped = _INSTRUMENT_ALIASES.get(value.strip().lower())
            if mapped is not None:
                return mapped
    return None


def _extract_size(kwargs: dict) -> tuple[float | None, float | None]:
    """返回 ``(notional_usd, quantity)``，各自解析或为 ``None``。

    两者都可能返回非 ``None``（名义金额+数量订单）；门控将协调它们。
    存在键的无效值会导致该路径返回 ``None``（→ 如果没有其他方式确定
    订单大小，则下游失败关闭）。
    """
    notional = _first_positive_float(kwargs, _NOTIONAL_KEYS)
    quantity = _first_positive_float(kwargs, _QUANTITY_KEYS)
    return notional, quantity


def _first_positive_float(kwargs: dict, keys: tuple[str, ...]) -> float | None:
    """返回第一个存在键的值作为正浮点数，否则返回 ``None``。"""
    for key in keys:
        if key in kwargs:
            try:
                value = float(kwargs[key])
            except (TypeError, ValueError):
                return None
            if value != value or value <= 0:  # NaN或非正数
                return None
            return value
    return None
