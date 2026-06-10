"""路径安全辅助函数，供文件访问工具使用。

三个辅助函数，三种威胁模型：

* `safe_path(p, workdir)` — 工具控制的沙箱。在 `workdir` 下解析 `p`
  并拒绝任何逃逸。用于 `read_file` / `write_file` / `edit_file`，
  其中 LLM 必须留在当前运行目录内。

* `safe_user_path(p)` — 用户提供的券商文件。仅接受显式导入根目录下的
  文件，而非整个主目录或项目树。

* `safe_document_path(p)` — 文档阅读器输入。使用与 `safe_user_path()`
  相同的导入根边界。

所有辅助函数在拒绝时抛出 ``ValueError`` — 调用方已预期此异常。
"""

from __future__ import annotations

import os
from pathlib import Path

_ALLOWED_FILE_ROOTS_ENV = "VIBE_TRADING_ALLOWED_FILE_ROOTS"
_ALLOWED_RUN_ROOTS_ENV = "VIBE_TRADING_ALLOWED_RUN_ROOTS"


def _rejects_unc(p: str) -> None:
    """如果 `p` 以 UNC 共享前缀开头则抛出 ValueError。"""
    if p.startswith("\\\\") or p.startswith("//"):
        raise ValueError(f"UNC paths are not allowed: {p!r}")


def safe_path(p: str, workdir: Path) -> Path:
    """在 `workdir` 下解析 `p` 并确保它留在内部。

    Args:
        p: 用户提供的路径（相对或绝对）。
        workdir: 工作区根目录。`p` 必须解析到内部位置。

    Returns:
        `workdir` 内的绝对解析路径。

    Raises:
        ValueError: 如果 `p` 使用 UNC 共享，或其解析形式逃逸了
            `workdir`。调用方将此作为工具错误返回给 LLM。
    """
    _rejects_unc(p)
    base = Path(workdir).resolve()
    resolved = (base / p).resolve()
    try:
        resolved.relative_to(base)
    except ValueError as exc:
        raise ValueError(f"Path {p!r} escapes the workspace root") from exc
    return resolved


def _agent_root() -> Path:
    """返回 agent 包根目录。"""
    return Path(__file__).resolve().parents[2]


def _configured_file_roots() -> list[Path]:
    """返回通过环境变量配置的文件根目录。"""
    raw = os.getenv(_ALLOWED_FILE_ROOTS_ENV, "")
    roots: list[Path] = []
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        _rejects_unc(item)
        roots.append(Path(item).expanduser().resolve())
    return roots


def _default_file_roots() -> list[Path]:
    """返回上传/导入用户文件的默认根目录。"""
    cwd = Path.cwd().resolve()
    home = Path.home().resolve()
    agent_root = _agent_root()
    return [
        agent_root / "uploads",
        agent_root / "runs",
        cwd / "uploads",
        cwd / "data",
        home / ".vibe-trading" / "uploads",
        home / ".vibe-trading" / "imports",
    ]


def _default_run_roots() -> list[Path]:
    """返回生成的回测/工具运行目录的默认根目录。"""
    from src.swarm.store import swarm_runs_root

    cwd = Path.cwd().resolve()
    home = Path.home().resolve()
    agent_root = _agent_root()
    return [
        agent_root / "runs",
        swarm_runs_root(),
        cwd / "runs",
        home / ".vibe-trading" / "shadow_runs",
    ]


def _allowed_file_roots() -> list[Path]:
    """返回文档和券商文件读取允许的所有根目录。"""
    roots: list[Path] = []
    for root in [*_default_file_roots(), *_configured_file_roots()]:
        resolved = root.resolve()
        if resolved not in roots:
            roots.append(resolved)
    return roots


def _allowed_run_roots() -> list[Path]:
    """返回 run_dir 工具允许的所有根目录。"""
    raw = os.getenv(_ALLOWED_RUN_ROOTS_ENV, "")
    configured: list[Path] = []
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        _rejects_unc(item)
        configured.append(Path(item).expanduser().resolve())

    roots: list[Path] = []
    for root in [*_default_run_roots(), *configured]:
        resolved = root.resolve()
        if resolved not in roots:
            roots.append(resolved)
    return roots


