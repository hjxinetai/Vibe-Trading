"""抢占式紧急停止动作：取消挂单，然后平仓。

SPEC.md §7.5 组件6。文件系统 ``HALT`` 哨兵（``src.live.halt``）是LLM无关的
*触发器*；本模块是运行器在观察到触发后执行的*动作*。它将协作式下单时停止
（仅拒绝下一个订单）升级为**抢占式**：触发时运行器

1. 取消每个挂单/未成交订单，然后
2. ——仅当活跃授权令允许平仓时——为每个未平持仓提交平仓订单。

先取消后平仓的顺序是刻意的：在我们平仓时留下的挂单可能会对我们的平仓交易
成交并重新开仓。先取消使订单簿静默，然后持仓扫描平仓实际持有的头寸。

**每授权令平仓标志（SPEC §7.5 #6 "可选地，按授权令"）。** 冻结的
:class:`~src.live.mandate.model.Mandate` 目前没有平仓字段（其
``HardCaps`` 仅携带上限）。在授权令schema增加该字段之前，平仓默认为
**关闭**（仅取消）——安全默认值，因为自动提交市价退出本身是用户可能
未授权的交易动作。调用方可以通过 ``allow_flatten=True`` 显式选择加入；
如果未来的授权令schema添加了为真的 ``flatten_on_halt`` 属性，它会自动
被遵守（通过 ``getattr`` 防御性读取，因此当该字段落地时本模块无需编辑）。
TODO(live-runtime): 一旦 ``Mandate``/``HardCaps`` 获得一等公民的
``flatten_on_halt`` 标志，移除 ``getattr`` 探测并直接读取。

**不重试（SPEC §8.5）。** 交易不是幂等的。出错的券商调用被记录然后继续——
**绝不**重试，与 ``mcp._call_tool`` 完全一样。失败的取消/平仓必须在返回的
报告中呈现为错误，而非静默重发（那可能导致双重交易）。

每个券商调用——每次取消、每次平仓提交和每个错误——在报告返回之前通过
:func:`src.live.audit.write_live_action` 写入实盘操作审计账本，
因此抢占式扫描是完全可重建的。
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from src.live.audit import LiveActionEvent, write_live_action
from src.live.mandate.store import load_mandate

logger = logging.getLogger(__name__)

#: 抢占式扫描发出的审计记录上标记的会话ID。扫描是运行器发起的
#: （非聊天回合），因此它没有用户会话。
_RUNTIME_SESSION_ID = "live-runtime"

#: 审计账本中记录的扫描动作的券商远程工具名称。
_CANCEL_TOOL = "cancel_order"
_FLATTEN_TOOL = "place_order"

#: 注入的券商可调用对象的类型别名（在测试中桩化）。
SubmitFn = Callable[[dict[str, Any]], dict[str, Any]]
ReadPositionsFn = Callable[[], list[dict[str, Any]]]
ReadOpenOrdersFn = Callable[[], list[dict[str, Any]]]


def flatten_and_cancel(
    broker: str,
    submit: SubmitFn,
    read_positions: ReadPositionsFn,
    read_open_orders: ReadOpenOrdersFn,
    *,
    allow_flatten: bool | None = None,
) -> dict[str, Any]:
    """取消所有挂单，然后（如果允许）平掉未平持仓。

    在观察到停止触发的瞬间由运行器执行。取消先运行以静默订单簿；
    持仓扫描仅在授权令允许平仓时运行（参见模块文档字符串的每授权令标志策略）。
    每个券商调用和每个错误在返回前都被审计；出错的调用绝不重试（SPEC §8.5）。

    Args:
        broker: 券商键，例如 ``"robinhood"``。用于加载活跃授权令和标记审计记录。
        submit: 注入的券商可调用对象，下单一个订单。接收标准化订单字典；
            返回券商原始响应字典。用于取消
            （``{"action": "cancel", "order_id": ...}``）和平仓（平仓订单）提交。
        read_positions: 注入的券商可调用对象，返回未平持仓字典列表
            （每个至少有 ``symbol`` 和有符号 ``qty``）。
        read_open_orders: 注入的券商可调用对象，返回挂单/未成交订单字典列表
            （每个至少有 ``order_id``）。
        allow_flatten: 是否平仓的显式覆盖。当 ``None``（默认）时，
            决策取自活跃授权令的 ``flatten_on_halt`` 属性（如存在），
            否则为 ``False``（仅取消）。

    Returns:
        结构化报告字典::

            {
                "broker": "robinhood",
                "cancelled_order_ids": ["o1", ...],   # 成功取消
                "flatten_orders_submitted": [          # 已接受的平仓订单
                    {"symbol": "NVDA", "qty": 3, "side": "sell", "response": {...}},
                ],
                "flatten_skipped_reason": "mandate forbids flatten" | None,
                "errors": [                            # 每个失败券商调用一个
                    {"phase": "cancel", "order_id": "o2", "error": "..."},
                ],
            }
    """
    report: dict[str, Any] = {
        "broker": broker,
        "cancelled_order_ids": [],
        "flatten_orders_submitted": [],
        "flatten_skipped_reason": None,
        "errors": [],
    }

    _cancel_resting_orders(broker, submit, read_open_orders, report)

    do_flatten = _resolve_allow_flatten(broker, allow_flatten)
    if not do_flatten:
        report["flatten_skipped_reason"] = "mandate forbids flatten (cancel-only)"
        logger.warning(
            "live preemptive sweep (broker=%s): cancel-only, flatten not permitted",
            broker,
        )
        return report

    _flatten_open_positions(broker, submit, read_positions, report)
    return report


def _resolve_allow_flatten(broker: str, allow_flatten: bool | None) -> bool:
    """决定此触发时是否可以平仓。

    显式的 ``allow_flatten`` 参数始终优先。否则查询活跃授权令的
    （未来的）``flatten_on_halt`` 属性，默认为 ``False``（仅取消）——
    安全默认值和当前行为，因为冻结的授权令schema尚无此字段
    （参见模块文档字符串）。

    Args:
        broker: 用于加载授权令的券商键。
        allow_flatten: 调用方覆盖，或 ``None`` 延迟到授权令。

    Returns:
        如果应该平仓则为 ``True``，否则为 ``False``。
    """
    if allow_flatten is not None:
        return allow_flatten
    mandate = load_mandate(broker)
    if mandate is None:
        # 无有效授权令 → 故障闭合为仅取消。
        return False
    return bool(getattr(mandate, "flatten_on_halt", False))


def _cancel_resting_orders(
    broker: str,
    submit: SubmitFn,
    read_open_orders: ReadOpenOrdersFn,
    report: dict[str, Any],
) -> None:
    """取消每个挂单/未成交订单，审计每次调用（出错时不重试）。

    Args:
        broker: 用于审计标记的券商键。
        submit: 注入的券商可调用对象（接收取消请求字典）。
        read_open_orders: 注入的券商可调用对象，返回挂单字典。
        report: 原地修改——成功ID追加到 ``cancelled_order_ids``，
            失败追加到 ``errors``。
    """
    try:
        open_orders = read_open_orders()
    except Exception as exc:  # noqa: BLE001 — 券商读取绝不能中止扫描
        report["errors"].append({"phase": "read_open_orders", "error": str(exc)})
        return

    for order in open_orders:
        order_id = order.get("order_id")
        request = {"action": "cancel", "order_id": order_id}
        try:
            response = submit(request)
        except Exception as exc:  # noqa: BLE001 — 记录+继续，绝不重试
            report["errors"].append(
                {"phase": "cancel", "order_id": order_id, "error": str(exc)}
            )
            _audit(
                broker,
                _sweep_tool(broker, "cancel_order", _CANCEL_TOOL),
                f"cancel order {order_id}",
                request,
                None,
                "error",
                str(exc),
            )
            continue
        report["cancelled_order_ids"].append(order_id)
        _audit(
            broker,
            _sweep_tool(broker, "cancel_order", _CANCEL_TOOL),
            f"cancel order {order_id}",
            request,
            response,
            "accepted",
            None,
        )


def _flatten_open_positions(
    broker: str,
    submit: SubmitFn,
    read_positions: ReadPositionsFn,
    report: dict[str, Any],
) -> None:
    """为每个未平持仓提交平仓订单，审计每次调用（不重试）。

    多头持仓（``qty > 0``）通过卖出 ``abs(qty)`` 平仓；空头（``qty < 0``）
    通过买入平仓。零数量持仓被跳过。

    Args:
        broker: 用于审计标记的券商键。
        submit: 注入的券商可调用对象（接收平仓订单字典）。
        read_positions: 注入的券商可调用对象，返回持仓字典。
        report: 原地修改——已接受的平仓追加到 ``flatten_orders_submitted``，
            失败追加到 ``errors``。
    """
    try:
        positions = read_positions()
    except Exception as exc:  # noqa: BLE001 — 券商读取绝不能中止扫描
        report["errors"].append({"phase": "read_positions", "error": str(exc)})
        return

    for position in positions:
        symbol = position.get("symbol")
        qty = float(position.get("qty", 0) or 0)
        if qty == 0:
            continue
        side = "sell" if qty > 0 else "buy"
        close_qty = abs(qty)
        request = {
            "action": "close",
            "symbol": symbol,
            "side": side,
            "qty": close_qty,
            "type": "market",
        }
        intent = f"flatten {symbol}: {side} {close_qty} @ market"
        try:
            response = submit(request)
        except Exception as exc:  # noqa: BLE001 — 记录+继续，绝不重试
            report["errors"].append(
                {"phase": "flatten", "symbol": symbol, "error": str(exc)}
            )
            _audit(
                broker,
                _sweep_tool(broker, "submit_order", _FLATTEN_TOOL),
                intent,
                request,
                None,
                "error",
                str(exc),
            )
            continue
        report["flatten_orders_submitted"].append(
            {"symbol": symbol, "qty": close_qty, "side": side, "response": response}
        )
        _audit(
            broker,
            _sweep_tool(broker, "submit_order", _FLATTEN_TOOL),
            intent,
            request,
            response,
            "accepted",
            None,
        )


def _sweep_tool(broker: str, operation: str, fallback: str) -> str:
    """返回审计记录的连接器特定扫描工具名称。"""
    try:
        from src.trading.service import runner_tool_name

        return runner_tool_name(broker, operation) or fallback
    except Exception:  # pragma: no cover - 审计不应使扫描失败
        return fallback


def _audit(
    broker: str,
    remote_tool: str,
    intent: str,
    request: dict[str, Any],
    response: dict[str, Any] | None,
    outcome: str,
    error: str | None,
) -> None:
    """为扫描券商调用追加一条脱敏的实盘操作记录。

    Args:
        broker: 券商键（标记为 ``server``）。
        remote_tool: 调用的券商远程工具（``cancel_order`` | ``place_order``）。
        intent: 账本的人类可读标准化意图。
        request: 原始券商请求（写入前由账本脱敏）。
        response: 原始券商响应，或出错时为 ``None``。
        outcome: 成功时为 ``"accepted"``，失败时为 ``"error"``。
        error: 当 ``outcome == "error"`` 时的错误字符串，否则为 ``None``。
    """
    write_live_action(
        LiveActionEvent(
            kind="order_placed" if outcome == "accepted" else "order_rejected",
            session_id=_RUNTIME_SESSION_ID,
            outcome=outcome,  # type: ignore[arg-type]
            server=broker,
            remote_tool=remote_tool,
            intent_normalized=intent,
            broker_request=request,
            broker_response=response,
            error=error,
        )
    )
