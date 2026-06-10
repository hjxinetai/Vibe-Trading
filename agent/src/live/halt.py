"""实盘交易通道的紧急停止开关（SPEC.md 授权 §4）。

紧急停止是对所有实盘活动的单一、即时、全局停止。它在文件系统层执行——
**不依赖 LLM 配合**——通过带外哨兵文件。执行门控（P3）在每次实盘订单工具调用
的顶部、任何券商调用之前检查 :func:`halt_flag_set`，因此即使代理循环卡在迭代中、
模型在循环、或 SSE 总线宕机，停止仍然生效。

权威哨兵（SPEC §2 / 授权 §4）::

    <runtime_root>/live/HALT        # 全局紧急停止；停止所有券商

可选的每券商哨兵（``<runtime_root>/live/<broker>/HALT``）允许停止单个券商通道
而不影响其他券商。全局标志始终优先：当全局哨兵存在时，
:func:`halt_flag_set` 对每个券商都返回 ``True``，无论每券商状态如何。

哨兵载荷是一个小型 JSON 对象，以便审计可以归属触发::

    {"tripped_at": "2026-05-29T14:03:11.482000+00:00", "by": "cli", "reason": "..."}

用户（或外部看门狗）可以直接 ``touch`` 该文件；包含不可读/格式错误内容的哨兵
仍被视为已触发（故障闭合：文件的*存在*就是停止，JSON 仅是归属元数据）。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.live.paths import broker_dir, live_root

logger = logging.getLogger(__name__)

_HALT_FILENAME = "HALT"

#: 写入哨兵 ``by`` 字段的已识别触发来源。
_VALID_BY = ("cli", "frontend", "file")


def halt_path() -> Path:
    """返回全局紧急停止哨兵的路径。

    Returns:
        ``<runtime_root>/live/HALT``。文件不会在此创建；使用
        :func:`trip_halt` 来写入它。
    """
    return live_root() / _HALT_FILENAME


def broker_halt_path(broker: str) -> Path:
    """返回每券商紧急停止哨兵的路径。

    Args:
        broker: 券商标识，例如 ``"robinhood"``。

    Returns:
        ``<runtime_root>/live/<broker>/HALT``。不会在此创建。

    Raises:
        ValueError: 如果 ``broker`` 无效（委托给
            :func:`src.live.paths.broker_dir`）。
    """
    return broker_dir(broker) / _HALT_FILENAME


def trip_halt(by: str, reason: str, broker: str | None = None) -> Path:
    """通过写入哨兵文件来触发紧急停止。

    写入是原子的（同目录临时文件 + ``os.replace``），因此部分写入
    永远不会留下并发 :func:`halt_flag_set` 可能误读的损坏哨兵。
    触发是幂等的：新的哨兵覆盖任何先前的哨兵，记录最新的触发元数据。

    Args:
        by: 触发来源——``"cli"``、``"frontend"``、``"file"`` 之一。
            未识别的值会原样存储（文件的存在才是执行停止的关键；
            ``by`` 仅用于归属）。
        reason: 记录在哨兵中的人类可读原因，用于审计追踪。
        broker: 当为 ``None``（默认）时，触发停止所有券商的**全局**开关。
            当设置时，仅触发该券商的哨兵。

    Returns:
        已写入哨兵的路径。
    """
    path = broker_halt_path(broker) if broker is not None else halt_path()
    payload: dict[str, Any] = {
        "tripped_at": datetime.now(timezone.utc).isoformat(),
        "by": by,
        "reason": reason,
    }
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    logger.warning(
        "live kill switch tripped (broker=%s, by=%s): %s",
        broker or "*",
        by,
        reason,
    )
    return path


def clear_halt(broker: str | None = None) -> bool:
    """通过删除哨兵来清除已触发的紧急停止。

    清除是特权上层操作（绝不是代理工具）。清除全局开关不会清除每券商哨兵，
    反之亦然——每个哨兵独立清除。

    Args:
        broker: 当为 ``None``（默认）时，清除全局哨兵。当设置时，
            仅清除该券商的哨兵。

    Returns:
        如果哨兵存在并被删除则返回 ``True``，如果没有需要清除的则返回 ``False``。
    """
    path = broker_halt_path(broker) if broker is not None else halt_path()
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    logger.warning("live kill switch cleared (broker=%s)", broker or "*")
    return True


def halt_flag_set(broker: str | None = None) -> bool:
    """返回实盘交易是否已停止——纯文件系统检查。

    这是执行门控在每次实盘订单前调用的权威紧急停止检查。
    它不执行任何 LLM/代理状态查找，也不读取任何进程内标志：
    它仅检查哨兵文件的存在，因此即使代理循环卡住或模型不配合，
    它仍然有效。

    全局哨兵始终停止：如果 ``<runtime_root>/live/HALT`` 存在，
    对任何 ``broker`` 都返回 ``True``。当提供 ``broker`` 且全局开关
    未设置时，还会检查该券商自己的哨兵。

    Args:
        broker: 可选的券商标识。提供时，除全局哨兵外还会检查每券商哨兵。
            无效的券商标识被视为已停止（故障闭合），而不是抛出异常。

    Returns:
        如果实盘交易已停止（全局或针对 ``broker``），返回 ``True``。
    """
    if halt_path().exists():
        return True
    if broker is None:
        return False
    try:
        return broker_halt_path(broker).exists()
    except ValueError:
        # 无法解析的券商标识永远不能安全交易——故障闭合。
        return True


def read_halt(broker: str | None = None) -> dict[str, Any] | None:
    """读取已触发的紧急停止的哨兵元数据。

    Args:
        broker: 当为 ``None`` 时，读取全局哨兵；否则读取券商的哨兵。

    Returns:
        解析后的哨兵载荷（``tripped_at`` / ``by`` / ``reason``），或
        当哨兵不存在时返回 ``None``。存在但为空或包含格式错误 JSON 的哨兵
        返回空字典 ``{}``——停止仍然生效（存在性是权威的），
        只是其归属信息不可读。
    """
    path = broker_halt_path(broker) if broker is not None else halt_path()
    if not path.exists():
        return None
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    if not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


# --- 抢先停止动作钩子（SPEC §7.5 组件 6）--------------------------------
#
# 上面的函数是 LLM 无关的*触发器*（文件系统哨兵）。下面的钩子是*动作*
# 管道：运行器注册一个每券商可调用对象（实际上是绑定了券商可调用对象的
# ``src.live.runtime.flatten.flatten_and_cancel`` 闭包），并在观察到触发时
# 通过 :func:`on_halt_action` 调用它——取消挂起订单和（根据授权令）平仓，
# 而不仅仅是拒绝下一笔订单。
#
# 这故意是一个独立的注册/调用对，而不是在 :func:`trip_halt` 内自动触发：
# ``trip_halt`` 必须保持为纯粹的、副作用有界的哨兵写入器（用户/看门狗
# 也可以通过直接 touch 文件来触发开关，完全绕过 ``trip_halt``——参见
# SPEC §授权 4.1）。观察哨兵的运行器是驱动抢先动作的唯一位置，
# 因此券商调用的副作用永远不会与标志写入耦合。

from typing import Callable  # noqa: E402 — 增量导入保持在钩子部分局部

#: 每券商抢先停止动作，按券商标识索引。``None`` 键是当没有注册
#: 券商特定动作时使用的全局默认动作。
_HALT_ACTIONS: dict[str | None, Callable[[str], object]] = {}


def register_halt_action(
    action: Callable[[str], object], broker: str | None = None
) -> None:
    """注册运行器在观察到停止时执行的抢先动作。

    该动作由 :func:`on_halt_action` 以触发的券商标识调用。
    注册对每个键是幂等的：后续注册替换先前的注册。注册不会触发或检查停止——
    它仅连接动作；文件系统哨兵仍然是唯一的、LLM 无关的触发器。

    Args:
        action: 在触发时以 ``action(broker)`` 调用的可调用对象。
            生产环境中它包装了 :func:`src.live.runtime.flatten.flatten_and_cancel`，
            并绑定了券商的 READ/submit 可调用对象。
        broker: 此动作适用的券商，或 ``None``（默认）以注册用于任何
            缺少特定动作的券商的回退动作。
    """
    _HALT_ACTIONS[broker] = action


def unregister_halt_action(broker: str | None = None) -> bool:
    """移除先前注册的抢先停止动作。

    Args:
        broker: 要移除动作的券商标识，或 ``None`` 表示全局回退。

    Returns:
        如果已注册动作被移除则返回 ``True``，否则返回 ``False``。
    """
    return _HALT_ACTIONS.pop(broker, None) is not None


def on_halt_action(broker: str) -> object | None:
    """为已触发的 ``broker`` 运行已注册的抢先停止动作。

    由运行器在观察到 HALT 哨兵后调用（通过 :func:`halt_flag_set`）——
    它执行取消挂起订单 + 可选的平仓扫描。券商特定动作优先于全局回退。
    如果两者都未注册，则为空操作（协作的订单时门控仍然会阻止所有未来订单）。

    动作自身的异常不会在此处被吞没：平仓失败是关键性的，必须传播到
    运行器的错误处理/审计。（每券商调用的不重试处理存在于动作本身内部。）

    Args:
        broker: 通道已停止的券商标识。

    Returns:
        已注册动作返回的任何内容（例如平仓报告字典），
        或当 ``broker`` 没有注册动作时返回 ``None``。
    """
    action = _HALT_ACTIONS.get(broker) or _HALT_ACTIONS.get(None)
    if action is None:
        logger.warning(
            "halt observed for broker=%s but no preemptive action registered "
            "(cooperative gate still blocks future orders)",
            broker,
        )
        return None
    logger.warning("running preemptive halt action for broker=%s", broker)
    return action(broker)
