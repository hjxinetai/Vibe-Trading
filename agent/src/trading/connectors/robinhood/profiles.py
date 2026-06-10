"""内置的Robinhood连接器配置文件。"""

from __future__ import annotations

from src.trading.types import TradingProfile

ROBINHOOD_PROFILES: tuple[TradingProfile, ...] = (
    TradingProfile(
        id="robinhood-live-mcp",
        connector="robinhood",
        label="Robinhood Live · Agentic MCP",
        environment="live",
        transport="remote_mcp",
        capabilities=(
            "account.read",
            "positions.read",
            "orders.read",
            "quotes.read",
            "orders.place.requires_mandate",
            "runner.manage.requires_mandate",
        ),
        readonly=False,
        config={"server": "robinhood"},
        notes="通过Robinhood MCP读取；执行操作受OAuth、授权委托、风控、审计和熔断保护。",
    ),
)
