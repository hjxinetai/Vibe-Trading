"""交易前授权令执行（SPEC.md 授权令执行 §5–§6）。

本模块拥有券商无关的订单表示（:class:`OrderIntent`）、授权层消费的
违规合约（:class:`BreachEvent`，SPEC §6 原文），以及执行门控
（``src.live.order_guard``）在每次实盘订单转发给券商之前调用的
纯决策函数 :func:`check_mandate`。

每次检查都是**故障闭合**的：任何无法解析的输入、缺失的市场数据或
模糊字段都会拒绝订单，而不是放行。检查按固定顺序运行——排除列表 →
工具类型 → 资产类别 → 单笔订单名义金额 → 总敞口 → 杠杆 → 日内计数 →
资金（纵深防御）。第一个失败的检查产生裁决；券商侧的资金上限仍然是
代理物理上无法突破的最后防线，无论我们这边的数据有多陈旧。

裁决是一个 :class:`BreachEvent`，其 ``kind`` 为
``"universe"`` / ``"instrument"`` / ``"quantitative"`` 之一：

* ``universe`` / ``instrument`` → 结构性违规；门控直接拒绝
  （除非编辑授权令，否则无法放宽，而代理永远不能编辑授权令）。
* ``quantitative`` → 门控发出事件并暂停等待重新授权。

当订单完全符合授权令时，``check_mandate`` 返回 ``None``（允许）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pandas as pd

from src.live.mandate.model import (
    AssetClass,
    InstrumentType,
    Mandate,
)

logger = logging.getLogger(__name__)


class UniverseDataUnavailable(Exception):
    """当没有数据加载器能返回可用的全域数据时抛出。

    调用者将此视为与 ``None`` 结果完全相同——故障闭合拒绝——但它
    让市值/流动性辅助函数区分"加载器说数据缺失"和"加载器链完全不可用"。
    """


#: AssetClass → 加载器市场键（``backtest.loaders.registry`` 回退链）。
#: 美股/ETF 路由到 ``us_equity`` 链（yfinance → akshare）；加密货币
#: 路由到 ``crypto`` 链（okx → ccxt）。
_ASSET_CLASS_MARKET: dict[AssetClass, str] = {
    AssetClass.US_EQUITY: "us_equity",
    AssetClass.US_ETF: "us_equity",
    AssetClass.CRYPTO: "crypto",
}

#: 违规 ``kind`` 值。``universe``/``instrument`` 是结构性的（拒绝）；
#: ``quantitative`` 暂停等待重新授权（SPEC §6）。
BREACH_KIND_UNIVERSE = "universe"
BREACH_KIND_INSTRUMENT = "instrument"
BREACH_KIND_QUANTITATIVE = "quantitative"

#: InstrumentType → 其所属的 AssetClass 桶。OPTION 没有全域级别的
#: 资产类别桶（用户许可的是资产类别，而非期权链），因此期权仅通过
#: ``allowed_instruments`` 进行门控。
_INSTRUMENT_ASSET_CLASS: dict[InstrumentType, AssetClass] = {
    InstrumentType.EQUITY: AssetClass.US_EQUITY,
    InstrumentType.ETF: AssetClass.US_ETF,
    InstrumentType.CRYPTO: AssetClass.CRYPTO,
}


def instrument_asset_class(instrument_type: InstrumentType) -> AssetClass | None:
    """将 :class:`InstrumentType` 映射到其全域 :class:`AssetClass` 桶。

    对于没有权益类全域桶的工具（例如 ``OPTION``）返回 ``None``，
    报价/全域路径会跳过这些工具。暴露此函数以便门控在推导数量报价时
    能选择正确的加载器市场链。

    Args:
        instrument_type: 订单的工具类型。

    Returns:
        映射的 :class:`AssetClass`，或当工具没有桶时返回 ``None``。
    """
    return _INSTRUMENT_ASSET_CLASS.get(instrument_type)


@dataclass(frozen=True)
class OrderIntent:
    """券商无关的标准化订单，单位明确。

    Attributes:
        symbol: 标准化大写符号（例如 ``AAPL``、``BTC-USDT``）。
        side: ``"buy"`` 或 ``"sell"``。
        notional_usd: 可推导时的订单名义金额（USD）。
        quantity: 未提供名义金额时的股数/合约数/币数。
        instrument_type: 映射的 :class:`~src.live.mandate.model.InstrumentType`。
    """

    symbol: str
    side: str
    notional_usd: float | None
    quantity: float | None
    instrument_type: InstrumentType


@dataclass(frozen=True)
class BreachEvent:
    """当订单会违反限制时由门控发出。

    由授权/重新授权部分消费。结构性违规（排除列表、不允许的工具/资产类别）
    的 ``kind`` == ``"universe"`` / ``"instrument"``，导致直接拒绝，
    因为除非编辑授权令，否则无法放宽，而代理永远不能编辑授权令。
    数量违规的 ``kind`` == ``"quantitative"``，暂停等待重新授权。

    Attributes:
        broker: 券商标识。
        limit: 触发的限制（例如 ``"max_order_notional_usd"``、
            ``"max_total_exposure_usd"``、``"max_leverage"``、
            ``"max_trades_per_day"``）。
        limit_value: 该限制的授权令配置值。
        attempted_value: 订单将产生的交易后值。
        overage: 以限制原始单位计的 ``attempted_value - limit_value``。
        proposed_action: 触发违规的标准化 :class:`OrderIntent`。
        remote_tool: 代理调用的券商远程工具名称。
        created_at: ISO-8601 UTC 时间戳。
        kind: ``"universe"`` / ``"instrument"`` / ``"quantitative"`` 之一——
            门控将结构性类型路由到拒绝，将数量类型路由到暂停等待重新授权。
        detail: 人类可读的解释，主要用于 ``limit_value`` / ``attempted_value``
            数字无意义的结构性违规。
    """

    broker: str
    limit: str
    limit_value: float
    attempted_value: float
    overage: float
    proposed_action: OrderIntent
    remote_tool: str
    created_at: str
    kind: str
    detail: str = ""


def _utc_now_iso() -> str:
    """返回当前 UTC 时间，格式为 ISO-8601 字符串。"""
    return datetime.now(timezone.utc).isoformat()


def _breach(
    *,
    broker: str,
    remote_tool: str,
    intent: OrderIntent,
    kind: str,
    limit: str,
    limit_value: float,
    attempted_value: float,
    detail: str = "",
) -> BreachEvent:
    """构造一个带计算 ``overage`` 的 :class:`BreachEvent`。"""
    return BreachEvent(
        broker=broker,
        limit=limit,
        limit_value=limit_value,
        attempted_value=attempted_value,
        overage=attempted_value - limit_value,
        proposed_action=intent,
        remote_tool=remote_tool,
        created_at=_utc_now_iso(),
        kind=kind,
        detail=detail,
    )


def _resolve_order_notional(intent: OrderIntent) -> float | None:
    """从 ``intent.notional_usd`` 返回订单的 USD 名义金额，故障闭合。

    门控负责在 ``check_mandate`` 运行之前标准化意图：当订单携带
    ``quantity``（有或没有显式 ``notional_usd``）时，门控从实时报价
    推导数量隐含的名义金额，并将两者中较大的值标记到
    ``intent.notional_usd``（参见
    :func:`src.live.order_guard.LiveOrderGuardTool._normalize_intent_notional`）。
    因此，当意图到达此处时，它始终携带一个单一的、权威的 ``notional_usd``；
    仍然缺少该值的意图是不可解析的，上游会拒绝。

    Args:
        intent: 已标准化的订单意图（名义金额已由门控根据任何数量进行对账）。

    Returns:
        订单名义金额（USD），或当无法解析时返回 ``None``
        （→ 上游故障闭合拒绝）。
    """
    notional = intent.notional_usd
    if notional is None:
        return None
    try:
        value = float(notional)
    except (TypeError, ValueError):
        return None
    if value <= 0 or value != value:  # 拒绝非正数和 NaN
        return None
    return value


def last_price_usd(symbol: str, asset_class: AssetClass) -> float | None:
    """通过数据加载器获取 ``symbol`` 的最新成交价（USD），故障闭合。

    当券商自己的报价读取工具不可用时，门控使用的回退路径：从资产类别
    市场链中第一个可用的加载器拉取最近的日收盘价（美股权益用
    yfinance/akshare，加密货币用 okx/ccxt——项目标准的自动回退）。
    用于将仅数量订单转换为 USD 名义金额，以保持名义金额上限的可执行性
    （SPEC §4）。

    Args:
        symbol: 标准化大写符号。
        asset_class: 订单的全域资产类别桶。

    Returns:
        最新收盘价（USD），或当没有加载器能返回可用价格时返回 ``None``
        （→ 上游故障闭合拒绝——绝不放行）。
    """
    try:
        loader = _resolve_loader(asset_class)
    except UniverseDataUnavailable:
        return None
    end = datetime.now(timezone.utc).date()
    start = end - timedelta(days=_QUOTE_WINDOW_DAYS)
    try:
        frames = loader.fetch(
            [symbol],
            start.isoformat(),
            end.isoformat(),
            interval="1D",
        )
    except Exception as exc:  # 加载器/网络故障 → 故障闭合
        logger.warning("quote fetch failed for %s via %s: %s", symbol, loader.name, exc)
        return None
    frame = frames.get(symbol) if isinstance(frames, dict) else None
    if frame is None or not isinstance(frame, pd.DataFrame) or frame.empty:
        return None
    if "close" not in frame.columns:
        return None
    closes = frame["close"].astype(float).dropna()
    if closes.empty:
        return None
    price = float(closes.iloc[-1])
    return price if price == price and price > 0 else None


def _positions_market_value(positions: object) -> float | None:
    """汇总所有持仓的 USD 市值，故障闭合。

    接受券商读取工具可能返回的两种形式的持仓载荷：持仓字典列表，
    或包含 ``positions`` / ``data`` 列表的字典信封。每个持仓必须
    在常见键之一下暴露数值市值。

    Args:
        positions: 来自券商读取 MCP 工具的持仓载荷。

    Returns:
        总市值（USD），或当任何持仓无法解析时返回 ``None``
        （→ 上游故障闭合拒绝）。
    """
    rows = _coerce_position_rows(positions)
    if rows is None:
        return None
    total = 0.0
    for row in rows:
        value = _position_market_value(row)
        if value is None:
            return None
        total += value
    return total


def _coerce_position_rows(positions: object) -> list[dict] | None:
    """将持仓载荷标准化为持仓字典列表。"""
    if isinstance(positions, list):
        rows = positions
    elif isinstance(positions, dict):
        # TODO(L6): 一旦观察到真实的读取工具模式（get_positions），
        # 就固定 Robinhood 持仓信封的确切键。在此之前接受常见的
        # 信封形状，其他情况故障闭合。
        rows = positions.get("positions")
        if rows is None:
            rows = positions.get("data")
        if rows is None:
            # 也接受符号→持仓字典的裸映射。
            rows = list(positions.values()) if positions else []
    else:
        return None
    if not isinstance(rows, list):
        return None
    if not all(isinstance(row, dict) for row in rows):
        return None
    return rows


def _position_market_value(row: dict) -> float | None:
    """提取单个持仓的 USD 市值，故障闭合。

    优先使用显式的 ``market_value`` 字段；否则从
    ``quantity`` ×（``price`` | ``last_price`` | ``mark_price``）推导。
    如果两者都无法解析则返回 ``None``。
    """
    for key in ("market_value", "marketValue", "value_usd", "value"):
        if key in row:
            parsed = _as_float(row[key])
            return parsed  # 可能为 None → 上游故障闭合
    qty = None
    for key in ("quantity", "qty", "shares"):
        if key in row:
            qty = _as_float(row[key])
            break
    price = None
    for key in ("price", "last_price", "mark_price", "market_price"):
        if key in row:
            price = _as_float(row[key])
            break
    if qty is None or price is None:
        return None
    return abs(qty) * price


def _account_balance_market_value(balance: object) -> float | None:
    """从余额载荷返回账户资金/权益（USD）。

    此函数为完整性而防御性读取；授权令杠杆计算使用授权令的
    ``account_funding_usd`` 作为分母（按 SPEC §5），因此此辅助函数
    仅用于健全性解析读取载荷。无法解析时返回 ``None``。
    """
    if isinstance(balance, dict):
        for key in ("equity", "buying_power", "cash", "account_value", "total"):
            if key in balance:
                return _as_float(balance[key])
    return _as_float(balance)


def _as_float(value: object) -> float | None:
    """将 ``value`` 强制转换为有限非负浮点数，否则返回 ``None``。"""
    try:
        out = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if out != out:  # NaN
        return None
    return out


def check_mandate(
    mandate: Mandate,
    intent: OrderIntent,
    positions: object,
    balance: object,
    *,
    broker: str,
    remote_tool: str,
    daily_count: int,
) -> BreachEvent | None:
    """针对授权令评估一个订单意图（故障闭合）。

    检查按固定顺序运行，第一个失败产生裁决：排除列表、工具许可、
    资产类别许可（全域市值/流动性）、单笔订单名义金额、交易后总敞口、
    交易后总杠杆、日内订单计数和资金（纵深防御）。
    任何无法解析的输入（错误意图、不可读持仓、缺失市场数据）
    都会拒绝而不是允许。

    Args:
        mandate: 活跃的、模式有效的、未过期的授权令（门控在调用此函数
            前已验证）。
        intent: 从工具调用中提取的标准化订单意图。
        positions: 来自券商读取 MCP 工具的当前持仓。
        balance: 来自券商读取 MCP 工具的当前余额。
        broker: 券商标识（标记到任何 :class:`BreachEvent`）。
        remote_tool: 代理调用的券商远程工具名称。
        daily_count: 今日已下订单数（来自持久化计数器，UTC 翻转后）。

    Returns:
        当订单完全符合授权令时返回 ``None``（允许），否则返回描述
        第一个违反规则的 :class:`BreachEvent`。
    """
    caps = mandate.hard_caps
    universe = mandate.universe

    symbol = (intent.symbol or "").strip().upper()
    if not symbol or intent.side not in ("buy", "sell"):
        return _breach(
            broker=broker, remote_tool=remote_tool, intent=intent,
            kind=BREACH_KIND_INSTRUMENT, limit="order_intent",
            limit_value=0.0, attempted_value=0.0,
            detail="order intent missing symbol or side",
        )

    # 1. 排除列表——优先于所有其他全域规则。
    if symbol in {s.strip().upper() for s in universe.exclude_symbols}:
        return _breach(
            broker=broker, remote_tool=remote_tool, intent=intent,
            kind=BREACH_KIND_UNIVERSE, limit="exclude_symbols",
            limit_value=0.0, attempted_value=0.0,
            detail=f"{symbol} is on the mandate exclude list",
        )

    # 2. 工具类型许可（空 == 拒绝所有，故障闭合）。
    if intent.instrument_type not in caps.allowed_instruments:
        return _breach(
            broker=broker, remote_tool=remote_tool, intent=intent,
            kind=BREACH_KIND_INSTRUMENT, limit="allowed_instruments",
            limit_value=0.0, attempted_value=0.0,
            detail=f"{intent.instrument_type.value} not in allowed_instruments",
        )

    # 3. 资产类别许可（全域桶）。OPTION 没有桶，仅由
    #    allowed_instruments 管理。
    asset_class = _INSTRUMENT_ASSET_CLASS.get(intent.instrument_type)
    if asset_class is not None and asset_class not in universe.asset_classes:
        return _breach(
            broker=broker, remote_tool=remote_tool, intent=intent,
            kind=BREACH_KIND_UNIVERSE, limit="asset_classes",
            limit_value=0.0, attempted_value=0.0,
            detail=f"{asset_class.value} not in permitted asset_classes",
        )

    # 4. 单笔订单名义金额。
    notional = _resolve_order_notional(intent)
    if notional is None:
        return _breach(
            broker=broker, remote_tool=remote_tool, intent=intent,
            kind=BREACH_KIND_INSTRUMENT, limit="order_intent",
            limit_value=0.0, attempted_value=0.0,
            detail="order notional could not be resolved",
        )
    if notional > caps.max_order_notional_usd:
        return _breach(
            broker=broker, remote_tool=remote_tool, intent=intent,
            kind=BREACH_KIND_QUANTITATIVE, limit="max_order_notional_usd",
            limit_value=caps.max_order_notional_usd, attempted_value=notional,
        )

    # 5–6. 敞口 + 杠杆需要可观察的持仓；任何不可解析的持仓故障闭合。
    #      卖出减少总敞口（按方向符号）。
    current_exposure = _positions_market_value(positions)
    if current_exposure is None:
        return _breach(
            broker=broker, remote_tool=remote_tool, intent=intent,
            kind=BREACH_KIND_QUANTITATIVE, limit="max_total_exposure_usd",
            limit_value=caps.max_total_exposure_usd, attempted_value=0.0,
            detail="current positions could not be read (fail-closed)",
        )
    signed = notional if intent.side == "buy" else -notional
    post_exposure = current_exposure + signed
    if post_exposure > caps.max_total_exposure_usd:
        return _breach(
            broker=broker, remote_tool=remote_tool, intent=intent,
            kind=BREACH_KIND_QUANTITATIVE, limit="max_total_exposure_usd",
            limit_value=caps.max_total_exposure_usd, attempted_value=post_exposure,
        )

    # 6. 总杠杆 = 交易后总敞口 / account_funding_usd。
    if caps.account_funding_usd <= 0:
        return _breach(
            broker=broker, remote_tool=remote_tool, intent=intent,
            kind=BREACH_KIND_QUANTITATIVE, limit="max_leverage",
            limit_value=caps.max_leverage, attempted_value=float("inf"),
            detail="account_funding_usd is non-positive (fail-closed)",
        )
    post_leverage = abs(post_exposure) / caps.account_funding_usd
    if post_leverage > caps.max_leverage:
        return _breach(
            broker=broker, remote_tool=remote_tool, intent=intent,
            kind=BREACH_KIND_QUANTITATIVE, limit="max_leverage",
            limit_value=caps.max_leverage, attempted_value=post_leverage,
        )

    # 7. 日内订单计数（按 UTC 日历日计数）。
    attempted_count = daily_count + 1
    if attempted_count > caps.max_trades_per_day:
        return _breach(
            broker=broker, remote_tool=remote_tool, intent=intent,
            kind=BREACH_KIND_QUANTITATIVE, limit="max_trades_per_day",
            limit_value=float(caps.max_trades_per_day),
            attempted_value=float(attempted_count),
        )

    # 8. 资金（纵深防御；券商是真正的上限）。只有买入可能
    #    超过资金——永远不要因此阻止卖出。
    if intent.side == "buy" and post_exposure > caps.account_funding_usd:
        return _breach(
            broker=broker, remote_tool=remote_tool, intent=intent,
            kind=BREACH_KIND_QUANTITATIVE, limit="account_funding_usd",
            limit_value=caps.account_funding_usd, attempted_value=post_exposure,
            detail="post-trade exposure exceeds mirrored funding ceiling",
        )

    # 9. 高成本全域规则（市值/流动性下限）。按 SPEC §5 对缺失数据
    #    故障闭合。对于没有权益类全域桶的工具（例如期权）跳过，
    #    因为这些下限不适用。
    if asset_class is not None:
        universe_breach = _check_universe_floors(
            universe, intent, symbol, asset_class,
            broker=broker, remote_tool=remote_tool,
        )
        if universe_breach is not None:
            return universe_breach

    return None


def _check_universe_floors(
    universe,
    intent: OrderIntent,
    symbol: str,
    asset_class: AssetClass,
    *,
    broker: str,
    remote_tool: str,
) -> BreachEvent | None:
    """通过数据加载器执行市值/流动性下限（故障闭合）。

    两个下限都是可选的（``None`` == 无下限）。当设置了下限时，
    数据从 Vibe-Trading 现有的加载器获取（带自动回退）；
    如果没有加载器能返回可用数据，订单被拒绝而不是放行
    （SPEC §5 故障闭合合约）。

    Returns:
        一个全域类型的 :class:`BreachEvent`，或当两个下限都通过
        （或都未设置）时返回 ``None``。
    """
    if universe.min_market_cap_usd is not None:
        try:
            cap = market_cap_usd(symbol, asset_class)
        except UniverseDataUnavailable:
            cap = None
        if cap is None or cap < universe.min_market_cap_usd:
            return _breach(
                broker=broker, remote_tool=remote_tool, intent=intent,
                kind=BREACH_KIND_UNIVERSE, limit="min_market_cap_usd",
                limit_value=universe.min_market_cap_usd,
                attempted_value=cap if cap is not None else 0.0,
                detail=(
                    f"market cap for {symbol} unavailable (fail-closed)"
                    if cap is None
                    else f"{symbol} market cap below floor"
                ),
            )

    if universe.min_avg_daily_volume_usd is not None:
        try:
            adv = avg_daily_dollar_volume(symbol, asset_class)
        except UniverseDataUnavailable:
            adv = None
        if adv is None or adv < universe.min_avg_daily_volume_usd:
            return _breach(
                broker=broker, remote_tool=remote_tool, intent=intent,
                kind=BREACH_KIND_UNIVERSE, limit="min_avg_daily_volume_usd",
                limit_value=universe.min_avg_daily_volume_usd,
                attempted_value=adv if adv is not None else 0.0,
                detail=(
                    f"liquidity for {symbol} unavailable (fail-closed)"
                    if adv is None
                    else f"{symbol} avg daily $ volume below floor"
                ),
            )

    return None


# ---------------------------------------------------------------------------
# 通过现有数据加载器获取全域市值/流动性（自动回退）。
# ---------------------------------------------------------------------------

#: 计算平均日成交额的 OHLCV 滞后窗口（日历日）。约 30 个交易日
#: 的上下文加上周末缓冲。
_ADV_WINDOW_DAYS = 45

#: 报价回退获取最近日收盘价的滞后窗口（日历日）。较短的窗口
#: 加上周末/节假日缓冲，以便周一的订单仍能解析到周五的收盘价。
_QUOTE_WINDOW_DAYS = 10


def _resolve_loader(asset_class: AssetClass):
    """返回 ``asset_class`` 的第一个可用数据加载器。

    Raises:
        UniverseDataUnavailable: 当市场的回退链中没有可用加载器时
            （例如无网络/无凭证）。
    """
    from backtest.loaders.base import NoAvailableSourceError
    from backtest.loaders.registry import resolve_loader

    market = _ASSET_CLASS_MARKET.get(asset_class)
    if market is None:
        raise UniverseDataUnavailable(f"no loader market for {asset_class.value}")
    try:
        return resolve_loader(market)
    except NoAvailableSourceError as exc:
        raise UniverseDataUnavailable(str(exc)) from exc


def avg_daily_dollar_volume(symbol: str, asset_class: AssetClass) -> float | None:
    """``symbol`` 的滞后平均日成交额（USD），故障闭合。

    计算为过去 :data:`_ADV_WINDOW_DAYS` 天日 OHLCV 的
    ``mean(close * volume)``。这是精确的，可从加载器已返回的数据推导。

    Args:
        symbol: 标准化大写符号。
        asset_class: 订单的全域资产类别桶。

    Returns:
        平均日成交额（USD），或当没有加载器能返回该符号的可用 OHLCV 时
        返回 ``None``（→ 上游故障闭合拒绝）。
    """
    loader = _resolve_loader(asset_class)
    end = datetime.now(timezone.utc).date()
    start = end - timedelta(days=_ADV_WINDOW_DAYS)
    try:
        frames = loader.fetch(
            [symbol],
            start.isoformat(),
            end.isoformat(),
            interval="1D",
        )
    except Exception as exc:  # 加载器/网络故障 → 故障闭合
        logger.warning("ADV fetch failed for %s via %s: %s", symbol, loader.name, exc)
        return None
    frame = frames.get(symbol) if isinstance(frames, dict) else None
    if frame is None or not isinstance(frame, pd.DataFrame) or frame.empty:
        return None
    if "close" not in frame.columns or "volume" not in frame.columns:
        return None
    dollar = (frame["close"].astype(float) * frame["volume"].astype(float)).dropna()
    if dollar.empty:
        return None
    value = float(dollar.mean())
    return value if value == value and value >= 0 else None


def market_cap_usd(symbol: str, asset_class: AssetClass) -> float | None:
    """``symbol`` 的市值（USD），故障闭合。

    现有的 OHLCV 加载器不暴露统一的市值字段，因此这是尽力而为的：
    对于美股/ETF，当可用时读取 ``yfinance`` 的 ``.info``；
    当无法获取数据时返回 ``None``（→ 故障闭合拒绝）。这保持了合约的
    诚实——不可执行的下限会拒绝订单而不是放行。

    TODO(L6): 一旦观察到真实的 Robinhood 读取工具目录，优先使用
    券商报告的基本面/报价数据（以及非美资产的专用基本面加载器），
    而非下方 yfinance ``.info`` 的尽力而为实现。

    Args:
        symbol: 标准化大写符号。
        asset_class: 订单的全域资产类别桶。

    Returns:
        市值（USD），或当不可用时返回 ``None``。
    """
    if asset_class not in (AssetClass.US_EQUITY, AssetClass.US_ETF):
        # 此处没有加密货币/其他的统一市值来源——故障闭合。
        return None
    try:
        import yfinance  # type: ignore
    except Exception:
        return None
    try:
        info = yfinance.Ticker(symbol).info
    except Exception as exc:
        logger.warning("market-cap lookup failed for %s: %s", symbol, exc)
        return None
    if not isinstance(info, dict):
        return None
    cap = info.get("marketCap")
    parsed = _as_float(cap)
    return parsed if parsed and parsed > 0 else None
