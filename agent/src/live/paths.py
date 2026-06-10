"""实盘交易通道的文件系统布局。

所有实盘通道状态以 ``<runtime_root>/live`` 为根目录（其中
``runtime_root`` 默认为 ``~/.vibe-trading``，与 swarm 配置和持久化内存
解析的根目录相同，通过 :func:`src.config.paths.get_runtime_root`）。

布局（参见 ``docs/live-trading/SPEC.md`` §2）::

    <runtime_root>/live/robinhood/oauth/        # OAuth 令牌缓存 (0700/0600)
    <runtime_root>/live/robinhood/mandate.json  # 已提交的授权令 (0600)
    <runtime_root>/live/robinhood/trade_counter.json
    <runtime_root>/live/HALT                     # 紧急停止哨兵
    <runtime_root>/live/audit.jsonl              # 实盘操作账本（只追加）
"""

from __future__ import annotations

from pathlib import Path

from src.config.paths import get_runtime_root


def live_root() -> Path:
    """返回所有实盘通道状态的根目录。

    Returns:
        ``<runtime_root>/live``。目录不会在此创建；写入的调用者
        自行创建具有正确 ``0700`` 权限的子树。
    """
    return get_runtime_root() / "live"


def broker_dir(broker: str) -> Path:
    """返回实盘根目录下的每券商状态目录。

    Args:
        broker: 券商标识，例如 ``"robinhood"``。标准化为小写并去除空格，
            以便多余的 ``"Robinhood "`` 解析到相同的目录。

    Returns:
        ``<runtime_root>/live/<broker>``。不会在此创建。

    Raises:
        ValueError: 如果 ``broker`` 为空/空白或包含路径分隔符或 ``..`` 段
            （券商标识永远不是路径）。
    """
    key = broker.strip().lower()
    if not key:
        raise ValueError("broker key must not be empty")
    if "/" in key or "\\" in key or ".." in key:
        raise ValueError(f"invalid broker key: {broker!r}")
    return live_root() / key
