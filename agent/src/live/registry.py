"""注册表的实盘券商工具包装（SPEC §7.2 + 集成接缝）。

``build_mcp_tool_wrappers`` 为每个发现的工具返回一个普通的
:class:`~src.tools.mcp.MCPRemoteTool`。对于实盘券商（例如 Robinhood），
这是不安全的：每个下单（WRITE 或 UNKNOWN）工具必须重新包装在
:class:`~src.live.order_guard.LiveOrderGuardTool` 中，以便授权令门控 +
紧急停止在任何券商调用之前运行，而 READ 工具保持在普通路径上，
但标记为只读供下游 UI/审计使用。分类使用 3 层阶梯（标注 → 策划映射 →
默认拒绝）；UNKNOWN 被视为 WRITE（故障闭合），因此未识别的券商工具
永远不会在无门控的情况下暴露。
"""

from __future__ import annotations

import logging

from src.config.schema import (
    LIVE_BROKER_SERVER_KEYS,
    is_live_broker_url,
    live_broker_key_for_url,
)
from src.live.classification import ToolClass, classify_tool
from src.live.halt import halt_flag_set
from src.live.order_guard import LiveOrderGuardTool
from src.tools.mcp import MCPRemoteTool
from src.trading.connectors.ibkr.classification import IBKR_TOOL_CLASS
from src.trading.connectors.robinhood.classification import ROBINHOOD_TOOL_CLASS

logger = logging.getLogger(__name__)

#: 每券商策划的分类映射（第 2 层）。按券商名称索引；别名服务器键
#: 通过 :func:`_broker_for` 解析为其券商。
_BROKER_CURATED_MAPS = {
    "robinhood": ROBINHOOD_TOOL_CLASS,
    "ibkr": IBKR_TOOL_CLASS,
}


def is_live_broker(server_name: str, url: str = "") -> bool:
    """返回 MCP 服务器是否表示实盘交易券商。

    通过配置键或 URL 主机检测，因此停放在任意键（例如 ``rh``）下的
    实盘券商 URL 仍然会被门控和通配符拒绝。名称键路径作为
    非 URL/有意命名的条目的回退。

    Args:
        server_name: 代理配置中的 MCP 服务器键。
        url: 服务器的 ``url``（stdio 为空）。当其主机匹配已知实盘券商
            主机时，无论 ``server_name`` 如何，该服务器都是实盘券商。

    Returns:
        当服务器是需要门控包装的实盘券商时返回 ``True``。
    """
    if server_name.strip().lower() in LIVE_BROKER_SERVER_KEYS:
        return True
    return is_live_broker_url(url)


def _broker_for(server_name: str, url: str = "") -> str:
    """解析实盘券商服务器的规范券商命名空间。

    以已知券商名称为键的服务器使用该键；仅通过 URL 主机检测的服务器
    映射到拥有该主机的券商。这确保策划映射、授权令存储和 HALT 哨兵
    都以真实券商为键，即使配置键是别名。

    Args:
        server_name: 代理配置中的 MCP 服务器键。
        url: 服务器的 ``url``。

    Returns:
        规范券商标识（例如 ``"robinhood"``）。
    """
    key = server_name.strip().lower()
    if key in LIVE_BROKER_SERVER_KEYS:
        return key

    return live_broker_key_for_url(url) or key


#: FastMCP 的 OAuth 令牌缓存集合名称（``TokenStorageAdapter``）。
_OAUTH_TOKEN_COLLECTION = "mcp-oauth-token"


def has_cached_oauth_token(url: str, cache_dir: str) -> bool:
    """返回实盘通道是否已存在缓存的 OAuth 令牌。

    FastMCP 的 OAuth 提供者通过相同的
    :func:`~src.tools.mcp._build_token_store`（``FileTreeStore``）后端
    持久化令牌，在 ``mcp-oauth-token`` 集合下。``FileTreeStore`` 将集合
    布局为 ``<cache_dir>/mcp-oauth-token/``，包含每个缓存令牌一个条目文件。
    我们通过该集合目录中任何令牌条目文件的存在来检测授权，而不是通过
    重建 FastMCP 精确的（从服务器 URL 派生的）缓存键——键方案是内部细节，
    不稳定以重建，因此目录级别的存在检查是稳健的信号。令牌的值永远不会
    被读取、返回或记录——仅检查存在性。

    Args:
        url: 实盘通道的 MCP 服务器 URL（未用于存在性扫描，
            保留用于签名对称性和未来的每 URL 作用域）。
        cache_dir: 配置的令牌缓存目录。

    Returns:
        当至少存在一个令牌条目文件时返回 ``True``；当缓存不存在/为空
        或任何读取错误时返回 ``False``（故障闭合：不可读 = 未授权，
        因此非交互式运行跳过而不是阻塞）。
    """
    from pathlib import Path

    try:
        collection = Path(cache_dir).expanduser() / _OAUTH_TOKEN_COLLECTION
        if not collection.is_dir():
            return False
        # 任何持久化的令牌条目（FileTreeStore 每个键写入一个文件，加上
        # 缓存根目录的辅助 ``*-info.json``——不在目录内）。
        return any(p.is_file() for p in collection.iterdir())
    except OSError as exc:
        logger.debug("OAuth token presence check failed for %s: %s", url, exc)
        return False


