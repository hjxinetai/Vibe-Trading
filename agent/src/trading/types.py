"""共享的交易连接器数据类型。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

Environment = Literal["paper", "live"]
Transport = Literal["local_tws", "remote_mcp"]

READ_CAPABILITIES = (
    "account.read",
    "positions.read",
    "orders.read",
    "quotes.read",
    "history.read",
)


@dataclass(frozen=True)
class TradingProfile:
    """用户可选择的交易连接器配置文件。

    参数:
        id: CLI/工具使用的稳定配置文件ID。
        connector: 券商/连接器键，例如 ``ibkr`` 或 ``robinhood``。
        label: 人类可读的显示标签。
        environment: 模拟或实盘账户环境。
        transport: Vibe-Trading 连接连接器的方式。
        capabilities: 此配置文件暴露的功能字符串。
        readonly: 此配置文件中的所有操作是否为只读。
        config: 连接器特定的默认配置。
        notes: 面向用户的注意事项。
    """

    id: str
    connector: str
    label: str
    environment: Environment
    transport: Transport
    capabilities: tuple[str, ...]
    readonly: bool
    config: dict[str, Any] = field(default_factory=dict)
    notes: str = ""

    def to_dict(self, *, selected: bool = False) -> dict[str, Any]:
        """返回可JSON序列化的配置文件快照。"""
        payload = asdict(self)
        payload["capabilities"] = list(self.capabilities)
        payload["selected"] = selected
        return payload
