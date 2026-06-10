"""长时间运行工具的进度发射通道。

两种机制：
  * 工具级心跳：后台定时器在工具运行期间每隔 N 秒触发一次保活事件，
    使 UI 不会看起来卡死。由代理循环驱动，对工具透明。
  * 结构化进度：工具可以通过 ``emit_progress()`` 选择性发布
    量化的状态（阶段、当前/总计、消息）。通过线程局部发射器
    路由回代理循环的事件通道，该发射器在工具执行前设置。

线程模型：工具在 ``ToolRegistry.execute`` 中同步运行，来自
工作线程（读取批次）或主循环线程（写入）。``threading.local``
槽保存每线程的发射器，因此即使多个只读工具并行运行，
结构化进度也能流回正确的 AgentLoop 实例。
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ProgressEvent:
    """工具执行过程中发出的结构化进度事件。

    属性：
        tool：工具名称（由循环填充，工具不提供此字段）。
        stage：简短的阶段标签，如 ``loading_data`` 或 ``simulating``。
        current：当前单位计数（如第 23 页，共 100 页）。可选。
        total：总单位计数。可选。
        message：自由格式的人类可读详情。
        elapsed_s：自工具启动以来的秒数。
        ts：挂钟时间戳。
    """

    tool: str = ""
    stage: str = ""
    current: Optional[int] = None
    total: Optional[int] = None
    message: str = ""
    elapsed_s: float = 0.0
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        """返回用于 SSE 负载的可 JSON 序列化字典。"""
        return {
            "tool": self.tool,
            "stage": self.stage,
            "current": self.current,
            "total": self.total,
            "message": self.message,
            "elapsed_s": round(self.elapsed_s, 2),
            "ts": self.ts,
        }


# 线程局部发射器槽。代理循环在调用工具前将 ``_local.emit`` 设置为可调用对象，
# 调用后清除，因此同一线程上运行的工具可以发布结构化进度而无需循环导入。
_local = threading.local()


def _set_emitter(emit: Optional[Callable[[ProgressEvent], None]]) -> None:
    """为当前线程安装活跃的进度发射器。

    参数：
        emit：消费 ``ProgressEvent`` 的可调用对象。传入 ``None`` 以清除。
    """
    if emit is None:
        if hasattr(_local, "emit"):
            del _local.emit
        return
    _local.emit = emit


def _get_emitter() -> Optional[Callable[[ProgressEvent], None]]:
    """返回当前线程上的活跃发射器（如果有的话）。"""
    return getattr(_local, "emit", None)


def emit_progress(
    stage: str = "",
    *,
    current: Optional[int] = None,
    total: Optional[int] = None,
    message: str = "",
) -> None:
    """从工具中发布结构化进度事件。

    在活跃的工具上下文之外调用时静默无操作（例如在直接调用工具的
    单元测试中）。绝不会抛出异常。

    参数：
        stage：简短的阶段标签。
        current：当前单位计数。
        total：总单位计数。
        message：自由格式的人类可读详情。
    """
    emit = _get_emitter()
    if emit is None:
        return
    try:
        event = ProgressEvent(
            stage=stage,
            current=current,
            total=total,
            message=message,
        )
        emit(event)
    except Exception:
        # 进度发射绝不能中断工具。
        pass


class HeartbeatTimer:
    """在工具运行期间发射保活心跳的后台线程。

    作为上下文管理器用于单个工具调用：

        with HeartbeatTimer(tool_name="run_backtest", interval=3.0, emit=fn):
            result = registry.execute(...)

    定时器每隔 ``interval`` 秒唤醒一次，调用 ``emit`` 并传入
    包含 ``tool`` 和 ``elapsed_s`` 的字典。在上下文退出时干净地停止；
    ``join`` 有超时限制，因此卡死的发射器不会导致循环死锁。
    """

    def __init__(
        self,
        tool_name: str,
        interval: float,
        emit: Callable[[Dict[str, Any]], None],
    ) -> None:
        """初始化心跳定时器（直到 ``__enter__`` 才启动）。

        参数：
            tool_name：在每次心跳负载中显示的工具名称。
            interval：心跳间隔秒数。小于 0.5 的值会被钳制。
            emit：每次心跳时调用的回调函数。
        """
        self._tool_name = tool_name
        requested_interval = float(interval)
        self._interval = max(0.5, requested_interval)
        if requested_interval < 0.5:
            logger.warning(
                "HeartbeatTimer interval %s clamped to 0.5s", interval
            )
        self._emit = emit
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._t0 = 0.0

    def __enter__(self) -> "HeartbeatTimer":
        self._t0 = time.perf_counter()
        self._thread = threading.Thread(
            target=self._run,
            name=f"heartbeat-{self._tool_name}",
            daemon=True,
        )
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)

    def _run(self) -> None:
        """心跳循环：等待 + 发射，直到停止事件触发。"""
        while not self._stop_event.wait(self._interval):
            elapsed = time.perf_counter() - self._t0
            try:
                self._emit({"tool": self._tool_name, "elapsed_s": round(elapsed, 2)})
            except Exception:
                # 失败的回调绝不能使心跳线程崩溃。
                pass
