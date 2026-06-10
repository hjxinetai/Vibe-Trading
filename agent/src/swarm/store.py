"""Swarm 多代理系统 — 运行状态持久化。

基于文件系统的 SwarmRun 持久化。目录结构：
    .swarm/runs/{run_id}/
    ├── run.json         # SwarmRun 状态（原子写入）
    ├── events.jsonl     # 仅追加事件日志
    ├── tasks/           # 任务状态文件
    ├── inboxes/         # 代理消息收件箱
    └── artifacts/       # 代理输出
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from src.swarm.models import SwarmEvent, SwarmRun
from src.tools.redaction import redact_internal_paths


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _last_event_timestamp(events_file: Path) -> datetime | None:
    """返回 ``events.jsonl`` 最后一行的时间戳。

    由过期运行收割器使用。当文件缺失、为空或尾部行无法解析时
    返回 ``None``——调用者将其视为"无存活信号"并跳过该运行。
    """
    if not events_file.exists():
        return None
    try:
        text = events_file.read_text(encoding="utf-8")
    except OSError:
        return None
    for line in reversed(text.splitlines()):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            payload = json.loads(stripped)
        except ValueError:
            continue
        return _parse_iso(payload.get("timestamp"))
    return None


def swarm_runs_root() -> Path:
    """swarm 运行持久化位置的唯一真相来源。

    swarm 存储（mcp_server）和运行目录沙箱白名单
    （src.tools.path_utils）必须在此路径上达成一致。
    它们之前各自独立推导 ``<agent_root>/.swarm/runs``；
    在一种打包布局中，两个锚点解析不同，静默地将每个工作器
    run_dir 放到了白名单之外（P03-A）。在此处一次性推导，
    防止存储位置和白名单再次漂移。
    """
    return Path(__file__).resolve().parents[2] / ".swarm" / "runs"


_TRANSIENT_WINERRORS = (5, 32)  # ERROR_ACCESS_DENIED, ERROR_SHARING_VIOLATION
_REPLACE_ATTEMPTS = 6
_REPLACE_BACKOFF = (0.025, 0.05, 0.1, 0.2, 0.4)  # 秒；长度 == 尝试次数 - 1


def _is_transient_windows_error(exc: OSError) -> bool:
    """对 os.replace 上的 Windows 访问/共享竞态返回 True。

    ``winerror`` 仅在 Windows 上设置；``getattr`` 在 POSIX 上
    保持硬编码 False，因此重试路径仅限 Windows，POSIX 行为不变。
    """
    return getattr(exc, "winerror", None) in _TRANSIENT_WINERRORS


def _replace_with_retry(tmp: Path, target: Path) -> None:
    """在 Windows 并发访问竞态上重试的 ``os.replace``。

    持有 ``target`` 打开的读取者（例如轮询路径上的 ``load_run``）
    会使 Windows 因 WinError 5/32 而重命名失败。POSIX 的
    ``os.replace`` 是原子的，永远不会抛出这些错误，因此在非
    Windows 上此循环只运行一次——无行为变更。非瞬态错误立即
    重新抛出；最后一个瞬态错误在预算用尽后重新抛出。
    """
    for attempt in range(_REPLACE_ATTEMPTS):
        try:
            os.replace(tmp, target)
            return
        except OSError as exc:
            if not _is_transient_windows_error(exc):
                raise
            if attempt == _REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(_REPLACE_BACKOFF[attempt])


class SwarmStore:
    """基于文件的 SwarmRun 持久化存储。

    每次运行存储在 base_dir/{run_id}/ 下。run.json 使用原子写入
    （先写 .tmp 再重命名）以防止损坏。events.jsonl 仅追加，
    支持基于偏移量的 SSE 流式读取。

    Attributes:
        base_dir: 存储根目录，通常为 agent/.swarm/runs。
    """

    def __init__(self, base_dir: Path) -> None:
        """初始化 SwarmStore。

        Args:
            base_dir: 存储根目录路径。
        """
        self.base_dir = base_dir
        self._write_lock = threading.Lock()

    def run_dir(self, run_id: str) -> Path:
        """返回给定运行的目录路径。

        Args:
            run_id: 运行标识符。

        Returns:
            运行目录路径。
        """
        return self.base_dir / run_id

    def create_run(self, run: SwarmRun) -> Path:
        """为新运行创建目录结构并写入初始状态。

        Args:
            run: SwarmRun 实例。

        Returns:
            创建的运行目录路径。

        Raises:
            FileExistsError: 如果运行目录已存在。
        """
        rd = self.run_dir(run.id)
        rd.mkdir(parents=True, exist_ok=False)
        (rd / "tasks").mkdir()
        (rd / "inboxes").mkdir()
        (rd / "artifacts").mkdir()
        self._atomic_write(rd / "run.json", run.model_dump_json(indent=2))
        return rd

    def load_run(self, run_id: str) -> SwarmRun | None:
        """加载给定运行的状态。

        Args:
            run_id: 运行标识符。

        Returns:
            SwarmRun 实例，如果未找到则返回 None。
        """
        run_file = self.run_dir(run_id) / "run.json"
        if not run_file.exists():
            return None
        # 文件可能在并发写入者替换期间被读取；在放弃之前重试
        # 瞬态读取/解析失败（与 _replace_with_retry 相同的竞态，
        # 读取侧）。
        last: Exception | None = None
        for attempt in range(_REPLACE_ATTEMPTS):
            try:
                return SwarmRun.model_validate_json(run_file.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                last = exc
                if attempt < len(_REPLACE_BACKOFF):
                    time.sleep(_REPLACE_BACKOFF[attempt])
        assert last is not None  # 循环体设置 `last` 或返回
        raise type(last)(redact_internal_paths(str(last))) from None

    def update_run(self, run: SwarmRun) -> None:
        """原子更新运行状态。

        Args:
            run: 更新后的 SwarmRun 实例。

        Raises:
            FileNotFoundError: 如果运行目录不存在。
        """
        rd = self.run_dir(run.id)
        if not rd.exists():
            raise FileNotFoundError(f"Run directory not found: {rd.name}")
        self._atomic_write(rd / "run.json", run.model_dump_json(indent=2))

    def list_runs(self, limit: int = 50) -> list[SwarmRun]:
        """列出所有运行，按 created_at 降序排列。

        Args:
            limit: 返回的最大运行数。

        Returns:
            SwarmRun 实例列表。
        """
        if not self.base_dir.exists():
            return []

        runs: list[SwarmRun] = []
        for entry in self.base_dir.iterdir():
            if not entry.is_dir():
                continue
            run_file = entry / "run.json"
            if run_file.exists():
                try:
                    run = SwarmRun.model_validate_json(run_file.read_text(encoding="utf-8"))
                    runs.append(run)
                except (json.JSONDecodeError, ValueError):
                    continue

        runs.sort(key=lambda r: r.created_at, reverse=True)
        return runs[:limit]

    def append_event(self, run_id: str, event: SwarmEvent) -> None:
        """向 events.jsonl 追加事件。

        Args:
            run_id: 运行标识符。
            event: 要追加的事件。

        Raises:
            FileNotFoundError: 如果运行目录不存在。
        """
        rd = self.run_dir(run_id)
        if not rd.exists():
            raise FileNotFoundError(f"Run directory not found: {rd.name}")
        events_file = rd / "events.jsonl"
        with self._write_lock:
            with events_file.open("a", encoding="utf-8") as f:
                f.write(event.model_dump_json() + "\n")

    def read_events(self, run_id: str, after_index: int = 0) -> list[SwarmEvent]:
        """读取事件日志，支持偏移量用于 SSE 增量流式传输。

        Args:
            run_id: 运行标识符。
            after_index: 跳过前 N 个事件，从第 N+1 个事件开始返回。

        Returns:
            SwarmEvent 实例列表。
        """
        events_file = self.run_dir(run_id) / "events.jsonl"
        if not events_file.exists():
            return []

        events: list[SwarmEvent] = []
        lines = events_file.read_text(encoding="utf-8").strip().splitlines()
        for line in lines[after_index:]:
            stripped = line.strip()
            if stripped:
                events.append(SwarmEvent.model_validate_json(stripped))
        return events

    def hydrate_run(self, run: SwarmRun) -> SwarmRun:
        """返回合并了实时 ``tasks/*.json`` 的 ``run`` 副本。

        ``run.json`` 仅在启动和完成时获得完整快照；按任务文件
        是执行期间的实时真相来源。读取者（MCP / API / 代理工具）
        在序列化之前调用此方法，使调用者看到实际的任务进度
        而非过时的快照。

        纯函数：无磁盘写入，通过 :meth:`pydantic.BaseModel.model_copy`
        返回新的 ``SwarmRun``。当无任务文件存在时回退到
        未更改的 ``run``。
        """
        from src.swarm.task_store import TaskStore

        tasks_dir = self.run_dir(run.id) / "tasks"
        if not tasks_dir.exists():
            return run
        live = TaskStore(self.run_dir(run.id)).load_all()
        if not live:
            return run
        by_id = {task.id: task for task in live}
        merged = [by_id.get(task.id, task) for task in run.tasks]
        # 暴露仅存在于实时存储中的任务（防御性——DAG 验证在
        # start_run 时运行，因此不应发生，但未来修改任务集的
        # 调用者不会静默丢弃任务）。
        seen = {task.id for task in merged}
        merged.extend(task for tid, task in by_id.items() if tid not in seen)
        return run.model_copy(update={"tasks": merged})

    def compute_stale_threshold(self, run: SwarmRun) -> float:
        """每个运行的静默预算，超过后 ``running`` 运行被视为已废弃。

        由于 ``HeartbeatTimer`` 在 swarm 工作器中包裹了
        ``registry.execute``，events.jsonl 尾部在工具调用运行时
        每隔 ``SWARM_HEARTBEAT_INTERVAL_S``（默认 3 秒）获得一条
        新记录。连续缺失约 10 次心跳意味着宿主已停止推进——因此
        自然阈值为 ``心跳 × 10``（默认约 30 秒）。

        我们将上限钳制为 ``max(代理.timeout × (重试+1)) + 60秒``，
        这样配置错误/禁用的心跳（例如间隔设为 10 分钟）不会将
        检测延迟推过运行自身的重试预算。同时保持 60 秒下限，
        以免过紧的心跳在常规亚秒级事件间隔上误报。

        Returns:
            事件静默秒数，超过后应收割运行。
        """
        try:
            interval = float(os.getenv("SWARM_HEARTBEAT_INTERVAL_S", "3.0"))
        except ValueError:
            interval = 3.0
        heartbeat_floor = max(60.0, interval * 10.0)

        agent_budgets = [
            max(1, int(agent.timeout_seconds or 300)) * (max(0, int(agent.max_retries)) + 1)
            for agent in run.agents
        ]
        retry_ceiling = (max(agent_budgets) if agent_budgets else 300) + 60

        return float(max(60.0, min(heartbeat_floor, retry_ceiling)))

    def is_run_stale(self, run: SwarmRun, *, now: datetime | None = None) -> bool:
        """只读检查：此 ``running`` 运行是否超过其阈值静默？

        读取路径（向调用者返回 ``is_stale`` 而不写入）和收割器
        （仅在此返回 True 时标记为失败）均使用此方法。对任何
        非运行中的运行返回 False，使调用者不会意外标记
        已完成/已取消的运行。
        """
        from src.swarm.models import RunStatus

        if run.status != RunStatus.running:
            return False
        last_activity = _last_event_timestamp(self.run_dir(run.id) / "events.jsonl")
        last_activity = last_activity or _parse_iso(run.created_at)
        if last_activity is None:
            return False
        now = now or datetime.now(timezone.utc)
        return (now - last_activity).total_seconds() > self.compute_stale_threshold(run)

    def reconcile_run(self, run: SwarmRun, *, write: bool = True) -> SwarmRun:
        """"此运行实际是什么状态"的唯一真相来源。

        三层变换，按顺序应用于 ``run``：

        1. **水合**：将实时 ``tasks/*.json`` 合并到 ``run.tasks``，
           使调用者永远不会看到过时的运行启动快照。
        2. **终止恢复**：如果每个任务都已终止但 ``run.status``
           仍为 ``running``，从任务状态推导真实运行状态
           （全部完成 → ``completed``；有失败 → ``failed``；
           否则 ``cancelled``），并从最后完成的任务摘要填充
           ``final_report``。处理"宿主在最后一次层同步和完成
           之间崩溃"的情况。
        3. **过期收割**：如果运行仍为 ``running`` 且超过基于心跳
           的阈值，将非终止任务标记为带诊断错误的 ``failed``，
           并将运行标记为 ``failed``。

        ``write=True`` 将任何状态变更持久化到 ``run.json`` /
        ``tasks/*.json`` 并追加恢复事件。``write=False`` 仅在
        内存中返回协调后的视图——由 ``list_runs`` 使用，这样
        20 行列表不会触发 20 次磁盘写入（下次读取任何受影响行
        时会在需要时持久化）。

        Args:
            run: 从 ``run.json`` 加载的 ``SwarmRun``。
            write: 如果恢复状态与磁盘不同则持久化。

        Returns:
            协调后的 ``SwarmRun``（新实例——原始实例不被修改）。
        """
        from src.swarm.models import RunStatus, TaskStatus

        hydrated = self.hydrate_run(run)
        now = datetime.now(timezone.utc)
        terminal_run = {RunStatus.completed, RunStatus.failed, RunStatus.cancelled}
        terminal_task = {TaskStatus.completed, TaskStatus.failed, TaskStatus.cancelled}

        if hydrated.status in terminal_run:
            return hydrated

        all_terminal = bool(hydrated.tasks) and all(t.status in terminal_task for t in hydrated.tasks)
        if all_terminal:
            recovered = self._recover_terminal(hydrated, now=now)
            if write and recovered is not hydrated:
                self._persist_recovery(recovered, kind="run_recovered_terminal", reason="all tasks terminal")
            return recovered

        if self.is_run_stale(hydrated, now=now):
            reaped = self._reap_stale(hydrated, now=now)
            if write and reaped is not hydrated:
                threshold = int(self.compute_stale_threshold(hydrated))
                self._persist_recovery(
                    reaped,
                    kind="run_reaped",
                    reason=f"no event for >{threshold}s; host process likely exited",
                    extra={"stale_seconds": threshold},
                )
            return reaped

        return hydrated

    def _recover_terminal(self, run: SwarmRun, *, now: datetime) -> SwarmRun:
        """纯函数：从已终止的任务推导终止的 SwarmRun。"""
        from src.swarm.models import RunStatus, TaskStatus

        statuses = {t.status for t in run.tasks}
        if statuses <= {TaskStatus.completed}:
            new_status = RunStatus.completed
        elif TaskStatus.failed in statuses:
            new_status = RunStatus.failed
        elif statuses <= {TaskStatus.cancelled, TaskStatus.completed}:
            new_status = RunStatus.cancelled
        else:
            new_status = RunStatus.failed

        final_report = run.final_report
        if new_status == RunStatus.completed and not final_report:
            for task in reversed(run.tasks):
                if task.summary:
                    final_report = task.summary
                    break

        return run.model_copy(
            update={
                "status": new_status,
                "completed_at": run.completed_at or now.isoformat(),
                "final_report": final_report,
            }
        )

    def _reap_stale(self, run: SwarmRun, *, now: datetime) -> SwarmRun:
        """纯函数：将非终止任务标记为失败；从任务推导运行状态。"""
        from src.swarm.models import RunStatus, TaskStatus

        terminal_task = {TaskStatus.completed, TaskStatus.failed, TaskStatus.cancelled}
        last_event_at = _last_event_timestamp(self.run_dir(run.id) / "events.jsonl")
        threshold = int(self.compute_stale_threshold(run))
        error_msg = (
            f"Run reaped: no event for >{threshold}s "
            f"(last event at {last_event_at.isoformat() if last_event_at else 'never'}); "
            "host process likely exited before completion."
        )

        updated_tasks = []
        for task in run.tasks:
            if task.status in terminal_task:
                updated_tasks.append(task)
            else:
                updated_tasks.append(
                    task.model_copy(
                        update={
                            "status": TaskStatus.failed,
                            "error": error_msg,
                            "completed_at": now.isoformat(),
                        }
                    )
                )

        # 与终止恢复相同的推导——如果宿主死亡前所有任务恰好都已完成，
        # 则运行是 completed 而非 failed。
        post = run.model_copy(update={"tasks": updated_tasks})
        return self._recover_terminal(post, now=now)

    def _persist_recovery(
        self,
        run: SwarmRun,
        *,
        kind: str,
        reason: str,
        extra: dict | None = None,
    ) -> None:
        """将协调后的 SwarmRun 写回磁盘并追加恢复事件。

        幂等的：当相同类型的恢复事件已存在时，磁盘更新仍会运行
        （使重复读取者收敛），但不追加第二个事件。
        """
        from src.swarm.task_store import TaskStore

        try:
            task_store = TaskStore(self.run_dir(run.id))
            for task in run.tasks:
                task_store.save_task(task)
            self.update_run(run)
        except Exception:  # pragma: no cover — 尽力清理
            logger = __import__("logging").getLogger(__name__)
            logger.warning("Failed to persist reconciliation for run %s", run.id, exc_info=True)
            return

        existing = self.read_events(run.id)
        if any(e.type == kind for e in existing):
            return
        try:
            data = {"reason": reason}
            if extra:
                data.update(extra)
            self.append_event(
                run.id,
                SwarmEvent(
                    type=kind,
                    data=data,
                    timestamp=datetime.now(timezone.utc).isoformat(),
                ),
            )
        except Exception:  # pragma: no cover
            pass

    def reap_stale_running_runs(self) -> list[str]:
        """扫描所有运行目录并协调每一个。

        返回状态从 ``running`` 翻转为终止状态的运行 ID——
        用于日志/遥测和显式的 ``reap_stale_runs`` MCP 工具。
        """
        from src.swarm.models import RunStatus

        if not self.base_dir.exists():
            return []

        reaped: list[str] = []
        for entry in self.base_dir.iterdir():
            if not entry.is_dir():
                continue
            run = self.load_run(entry.name)
            if run is None or run.status != RunStatus.running:
                continue
            reconciled = self.reconcile_run(run, write=True)
            if reconciled.status != RunStatus.running:
                reaped.append(run.id)
        return reaped

    def _atomic_write(self, path: Path, content: str) -> None:
        """原子写入文件：先写 .tmp 再重命名。

        Args:
            path: 目标文件路径。
            content: 文件内容。
        """
        tmp_path = path.with_suffix(".tmp")
        with self._write_lock:
            tmp_path.write_text(content, encoding="utf-8")
            _replace_with_retry(tmp_path, path)
