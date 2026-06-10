"""CLI 版本字符串的单一事实来源。

读取 ``vibe-trading-ai`` 已安装的包元数据（``pip install -e .`` 即可）。
对于未安装的检出（例如直接从克隆目录通过 ``PYTHONPATH=agent`` 运行），
它会回退到直接从 ``pyproject.toml`` 读取版本——因此 ``pyproject.toml``
是唯一写入版本的地方。故意不使用硬编码的版本常量，以避免发布时版本
漂移不同步（问题 #156）。
"""

from __future__ import annotations

from typing import Final


def _version_from_pyproject() -> str:
    """从仓库的 ``pyproject.toml`` 读取 ``[project] version``。

    Returns:
        声明的版本，如果文件无法定位或解析则返回 ``"unknown"``
        （仅在未安装的检出被移离其 ``pyproject.toml`` 时可达）。
    """
    import tomllib
    from pathlib import Path

    # agent/cli/_version.py -> parents[2] 是包含 pyproject.toml 的仓库根目录。
    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    try:
        return tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"]
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return "unknown"


try:
    from importlib.metadata import PackageNotFoundError, version as _pkg_version

    try:
        __version__: Final[str] = _pkg_version("vibe-trading-ai")
    except PackageNotFoundError:
        __version__ = _version_from_pyproject()
except ImportError:  # pragma: no cover — importlib.metadata 在 3.8+ 是标准库
    __version__ = _version_from_pyproject()


__all__ = ["__version__"]
