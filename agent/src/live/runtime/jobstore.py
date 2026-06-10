"""实盘运行时的持久化、崩溃安全作业存储（SPEC.md §7.5 #1）。

调度器的作业集必须在SIGKILL写入过程中存活：一个在崩溃时丢失或截断
作业存储的持久化交易运行器会静默停止监控授权令的节奏。本存储保证：

* **原子保存** — 在*同一*目录写入临时文件，``fsync`` 它，
  ``os.replace`` 覆盖目标（在POSIX/NTFS上原子），然后 ``fsync``
  父目录使重命名本身持久化。任何时刻的崩溃都只留下旧的完整存储
  或新的完整存储，永远不会是截断的。
* **损坏隔离** — JSON不再可解析的存储被重命名为
  ``<name>.corrupt-<ts>``，且加载**拒绝空启动**：它抛出
  :class:`CorruptJobStoreError` 而非静默以零作业启动
  （这在交易运行器上看起来像"授权令无工作"并停止所有活动）。
  真正缺失的存储（首次启动）加载为空——那是唯一的空白启动路径。

状态位于 ``live_root()/runtime/`` 下（参见 :mod:`src.live.paths`）。
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from src.live.paths import live_root
from src.live.runtime.scheduler import Job

logger = logging.getLogger(__name__)

_STORE_FILENAME = "jobs.json"
_RUNTIME_SUBDIR = "runtime"
#: 持久化存储信封的schema版本。在破坏性变更时递增，
#: 以便未来加载器可以分支而非错误解析旧布局。
_SCHEMA_VERSION = 1


class CorruptJobStoreError(RuntimeError):
    """当磁盘上的存储存在但无法解析时抛出。

    携带损坏文件被隔离到的路径，以便运维人员检查。
    运行器必须呈现此错误而非以无作业启动。
    """

    def __init__(self, original: Path, quarantined: Path, cause: str) -> None:
        """初始化错误。

        Args:
            original: 解析失败的存储路径。
            quarantined: 损坏文件被重命名为的路径。
            cause: 解析失败原因的简短描述。
        """
        super().__init__(
            f"job store {original} is corrupt ({cause}); "
            f"quarantined to {quarantined} — refusing empty start"
        )
        self.original = original
        self.quarantined = quarantined
        self.cause = cause


def runtime_dir() -> Path:
    """返回运行时状态目录（``live_root()/runtime``）。

    Returns:
        目录路径。此处不创建；:meth:`JobStore.save` 在首次写入前
        以 ``0700`` 权限创建它。
    """
    return live_root() / _RUNTIME_SUBDIR


class JobStore:
    """调度器作业集的崩溃安全、磁盘持久化。

    存储是 :class:`Job` 列表的薄持久化信封。它仅拥有序列化+原子IO；
    调度决策位于 :class:`src.live.runtime.scheduler.Scheduler`。

    Attributes:
        path: JSON存储文件的绝对路径。
    """

    def __init__(self, path: Path | None = None) -> None:
        """初始化存储。

        Args:
            path: 显式存储路径。当 ``None``（默认）时，解析为
                ``runtime_dir()/jobs.json``。在此惰性但一次性解析，
                以便在构造前monkeypatch ``get_runtime_root`` 的测试
                获得隔离路径。
        """
        self.path = path if path is not None else runtime_dir() / _STORE_FILENAME

    def load(self) -> list[Job]:
        """加载持久化的作业。

        缺失的存储（从未写入）是*唯一*的干净空结果。存在但解析失败的
        存储被隔离且加载抛出异常，因此运行器永远不会静默以无工作启动。

        Returns:
            持久化的作业，或存储从未写入时的空列表。

        Raises:
            CorruptJobStoreError: 如果存储存在但其JSON/schema
                无法解析。损坏文件先被重命名。
        """
        if not self.path.exists():
            return []
        try:
            raw = self.path.read_text(encoding="utf-8")
            envelope = json.loads(raw)
            jobs_raw = self._extract_jobs(envelope)
            return [self._job_from_dict(item) for item in jobs_raw]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            quarantined = self._quarantine(str(exc))
            raise CorruptJobStoreError(self.path, quarantined, str(exc)) from exc

    def save(self, jobs: list[Job]) -> None:
        """原子地持久化作业集。

        写入序列（即使在SIGKILL下也持久）：同目录临时文件 →
        ``os.fsync`` 临时fd → ``os.replace`` 到目标 →
        ``fsync`` 父目录fd使重命名本身持久化。

        Args:
            jobs: 要持久化的完整作业集（存储持有完整集合，而非增量）。

        Raises:
            OSError: 如果目录无法创建或写入失败。
        """
        target = self.path
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        payload = json.dumps(self._envelope(jobs), ensure_ascii=False, indent=2)

        tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, payload.encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)

        os.replace(tmp, target)
        self._fsync_dir(target.parent)

    def _quarantine(self, cause: str) -> Path:
        """将损坏的存储重命名为 ``<name>.corrupt-<ts>``。

        Args:
            cause: 原因字符串（仅记录日志）。

        Returns:
            损坏存储被移动到的路径。如果重命名本身失败，
            返回原始路径（尽力隔离）。
        """
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        quarantined = self.path.with_name(f"{self.path.name}.corrupt-{ts}")
        try:
            os.replace(self.path, quarantined)
            logger.error(
                "job store %s corrupt (%s) — quarantined to %s",
                self.path,
                cause,
                quarantined,
            )
            return quarantined
        except OSError:
            logger.error(
                "job store %s corrupt (%s) — quarantine rename failed",
                self.path,
                cause,
                exc_info=True,
            )
            return self.path

    @staticmethod
    def _fsync_dir(directory: Path) -> None:
        """Fsync目录fd使包含的 ``os.replace`` 持久化。

        在不支持打开目录进行fsync的平台上（某些Windows构建），
        这是尽力而为的空操作：``os.replace`` 在那里已是原子的，
        只是重命名的持久化窗口不同。

        Args:
            directory: 刚刚被重命名的条目所在的目录。
        """
        try:
            dir_fd = os.open(directory, os.O_RDONLY)
        except OSError:
            return
        try:
            os.fsync(dir_fd)
        except OSError:
            logger.debug("parent-dir fsync unsupported on %s", directory, exc_info=True)
        finally:
            os.close(dir_fd)

    @staticmethod
    def _envelope(jobs: list[Job]) -> dict[str, object]:
        """将作业包装在版本化的磁盘信封中。

        Args:
            jobs: 要序列化的作业。

        Returns:
            携带schema版本+作业列表的JSON可序列化字典。
        """
        return {
            "schema_version": _SCHEMA_VERSION,
            "jobs": [JobStore._job_to_dict(job) for job in jobs],
        }

    @staticmethod
    def _extract_jobs(envelope: object) -> list[dict]:
        """验证信封形状并返回其原始作业字典。

        Args:
            envelope: 解析后的顶层JSON值。

        Returns:
            原始作业字典列表。

        Raises:
            ValueError: 如果信封形状无法识别。
        """
        if not isinstance(envelope, dict):
            raise ValueError("store root is not a JSON object")
        jobs = envelope.get("jobs")
        if not isinstance(jobs, list):
            raise ValueError("store 'jobs' is missing or not a list")
        if not all(isinstance(item, dict) for item in jobs):
            raise ValueError("store 'jobs' contains a non-object entry")
        return jobs

    @staticmethod
    def _job_to_dict(job: Job) -> dict[str, object]:
        """将 :class:`Job` 序列化为普通字典。

        Args:
            job: 要序列化的作业。

        Returns:
            JSON可序列化字典。
        """
        return {
            "id": job.id,
            "next_run_at": job.next_run_at,
            "schedule": job.schedule,
            "payload": job.payload,
        }

    @staticmethod
    def _job_from_dict(item: dict) -> Job:
        """从持久化字典重建 :class:`Job`。

        Args:
            item: 存储中的原始作业字典。

        Returns:
            重建的Job。

        Raises:
            KeyError: 如果缺少必需字段。
            TypeError: 如果字段类型错误。
        """
        job_id = item["id"]
        next_run_at = item["next_run_at"]
        schedule = item["schedule"]
        if not isinstance(job_id, str) or not isinstance(schedule, str):
            raise TypeError("job 'id' and 'schedule' must be strings")
        if not isinstance(next_run_at, int):
            raise TypeError("job 'next_run_at' must be an int (epoch ms)")
        payload = item.get("payload")
        if payload is not None and not isinstance(payload, dict):
            raise TypeError("job 'payload' must be an object or null")
        return Job(
            id=job_id,
            next_run_at=next_run_at,
            schedule=schedule,
            payload=payload,
        )
