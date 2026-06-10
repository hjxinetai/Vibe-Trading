"""实盘运行时的壁钟调度器（SPEC.md §7.5 #1）。

遵循nanobot的 ``cron/service.py`` 形状：一个asyncio定时器，休眠直到
所有作业中最早的 ``next_run_at``，触发到期作业，推进每个已触发作业的
``next_run_at``，然后重新休眠。休眠被**封顶**于一个重新检查间隔
（默认5分钟），因此远期作业仍会定期唤醒循环——防御壁钟跳变、
休眠期间添加的作业以及主机挂起/恢复的漂移。

时间全程使用epoch毫秒。每个纯决策辅助函数显式接收 ``now_ms``
（内部不读壁钟），因此调度逻辑无需休眠或冻结时钟即可进行单元测试。
只有异步运行循环通过可注入的 ``now_fn`` 读取真实时钟。

调度器在内存中持有实盘作业集，并按到期作业调用异步
``on_fire(job)`` 回调；集合的持久化是
:class:`src.live.runtime.jobstore.JobStore` 的职责，在此保持正交。
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable

logger = logging.getLogger(__name__)

#: 循环在重新检查前最长休眠时间的硬上限，即使下一个作业在远期。
#: 约束时钟漂移/挂起-恢复盲区。
DEFAULT_MAX_RECHECK_MS = 5 * 60 * 1000

#: 当作业的 ``schedule`` 是裸/空/未知规格时应用的默认节奏——
#: 监控仍在合理间隔上触发，而非永远不触发。
DEFAULT_INTERVAL_MS = 60 * 1000

NowFn = Callable[[], int]
FireCallback = Callable[["Job"], Awaitable[None]]


def _now_ms() -> int:
    """返回当前壁钟时间的epoch毫秒数。

    Returns:
        自Unix纪元以来的毫秒数。
    """
    return int(time.time() * 1000)


@dataclass
class Job:
    """一个已调度的实盘运行时作业。

    ``next_run_at`` 被设计为可变的：调度器在每次触发后原地推进它
    （冻结的DTO会强制每个tick复制并重新插入，没有收益，且作业的
    身份是其 ``id`` 而非运行时间）。所有其他字段在构造后视为不可变。

    Attributes:
        id: 稳定的唯一标识符（也是调度器集合中的键）。
        next_run_at: 下次调度触发的epoch毫秒时间戳。随作业递归
            由调度器修改。
        schedule: 调度规格。``"interval:<ms>"`` 每 ``<ms>`` 毫秒递归；
            ``"once"``（或任何无法识别的规格）仅触发一次然后被移除。
            更高级别的市场时段/事件触发器（SPEC #4）在此基础上分层，
            超出本模块范围。
        payload: 随作业携带的不透明、JSON可序列化应用数据
            （例如授权令id/监控目标）。调度器从不检查它；
            由作业存储原样往返。
    """

    id: str
    next_run_at: int
    schedule: str
    payload: dict | None = field(default=None)

    def interval_ms(self) -> int | None:
        """返回递归间隔（毫秒），或一次性作业返回 ``None``。

        Returns:
            ``"interval:<ms>"`` 调度的间隔，``"once"`` 调度的 ``None``，
            以及任何其他（非空）已识别但裸规格的 :data:`DEFAULT_INTERVAL_MS`，
            以便配置错误的作业仍在合理节奏上监控，而非静默永不递归。
        """
        spec = (self.schedule or "").strip().lower()
        if spec == "once":
            return None
        if spec.startswith("interval:"):
            raw = spec.split(":", 1)[1].strip()
            try:
                ms = int(raw)
            except ValueError:
                return DEFAULT_INTERVAL_MS
            return ms if ms > 0 else DEFAULT_INTERVAL_MS
        return DEFAULT_INTERVAL_MS


def earliest_next_run(jobs: list[Job]) -> int | None:
    """返回 ``jobs`` 中最小的 ``next_run_at``。

    Args:
        jobs: 当前作业集。

    Returns:
        最早的调度触发时间（epoch毫秒），或无作业时为 ``None``。
    """
    if not jobs:
        return None
    return min(job.next_run_at for job in jobs)


def due_jobs(jobs: list[Job], now_ms: int) -> list[Job]:
    """返回 ``next_run_at`` 在 ``now_ms`` 之前或等于 ``now_ms`` 的作业。

    Args:
        jobs: 当前作业集。
        now_ms: 参考时间（epoch毫秒）。

    Returns:
        到期作业，按 ``next_run_at`` 升序排列，以便最早到期的先触发。
    """
    return sorted(
        (job for job in jobs if job.next_run_at <= now_ms),
        key=lambda job: job.next_run_at,
    )


def compute_sleep_ms(jobs: list[Job], now_ms: int, max_recheck_ms: int) -> int:
    """计算循环在下次检查前应休眠多长时间。

    Args:
        jobs: 当前作业集。
        now_ms: 参考时间（epoch毫秒）。
        max_recheck_ms: 返回休眠时间的硬上限，以便远期作业仍定期唤醒循环。

    Returns:
        非负休眠时长（毫秒），限制在 ``[0, max_recheck_ms]``。
        无作业时返回 ``max_recheck_ms``（空闲轮询）。作业已到期时
        返回 ``0``，以便循环立即触发。
    """
    earliest = earliest_next_run(jobs)
    if earliest is None:
        return max_recheck_ms
    delta = earliest - now_ms
    if delta <= 0:
        return 0
    return min(delta, max_recheck_ms)


def advance_after_fire(job: Job, now_ms: int) -> bool:
    """推进已触发作业的 ``next_run_at``；报告其是否应保留。

    递归作业被重新调度到 ``now_ms`` 之后一个间隔（而非旧的
    ``next_run_at`` 之后），因此延迟触发的作业——因为主机被挂起
    或循环繁忙——不会立即重新触发积压的错过时段。一次性作业不被推进。

    Args:
        job: 刚触发的作业。递归时原地修改。
        now_ms: 作业触发的时间（epoch毫秒）。

    Returns:
        如果作业递归且应保留在集合中则为 ``True``，如果是一次性
        且应移除则为 ``False``。
    """
    interval = job.interval_ms()
    if interval is None:
        return False
    job.next_run_at = now_ms + interval
    return True


class Scheduler:
    """基于内存作业集的异步壁钟调度器。

    生命周期：:meth:`start` 在运行中的事件循环上生成循环任务；
    :meth:`stop` 取消并等待它。:meth:`add_job` / :meth:`remove_job`
    修改实盘集合并唤醒循环，使新添加的近期作业不会被长休眠阻塞。

    调度器本身不持久化任何内容——在运行器层与
    :class:`src.live.runtime.jobstore.JobStore` 配对使用。

    Attributes:
        on_fire: 每个到期作业每次触发的异步回调。
    """

    def __init__(
        self,
        on_fire: FireCallback,
        *,
        max_recheck_ms: int = DEFAULT_MAX_RECHECK_MS,
        now_fn: NowFn = _now_ms,
    ) -> None:
        """初始化调度器。

        Args:
            on_fire: 每个到期 :class:`Job` 调用的异步回调。其抛出的
                异常被记录并吞没，因此一个坏作业不会杀死循环或饿死同伴。
            max_recheck_ms: 循环休眠的上限（参见 :func:`compute_sleep_ms`）。
            now_fn: 可注入的壁钟源，返回epoch毫秒。在测试中覆盖以使
                循环具有确定性。
        """
        self._on_fire = on_fire
        self._max_recheck_ms = max_recheck_ms
        self._now_fn = now_fn
        self._jobs: dict[str, Job] = {}
        self._task: asyncio.Task | None = None
        self._wakeup: asyncio.Event = asyncio.Event()
        self._stopping = False

    def jobs(self) -> list[Job]:
        """返回当前作业的快照列表。

        Returns:
            实盘 :class:`Job` 对象的新列表（列表是副本；
            作业本身是实盘实例）。
        """
        return list(self._jobs.values())

    def add_job(self, job: Job) -> None:
        """添加或替换作业并唤醒循环。

        Args:
            job: 要调度的作业。相同 ``id`` 的现有作业被替换
                （重启时幂等重新注册）。
        """
        self._jobs[job.id] = job
        self._wakeup.set()

    def remove_job(self, job_id: str) -> bool:
        """按id移除作业并唤醒循环。

        Args:
            job_id: 要移除的作业id。

        Returns:
            如果作业被移除则为 ``True``，如果不存在则为 ``False``。
        """
        existed = self._jobs.pop(job_id, None) is not None
        if existed:
            self._wakeup.set()
        return existed

    def start(self) -> None:
        """在运行中的事件循环上启动调度器循环。

        幂等：在已运行时调用 :meth:`start` 是空操作。

        Raises:
            RuntimeError: 如果没有运行中的事件循环。
        """
        if self._task is not None and not self._task.done():
            return
        self._stopping = False
        loop = asyncio.get_running_loop()
        self._task = loop.create_task(self._run(), name="live-scheduler")

    async def stop(self) -> None:
        """停止调度器循环并等待其拆卸。

        幂等：在未运行时调用 :meth:`stop` 是空操作。可从循环运行
        的同一事件循环中安全调用。
        """
        self._stopping = True
        self._wakeup.set()
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    async def _run(self) -> None:
        """核心循环：休眠直到最早到期作业，触发它，重复。

        休眠可被 :attr:`_wakeup` 中断，因此 ``add_job`` /
        ``remove_job`` / ``stop`` 立即生效，而非在当前休眠到期后。
        """
        while not self._stopping:
            now = self._now_fn()
            sleep_ms = compute_sleep_ms(self.jobs(), now, self._max_recheck_ms)
            if sleep_ms > 0:
                await self._sleep_or_wake(sleep_ms)
                if self._stopping:
                    break
                continue
            await self._fire_due(now)

    async def _sleep_or_wake(self, sleep_ms: int) -> None:
        """休眠 ``sleep_ms`` 或直到被集合变更/停止唤醒。

        Args:
            sleep_ms: 休眠时长（毫秒）。
        """
        self._wakeup.clear()
        try:
            await asyncio.wait_for(self._wakeup.wait(), timeout=sleep_ms / 1000.0)
        except asyncio.TimeoutError:
            pass

    async def _fire_due(self, now_ms: int) -> None:
        """触发 ``now_ms`` 时刻到期的每个作业，并重新调度/移除。

        Args:
            now_ms: 到期判定的参考时间（epoch毫秒）。
        """
        for job in due_jobs(self.jobs(), now_ms):
            try:
                await self._on_fire(job)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.error("live scheduler on_fire failed for job %s", job.id, exc_info=True)
            keep = advance_after_fire(job, now_ms)
            if not keep:
                self._jobs.pop(job.id, None)
