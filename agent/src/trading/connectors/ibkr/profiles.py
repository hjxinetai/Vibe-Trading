"""内置的盈透证券连接器配置文件。"""

from __future__ import annotations

from src.trading.types import READ_CAPABILITIES, TradingProfile

IBKR_PROFILES: tuple[TradingProfile, ...] = (
    TradingProfile(
        id="ibkr-paper-local",
        connector="ibkr",
        label="IBKR Paper · TWS / Gateway",
        environment="paper",
        transport="local_tws",
        capabilities=READ_CAPABILITIES,
        readonly=True,
        config={"profile": "paper", "host": "127.0.0.1", "port": 7497, "client_id": 77},
        notes="使用用户本地的TWS模拟会话。IBKR凭据不会进入Vibe-Trading。",
    ),
    TradingProfile(
        id="ibkr-live-local-readonly",
        connector="ibkr",
        label="IBKR Live · TWS / Gateway Read-Only",
        environment="live",
        transport="local_tws",
        capabilities=READ_CAPABILITIES,
        readonly=True,
        config={"profile": "live-readonly", "host": "127.0.0.1", "port": 7496, "client_id": 77},
        notes="仅读取本地实盘TWS/Gateway会话。不暴露下单功能。",
    ),
    TradingProfile(
        id="ibkr-live-official-mcp-readonly",
        connector="ibkr",
        label="IBKR Live · Official MCP Read-Only",
        environment="live",
        transport="remote_mcp",
        capabilities=("mcp.read.discovery",),
        readonly=True,
        config={"server": "ibkr"},
        notes=(
            "需要IBKR官方MCP OAuth审批。通用账户/持仓工具"
            "在IBKR发布稳定的读取工具名称之前保持禁用。"
        ),
    ),
)