def should_register_live_channel(
    *, interactive: bool, url: str, cache_dir: str | None
) -> bool:
    """根据会话交互性决定是否注册实盘通道。

    SPEC 传输 §4（无头/尚无令牌）：没有缓存 OAuth 令牌的非交互式
    ``serve``/swarm 运行不得注册通道，因为第一次授权调用会在
    ``webbrowser.open`` 上阻塞，而浏览器无法打开。交互式 TTY 会话
    始终注册，以便首次运行浏览器授权可以工作。当缓存令牌已存在时，
    通道在任何上下文中都注册（不需要浏览器）。

    Args:
        interactive: 会话是否为交互式 TTY。
        url: 实盘通道的 MCP 服务器 URL。
        cache_dir: 配置的 OAuth 令牌缓存目录（当通道没有 OAuth 配置时
            为 ``None``——此时没有需要等待的令牌，注册继续）。

    Returns:
        当通道应该注册时返回 ``True``。
    """
    if interactive:
        return True
    if cache_dir is None:
        return True
    return has_cached_oauth_token(url, cache_dir)


def wrap_live_broker_tools(
    server_name: str,
    wrappers: list[MCPRemoteTool],
    *,
    url: str = "",
) -> list[MCPRemoteTool]:
    """按读/写分类重新包装实盘券商的已发现工具。

    READ 工具原样返回，``is_readonly = True``；WRITE 和 UNKNOWN 工具
    被替换为基于相同适配器和规格的 :class:`LiveOrderGuardTool`，
    因此下单通过授权令门控 + 紧急停止。

    注册时的停止（SPEC §授权 4，纵深防御）：当该券商的紧急停止已触发时，
    WRITE/UNKNOWN（订单）工具完全从组装列表中省略——已停止会话的工具列表
    甚至不包含它们。READ 工具保留。调用时门控
    （:class:`LiveOrderGuardTool`）是不可绕过的检查，也覆盖了标志
    在回合中途列表构建后设置的竞态条件；这是双保险注册时的一半。

    Args:
        server_name: 实盘券商 MCP 服务器键（例如 ``"robinhood"`` 或
            别名如 ``"rh"``）。
        wrappers: 来自 :func:`~src.tools.mcp.build_mcp_tool_wrappers` 的
            普通 ``MCPRemoteTool`` 包装器。
        url: 服务器的 ``url``，用于在配置键为别名时解析规范券商
            （以便策划映射/授权令/停止都以真实券商为键）。

    Returns:
        订单工具已门控的包装器，以及（当已停止时）订单工具已省略的包装器。
        顺序保持不变。
    """
    broker = _broker_for(server_name, url)
    curated = _BROKER_CURATED_MAPS.get(broker)
    halted = halt_flag_set(broker)
    result: list[MCPRemoteTool] = []
    for tool in wrappers:
        spec = tool._spec  # 内部接缝：门控从相同的规格/适配器构造
        tool_class = classify_tool(spec.remote_name, spec.annotations, curated)
        if tool_class is ToolClass.READ:
            tool.is_readonly = True
            result.append(tool)
        elif halted:
            # WRITE/UNKNOWN + 停止已触发 -> 甚至不交给模型。
            logger.warning(
                "live kill switch tripped for broker '%s' — omitting order tool "
                "'%s' from the registry",
                broker,
                spec.remote_name,
            )
        else:
            # WRITE 或 UNKNOWN -> 授权令门控（UNKNOWN 故障闭合）。
            result.append(LiveOrderGuardTool(tool._adapter, spec, broker=broker))
    return result
