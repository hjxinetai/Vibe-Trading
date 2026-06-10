"""Swarm 读取边界的共享序列化辅助函数。

将 :class:`SwarmTask` 投影到 MCP 工具（``run_swarm`` / ``get_swarm_status`` /
``get_run_result``）和进程内 ``run_swarm`` 代理工具返回的每任务 JSON 字典的
唯一真相来源。

在此模块之前，每个边界各自维护自己的字段白名单，且三者都静默地
省略了 ``SwarmTask.error``：配置错误的提供商会产生 ``status="failed"``
但调用者能在任何地方看到的可诊断原因为零，即使错误已被捕获到磁盘上
（参见 P04）。
"""

from __future__ import annotations

from typing import Any

from src.tools.redaction import redact_internal_paths


def serialize_task(task: Any) -> dict:
    """将 SwarmTask 投影为其公开的每任务字典。

    ``error`` 和 ``iterations`` 始终包含，使失败或降级的任务
    在每个读取路径上都是可诊断的，而不仅仅是磁盘上的产物。
    """
    status = task.status.value if hasattr(task.status, "value") else str(task.status)
    return {
        "id": task.id,
        "agent_id": task.agent_id,
        "status": status,
        "summary": task.summary,
        "iterations": getattr(task, "worker_iterations", 0),
        "error": redact_internal_paths(getattr(task, "error", None)) or None,
        "started_at": getattr(task, "started_at", None),
        "completed_at": getattr(task, "completed_at", None),
        "depends_on": list(getattr(task, "depends_on", []) or []),
        "blocked_by": list(getattr(task, "blocked_by", []) or []),
    }


def run_level_error(run: Any) -> str | None:
    """第一个失败任务的错误，用于顶层 ``error`` 字段。

    当没有任务携带错误时返回 ``None``（显式 null，而非缺失键），
    使仅读取顶层的调用者仍能获得信号。
    """
    for task in getattr(run, "tasks", None) or []:
        err = getattr(task, "error", None)
        if err:
            return f"{task.id}/{task.agent_id}: {redact_internal_paths(err)}"
    return None
