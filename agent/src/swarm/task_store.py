"""Swarm 多代理系统 — 任务持久化和 DAG 算法。

每个任务独立存储为 tasks/task-{id}.json，支持完整 CRUD。
提供 DAG 算法：依赖解析、环检测和拓扑分层。
"""

from __future__ import annotations

import threading
from collections import defaultdict, deque
from pathlib import Path

from src.swarm.models import SwarmTask, TaskStatus


class TaskStore:
    """基于文件的任务持久化层。

    每个任务存储在 run_dir/tasks/task-{id}.json。

    Attributes:
        run_dir: 当前运行的根目录。
    """

    def __init__(self, run_dir: Path) -> None:
        """初始化 TaskStore。

        Args:
            run_dir: .swarm/runs/{run_id}/ 目录路径。
        """
        self.run_dir = run_dir
        self._tasks_dir = run_dir / "tasks"
        self._tasks_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _task_path(self, task_id: str) -> Path:
        """返回任务的文件路径。

        Args:
            task_id: 任务 ID。

        Returns:
            任务 JSON 文件路径。
        """
        return self._tasks_dir / f"task-{task_id}.json"

    def save_task(self, task: SwarmTask) -> None:
        """保存或覆盖任务状态。

        Args:
            task: SwarmTask 实例。
        """
        path = self._task_path(task.id)
        tmp_path = path.with_suffix(".tmp")
        with self._lock:
            tmp_path.write_text(task.model_dump_json(indent=2), encoding="utf-8")
            tmp_path.replace(path)

    def load_task(self, task_id: str) -> SwarmTask:
        """按 ID 加载任务。

        Args:
            task_id: 任务 ID。

        Returns:
            SwarmTask 实例。

        Raises:
            FileNotFoundError: 如果任务文件不存在。
        """
        path = self._task_path(task_id)
        if not path.exists():
            raise FileNotFoundError(f"Task not found: {path.name}")
        return SwarmTask.model_validate_json(path.read_text(encoding="utf-8"))

    def load_all(self) -> list[SwarmTask]:
        """加载当前运行的所有任务。

        Returns:
            按 ID 排序的 SwarmTask 列表。
        """
        tasks: list[SwarmTask] = []
        for path in sorted(self._tasks_dir.glob("task-*.json")):
            tasks.append(
                SwarmTask.model_validate_json(path.read_text(encoding="utf-8"))
            )
        return tasks

    def update_status(
        self, task_id: str, status: TaskStatus, **kwargs: str | int | list[str] | None
    ) -> SwarmTask:
        """更新任务状态和附加字段。

        Args:
            task_id: 任务 ID。
            status: 新状态。
            **kwargs: 可选字段，如 summary、error、completed_at、artifacts 等。

        Returns:
            更新后的 SwarmTask 实例。
        """
        task = self.load_task(task_id)
        updated_data = task.model_dump()
        updated_data["status"] = status
        for key, value in kwargs.items():
            if key in updated_data:
                updated_data[key] = value
        updated_task = SwarmTask.model_validate(updated_data)
        self.save_task(updated_task)
        return updated_task


def resolve_dependencies(tasks_dir: Path, completed_task_id: str) -> list[str]:
    """从所有下游任务的 blocked_by 中移除已完成任务 ID。

    扫描 tasks_dir 下的所有任务文件，从每个任务的 blocked_by 列表中
    移除 completed_task_id。如果任务的 blocked_by 变为空且其状态
    为 blocked，则标记为新解锁（pending）。

    Args:
        tasks_dir: tasks/ 目录路径。
        completed_task_id: 刚完成的任务 ID。

    Returns:
        新解锁的任务 ID 列表（blocked_by 从非空变为空）。
    """
    newly_unblocked: list[str] = []

    for path in tasks_dir.glob("task-*.json"):
        task = SwarmTask.model_validate_json(path.read_text(encoding="utf-8"))
        if completed_task_id not in task.blocked_by:
            continue

        new_blocked_by = [tid for tid in task.blocked_by if tid != completed_task_id]
        updated_data = task.model_dump()
        updated_data["blocked_by"] = new_blocked_by

        if not new_blocked_by and task.status == TaskStatus.blocked:
            updated_data["status"] = TaskStatus.pending
            newly_unblocked.append(task.id)

        updated_task = SwarmTask.model_validate(updated_data)
        tmp_path = path.with_suffix(".tmp")
        tmp_path.write_text(updated_task.model_dump_json(indent=2), encoding="utf-8")
        tmp_path.replace(path)

    return newly_unblocked


def validate_dag(tasks: list[SwarmTask]) -> None:
    """DFS 环检测，确保任务 DAG 无环。

    Args:
        tasks: SwarmTask 列表。

    Raises:
        ValueError: 如果检测到环；消息包含环路径。
    """
    graph: dict[str, list[str]] = {t.id: list(t.depends_on) for t in tasks}
    all_ids = {t.id for t in tasks}

    for task in tasks:
        for dep in task.depends_on:
            if dep not in all_ids:
                raise ValueError(
                    f"Task '{task.id}' depends on unknown task '{dep}'"
                )

    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[str, int] = {tid: WHITE for tid in all_ids}
    path: list[str] = []

    def dfs(node: str) -> None:
        """DFS 遍历以检测回边。

        Args:
            node: 当前节点 ID。

        Raises:
            ValueError: 如果检测到环。
        """
        color[node] = GRAY
        path.append(node)

        for neighbor in graph.get(node, []):
            if color[neighbor] == GRAY:
                cycle_start = path.index(neighbor)
                cycle = path[cycle_start:] + [neighbor]
                raise ValueError(
                    f"Cycle detected in task DAG: {' -> '.join(cycle)}"
                )
            if color[neighbor] == WHITE:
                dfs(neighbor)

        path.pop()
        color[node] = BLACK

    for tid in all_ids:
        if color[tid] == WHITE:
            dfs(tid)


def topological_layers(tasks: list[SwarmTask]) -> list[list[str]]:
    """Kahn 算法拓扑分层；同一层中的任务可以并行运行。

    Args:
        tasks: SwarmTask 列表（必须是有效的无环 DAG）。

    Returns:
        按执行顺序排列的层列表；每层包含可并行运行的任务 ID。

    Raises:
        ValueError: 如果 DAG 包含环（拓扑排序无法完成）。
    """
    in_degree: dict[str, int] = {t.id: 0 for t in tasks}
    dependents: dict[str, list[str]] = defaultdict(list)

    for task in tasks:
        in_degree[task.id] = len(task.depends_on)
        for dep in task.depends_on:
            dependents[dep].append(task.id)

    queue: deque[str] = deque(
        tid for tid, deg in in_degree.items() if deg == 0
    )

    layers: list[list[str]] = []
    processed = 0

    while queue:
        layer: list[str] = list(queue)
        queue.clear()
        layers.append(layer)
        processed += len(layer)

        for tid in layer:
            for downstream in dependents[tid]:
                in_degree[downstream] -= 1
                if in_degree[downstream] == 0:
                    queue.append(downstream)

    if processed != len(tasks):
        raise ValueError(
            f"DAG contains a cycle: processed {processed}/{len(tasks)} tasks"
        )

    return layers
