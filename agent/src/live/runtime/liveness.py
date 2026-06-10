"""实盘运行时的运行器存活检测（SPEC.md §7.5 #3）。

持久化交易运行器必须是*可检测*存活的。每个运行器在每个tick下
在 ``live_root()/runtime/`` 下写入一个心跳文件（其最后tick的
epoch毫秒时间戳）；过期的心跳意味着进程在无清理的情况下死亡
（僵尸/SIGKILL/主机崩溃）。收割器借用 :mod:`src.swarm.runtime`
的形状：只读过期检查（``last_tick`` 早于阈值）驱动独立的清除，
因此同一谓词同时服务于"此运行器存活吗？"读取和破坏性收割。

看起来已死的实盘运行器绝不能盲目重新启动——对账（SPEC #5）先运行——
因此本模块仅*报告*和*清除哨兵*；它从不启动或杀死进程。

心跳写入是原子的（同目录临时文件 + ``os.replace``），因此并发的
:func:`last_tick` 读取永远不会看到撕裂的时间戳。
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from src.live.runtime.jobstore import runtime_dir

logger = logging.getLogger(__name__)

_HEARTBEAT_SUFFIX = ".heartbeat"
_HEARTBEAT_DIR = "heartbeats"

#: 运行器在其最后tick早于此值时被视为已死。相对于tick来说很宽裕
#: （运行器每次调度唤醒时心跳一次，远在一分钟内），因此暂时缓慢的
#: tick永远不会被误收割。
DEFAULT_STALENESS_MS = 90 * 1000


def _now_ms() -> int:
    """返回当前壁钟时间的epoch毫秒数。

    Returns:
        自Unix纪元以来的毫秒数。
    """
    return int(time.time() * 1000)


def heartbeats_dir() -> Path:
    """返回存放每个运行器心跳文件的目录。

    Returns:
        ``live_root()/runtime/heartbeats``。此处不创建；
        由 :func:`write_heartbeat` 惰性写入。
    """
    return runtime_dir() / _HEARTBEAT_DIR


def heartbeat_path(runner_id: str) -> Path:
    """返回运行器的心跳文件路径。

    Args:
        runner_id: 稳定的运行器标识符。

    Returns:
        ``live_root()/runtime/heartbeats/<runner_id>.heartbeat``。

    Raises:
        ValueError: 如果 ``runner_id`` 为空/空白或包含路径分隔符
            或 ``..`` 段（运行器id永远不是路径）。
    """
    key = runner_id.strip()
    if not key:
        raise ValueError("runner_id must not be empty")
    if "/" in key or "\\" in key or ".." in key:
        raise ValueError(f"invalid runner_id: {runner_id!r}")
    return heartbeats_dir() / f"{key}{_HEARTBEAT_SUFFIX}"


def write_heartbeat(runner_id: str, *, now_ms: int | None = None) -> int:
    """原子地记录运行器的最后tick时间戳。

    Args:
        runner_id: 写入心跳的运行器。
        now_ms: 要记录的时间戳（epoch毫秒）。默认为当前壁钟；
            可注入用于确定性测试。

    Returns:
        已写入的时间戳（epoch毫秒）。

    Raises:
        ValueError: 如果 ``runner_id`` 无效。
        OSError: 如果目录无法创建或写入失败。
    """
    tick = now_ms if now_ms is not None else _now_ms()
    path = heartbeat_path(runner_id)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(str(tick), encoding="utf-8")
    os.replace(tmp, path)
    return tick


def last_tick(runner_id: str) -> int | None:
    """返回运行器最后记录的心跳时间戳。

    Args:
        runner_id: 要读取的运行器。

    Returns:
        最后tick时间戳（epoch毫秒），或无心跳存在或文件不可读/
        格式错误时为 ``None``（视为"无信号"，
        :func:`is_runner_alive` 将其读取为不存活——故障闭合）。
    """
    try:
        path = heartbeat_path(runner_id)
    except ValueError:
        return None
    if not path.exists():
        return None
    try:
        raw = path.read_text(encoding="utf-8").strip()
        return int(raw)
    except (OSError, ValueError):
        return None


def is_runner_alive(
    runner_id: str,
    *,
    now_ms: int | None = None,
    staleness_ms: int = DEFAULT_STALENESS_MS,
) -> bool:
    """报告运行器的心跳是否足够新鲜以称为存活。

    Args:
        runner_id: 要检查的运行器。
        now_ms: 参考时间（epoch毫秒）。默认为当前壁钟。
        staleness_ms: 最后tick的最大年龄，超过则视为已死。

    Returns:
        如果心跳存在且其最后tick在 ``now_ms`` 的
        ``staleness_ms`` 范围内则为 ``True``；否则为 ``False``
        （缺失、过期或不可读的心跳）。
    """
    tick = last_tick(runner_id)
    if tick is None:
        return False
    now = now_ms if now_ms is not None else _now_ms()
    return (now - tick) <= staleness_ms


def reap_stale(
    *,
    now_ms: int | None = None,
    staleness_ms: int = DEFAULT_STALENESS_MS,
) -> list[str]:
    """清除已过期的运行器心跳哨兵。

    镜像swarm收割器形状：扫描每个心跳，保留存活的，
    删除过期的，并返回被收割的id，以便调用方可以记录日志/
    触发对账。收割仅移除*哨兵*——它从不触碰进程或任何交易状态。

    Args:
        now_ms: 参考时间（epoch毫秒）。默认为当前壁钟。
        staleness_ms: 年龄阈值；心跳早于此值则被收割。

    Returns:
        被移除过期心跳的运行器id列表（无过期或心跳目录不存在时
        为空列表）。
    """
    directory = heartbeats_dir()
    if not directory.is_dir():
        return []
    now = now_ms if now_ms is not None else _now_ms()
    reaped: list[str] = []
    for entry in directory.glob(f"*{_HEARTBEAT_SUFFIX}"):
        runner_id = entry.name[: -len(_HEARTBEAT_SUFFIX)]
        if is_runner_alive(runner_id, now_ms=now, staleness_ms=staleness_ms):
            continue
        try:
            entry.unlink()
            reaped.append(runner_id)
            logger.warning("reaped stale live runner heartbeat: %s", runner_id)
        except FileNotFoundError:
            continue
        except OSError:
            logger.warning("failed to reap stale heartbeat %s", entry, exc_info=True)
    return reaped