def _import_candidate(p: str) -> Path:
    """返回导入路径的文件系统候选路径。

    浏览器上传以 ``uploads/<name>`` 形式暴露，因此 UI 永远不需要
    本地绝对路径。在执行白名单之前将该句柄解析回 agent 上传根目录。
    """
    candidate = Path(p).expanduser()
    if candidate.is_absolute():
        return candidate.resolve()

    parts = candidate.parts
    if parts and parts[0] == "uploads":
        return (_agent_root() / candidate).resolve()
    if len(parts) >= 2 and parts[0] == "agent" and parts[1] == "uploads":
        return (_agent_root() / Path(*parts[1:])).resolve()
    return (Path.cwd() / candidate).resolve()


def _safe_import_path(p: str, *, purpose: str) -> Path:
    """根据显式导入根目录验证用户提供的路径。

    Args:
        p: 用户提供的路径。支持 ``~`` 展开。
        purpose: 用于错误消息的可读用途描述。

    Returns:
        允许的导入根目录内的绝对解析路径。

    Raises:
        ValueError: 如果 `p` 是 UNC 共享或解析到所有允许的导入根目录之外。
    """
    _rejects_unc(p)
    resolved = _import_candidate(p)

    for root in _allowed_file_roots():
        if resolved.is_relative_to(root):
            return resolved

    raise ValueError(
        f"Path {p!r} is outside allowed {purpose} roots. "
        f"Set {_ALLOWED_FILE_ROOTS_ENV} to add an import directory."
    )


def safe_user_path(p: str) -> Path:
    """验证用户提供的券商/导出文件路径。

    Args:
        p: 用户提供的路径。支持 ``~`` 展开。

    Returns:
        允许的导入根目录内的绝对解析路径。

    Raises:
        ValueError: 如果 `p` 是 UNC 共享或解析到所有允许的导入根目录之外。
    """
    return _safe_import_path(p, purpose="user-file")


def safe_document_path(p: str) -> Path:
    """验证文档阅读器文件路径。

    Args:
        p: 用户提供的文档路径。支持 ``~`` 展开。

    Returns:
        允许的导入根目录内的绝对解析路径。

    Raises:
        ValueError: 如果 `p` 是 UNC 共享或解析到所有允许的导入根目录之外。
    """
    return _safe_import_path(p, purpose="document")


def safe_run_dir(p: str) -> Path:
    """验证生成代码工具使用的运行目录。

    Args:
        p: 用户/LLM 提供的运行目录。支持 ``~`` 展开。

    Returns:
        允许的运行根目录内的绝对解析路径。

    Raises:
        ValueError: 如果 `p` 是 UNC 共享或解析到所有允许的运行根目录之外。
    """
    _rejects_unc(p)
    resolved = Path(p).expanduser().resolve()

    for root in _allowed_run_roots():
        if resolved.is_relative_to(root):
            return resolved

    raise ValueError(
        f"run_dir {p!r} is outside allowed run roots. "
        f"Set {_ALLOWED_RUN_ROOTS_ENV} to add a run directory."
    )


def safe_run_id(run_id: str) -> Path:
    """将裸运行 id 解析为已存在的允许运行目录。

    Args:
        run_id: 裸运行目录名，非路径。

    Returns:
        允许的运行根目录下已存在的运行目录。

    Raises:
        ValueError: 如果运行 id 为空、是路径形式或未找到。
    """
    _rejects_unc(run_id)
    candidate = Path(run_id)
    if (
        not run_id.strip()
        or candidate.is_absolute()
        or len(candidate.parts) != 1
        or any(part in {"", ".", ".."} for part in candidate.parts)
    ):
        raise ValueError(f"run_id {run_id!r} must be a bare run directory name")

    for root in _allowed_run_roots():
        resolved = (root / candidate.name).resolve()
        if resolved.is_relative_to(root) and resolved.is_dir():
            return resolved

    raise ValueError(f"run_id {run_id!r} was not found under allowed run roots")
