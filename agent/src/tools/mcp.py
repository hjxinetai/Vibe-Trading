"""MCP 客户端适配器和远程工具包装器。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import threading
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Coroutine, Iterable, Protocol, TypeVar

from fastmcp.client import Client
from fastmcp.client.auth import OAuth
from fastmcp.client.client import CallToolResult
from fastmcp.client.transports.http import StreamableHttpTransport
from fastmcp.client.transports.sse import SSETransport
from fastmcp.client.transports.stdio import StdioTransport
from fastmcp.exceptions import McpError, ToolError
from key_value.aio.stores.filetree import FileTreeStore
from mcp import types as mcp_types

from src.agent.tools import BaseTool
from src.config.schema import MCPServerConfig

logger = logging.getLogger(__name__)

_NAME_SEGMENT_RE = re.compile(r"[^a-z0-9]+")
_SCHEMA_COMPOSITION_KEYS = ("anyOf", "oneOf", "allOf")
_LOCAL_ONLY_ARGUMENTS = {"run_dir"}
_TRANSIENT_ERROR_TOKENS = (
    "broken pipe",
    "connection closed",
    "connection reset",
    "eof",
    "temporar",
    "timed out",
    "timeout",
    "try again",
    "unavailable",
)

ResultT = TypeVar("ResultT")


class AsyncMCPClient(Protocol):
    """适配器使用的异步 MCP 客户端协议。"""

    async def __aenter__(self) -> "AsyncMCPClient":
        """进入异步客户端上下文。"""
        ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: Any,
        /,
    ) -> None:
        """退出异步客户端上下文。"""
        ...

    async def list_tools(self) -> list[mcp_types.Tool]:
        """列出远程 MCP 服务器暴露的工具。"""
        ...

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        *,
        timeout: float | int | None = None,
        raise_on_error: bool = False,
    ) -> CallToolResult:
        """调用远程 MCP 工具。"""
        ...


ClientFactory = Callable[[], AsyncMCPClient]


@dataclass(frozen=True)
class MCPRemoteToolSpec:
    """一个远程 MCP 工具的已解析元数据。

    Attributes:
        annotations: 服务器声明的 MCP 工具注解（``readOnlyHint`` /
            ``destructiveHint`` 等），或服务器省略时的 ``None``。
            这些是来自可能不受信任服务器的建议性提示，
            绝不能作为放宽安全性的唯一依据 — 实时分类层 (P1)
            将其视为比精选映射低一级的依据。
    """

    server_name: str
    remote_name: str
    local_name: str
    description: str
    parameters: dict[str, Any]
    annotations: mcp_types.ToolAnnotations | None = None


def build_mcp_tool_wrappers(
    server_name: str,
    server_config: MCPServerConfig,
    *,
    local_server_name: str | None = None,
    client_factory: ClientFactory | None = None,
) -> list["MCPRemoteTool"]:
    """为已配置的 MCP 服务器构建本地工具包装器。

    Args:
        server_name: 配置中的逻辑服务器名。
        server_config: 已验证的 stdio MCP 服务器配置。
        local_server_name: 可选的本地命名覆盖，用于生成工具名称的
            服务器部分。使注册表组装在多个原始服务器名标准化为
            相同本地前缀时保持工具名称稳定。
        client_factory: 可选的异步客户端工厂，用于测试。

    Returns:
        所有已启用远程工具的本地 BaseTool 包装器。

    Raises:
        Exception: 传播发现失败，以便调用方决定是警告、跳过还是中止。
    """
    adapter = MCPServerAdapter(
        server_name,
        server_config,
        local_server_name=local_server_name,
        client_factory=client_factory,
    )
    return [MCPRemoteTool(adapter=adapter, spec=spec) for spec in adapter.discover_tools()]


def make_mcp_tool_name(server_name: str, tool_name: str) -> str:
    """为远程 MCP 工具创建稳定的本地工具名称。

    Args:
        server_name: 逻辑 MCP 服务器名。
        tool_name: MCP 服务器报告的远程工具名。

    Returns:
        ``mcp_<server>_<tool>`` 格式的稳定本地工具名称。
    """
    return f"mcp_{_sanitize_name_segment(server_name)}_{_sanitize_name_segment(tool_name)}"


def format_mcp_server_name_collision_warning(server_name: str, local_server_name: str) -> str:
    """构建标准化后服务器名冲突的操作员面向警告文本。

    Args:
        server_name: 配置中的原始 MCP 服务器名。
        local_server_name: 冲突消歧后分配的唯一本地服务器名段。

    Returns:
        适用于 CLI、SessionService 和日志的警告文本。
    """
    return (
        f"Configured MCP server '{server_name}' collides with another server after local name normalization. "
        f"Using local tool prefix 'mcp_{local_server_name}_<tool>' to keep generated tool names unique. "
        "Rename the server in agent config if you want a different prefix."
    )


def resolve_mcp_server_tool_name_segments(
    server_names: Iterable[str],
    warn_callback: Callable[[str], None] | None = None,
) -> dict[str, str]:
    """为 MCP 工具名称解析唯一的本地服务器名段。

    首个版本通过标准化服务器名保持 MCP 工具名称为 ASCII 安全。
    因此不同的原始服务器名可能折叠为相同的本地段，
    例如 ``foo-bar`` 和 ``foo_bar`` 都变为 ``foo_bar``。
    当发生这种情况时，冲突组的所有成员在服务器段级别
    接收一个稳定的哈希后缀，使本地工具名称保持唯一，
    而不依赖配置顺序。

    Args:
        server_names: 配置中的有序原始 MCP 服务器名。
        warn_callback: 可选的可调用对象，在检测到服务器名冲突
            并消歧时以操作员面向的警告消息调用。接收与
            ``logger.warning`` 相同的文本，以便调用方（CLI、
            SessionService）可以向操作员展示。

    Returns:
        原始服务器名到唯一本地服务器名段的映射。
    """
    ordered_names = list(server_names)
    base_counts: dict[str, int] = {}
    for server_name in ordered_names:
        base_segment = _sanitize_name_segment(server_name)
        base_counts[base_segment] = base_counts.get(base_segment, 0) + 1

    resolved_segments: dict[str, str] = {}
    used_segments: set[str] = set()
    for server_name in ordered_names:
        base_segment = _sanitize_name_segment(server_name)
        if base_counts[base_segment] == 1 and base_segment not in used_segments:
            resolved_segments[server_name] = base_segment
            used_segments.add(base_segment)
            continue

        unique_segment = _dedupe_server_name_segment(base_segment, server_name, used_segments)
        warning_text = format_mcp_server_name_collision_warning(server_name, unique_segment)
        logger.warning(warning_text)
        if warn_callback is not None:
            warn_callback(warning_text)
        resolved_segments[server_name] = unique_segment
        used_segments.add(unique_segment)

    return resolved_segments


def normalize_mcp_tool_schema(schema: dict[str, Any] | None) -> dict[str, Any]:
    """将远程 MCP 输入 schema 标准化为 OpenAI 兼容的对象。

    Args:
        schema: 原始 MCP 输入 schema。

    Returns:
        具有顶层对象语义的 JSON Schema 对象，并在可能的情况下
        将可空形式简化为非空分支。
    """
    normalized = _normalize_schema_node(deepcopy(schema) if isinstance(schema, dict) else {})
    normalized = _collapse_nullable_union(normalized)

    if not isinstance(normalized, dict):
        return {"type": "object", "properties": {}, "required": []}

    if _schema_looks_object_like(normalized):
        normalized["type"] = "object"
    else:
        return {"type": "object", "properties": {}, "required": []}

    properties = normalized.get("properties")
    if properties is not None and not isinstance(properties, dict):
        normalized.pop("properties", None)
    elif not isinstance(properties, dict) and not _schema_uses_composed_top_level_rules(normalized):
        normalized["properties"] = {}

    required = normalized.get("required")
    if required is None and not _schema_uses_composed_top_level_rules(normalized):
        normalized["required"] = []
    elif isinstance(required, list):
        normalized["required"] = [item for item in required if isinstance(item, str)]
    elif required is not None:
        normalized.pop("required", None)

    return normalized


def _build_token_store(cache_dir: str) -> FileTreeStore:
    """构建以 ``cache_dir`` 为根的持久化 OAuth 令牌存储。

    目录会被创建（含父目录）并锁定为 ``0700`` 权限，使仅拥有者
    可以读取缓存的刷新令牌。``FileTreeStore`` 是纯标准库的
    ``AsyncKeyValue`` 后端（无 ``diskcache`` 依赖），使用原子同目录
    临时文件重命名保证写入安全。OAuth 提供商通过此存储持久化刷新令牌，
    实现跨 CLI 会话的静默刷新。

    Args:
        cache_dir: 令牌缓存目录。前导 ``~`` 会被展开。

    Returns:
        以解析后缓存目录为根的 ``FileTreeStore``。
    """
    from pathlib import Path

    path = Path(cache_dir).expanduser()
    path.mkdir(parents=True, exist_ok=True)
    # 0700：仅拥有者。令牌是机密；不允许组/其他访问。
    os.chmod(path, 0o700)
    return FileTreeStore(data_directory=path)


class MCPServerAdapter:
    """异步 FastMCP 客户端的同步包装器。"""

    def __init__(
        self,
        server_name: str,
        server_config: MCPServerConfig,
        *,
        local_server_name: str | None = None,
        client_factory: ClientFactory | None = None,
    ) -> None:
        """初始化 MCP 服务器适配器。

        Args:
            server_name: 配置中的逻辑服务器名。
            server_config: 已验证的 MCP 服务器配置。
            local_server_name: 可选的本地命名覆盖，仅用于生成工具名称的
                服务器部分。
            client_factory: 可选的异步客户端工厂，主要用于测试。
        """
        self.server_name = server_name
        self.local_server_name = local_server_name or server_name
        self.server_config = server_config
        self._client_factory = client_factory or self._build_client

    def discover_tools(self) -> list[MCPRemoteToolSpec]:
        """从远程 MCP 服务器发现已启用的工具。

        Returns:
            已启用远程工具的已解析规格。

        Raises:
            Exception: 重试耗尽后传播发现失败。
        """
        tools = _run_sync(self._list_tools)
        seen_names: dict[str, str] = {}
        specs: list[MCPRemoteToolSpec] = []

        for tool in tools:
            if not _tool_is_enabled(tool.name, self.server_config.enabled_tools):
                continue

            local_name = _dedupe_local_tool_name(
                make_mcp_tool_name(self.local_server_name, tool.name),
                tool.name,
                seen_names,
            )
            specs.append(
                MCPRemoteToolSpec(
                    server_name=self.server_name,
                    remote_name=tool.name,
                    local_name=local_name,
                    description=(tool.description or f"Remote MCP tool {tool.name} from {self.server_name}."),
                    parameters=normalize_mcp_tool_schema(getattr(tool, "inputSchema", None)),
                    annotations=getattr(tool, "annotations", None),
                )
            )

        if not specs:
            logger.warning(
                "Server '%s' produced 0 enabled tools — check the enabledTools allowlist in agent config.",
                self.server_name,
            )

        return specs

    def call_tool(
        self,
        remote_name: str,
        arguments: dict[str, Any],
        *,
        local_name: str | None = None,
    ) -> dict[str, Any]:
        """调用一个远程 MCP 工具并标准化其结果。

        Args:
            remote_name: 远程工具标识符。
            arguments: 要转发的工具参数。
            local_name: 可选的本地包装器名称，用于日志/载荷。

        Returns:
            准备好 JSON 序列化的标准化结果载荷。
        """
        try:
            result = _run_sync(lambda: self._call_tool(remote_name, arguments))
            payload = _normalize_call_tool_result(result)
            payload.update({
                "server": self.server_name,
                "remote_tool": remote_name,
                "tool": local_name or remote_name,
            })
            return payload
        except Exception as exc:
            return {
                "status": "error",
                "server": self.server_name,
                "remote_tool": remote_name,
                "tool": local_name or remote_name,
                "error": _format_exception_message(exc),
                "error_type": type(exc).__name__,
            }

    def _build_client(self) -> AsyncMCPClient:
        """从 MCP 传输配置创建默认 FastMCP 客户端。

        Returns:
            已配置的异步 FastMCP 客户端。
        """
        transport_type = self.server_config.resolved_transport()

        if transport_type == "stdio":
            env = os.environ.copy()
            env.update(self.server_config.env)
            transport = StdioTransport(
                command=self.server_config.command,
                args=list(self.server_config.args),
                env=env,
                keep_alive=False,
            )
        elif transport_type == "sse":
            transport = SSETransport(
                url=self.server_config.url,
                headers=dict(self.server_config.headers) or None,
            )
        else:
            auth = None
            if self.server_config.auth is not None:
                oauth_config = self.server_config.auth
                # `mcp_url` 刻意省略 — StreamableHttpTransport
                # 调用 `auth._bind(self.url)` 所以 URL 从传输中填入。
                # 令牌缓存是持久化的 (FileTreeStore)，因此通道在
                # CLI 调用间保持授权，刷新由 MCP 库的
                # OAuthClientProvider 内部处理。
                auth = OAuth(
                    scopes=list(oauth_config.scopes) or None,
                    client_name=oauth_config.client_name,
                    token_storage=_build_token_store(oauth_config.cache_dir),
                    callback_port=oauth_config.callback_port,
                    client_id=oauth_config.client_id,
                    client_secret=oauth_config.client_secret,
                    client_metadata_url=oauth_config.client_metadata_url,
                )
            transport = StreamableHttpTransport(
                url=self.server_config.url,
                headers=dict(self.server_config.headers) or None,
                auth=auth,
            )

        # init_timeout 最低使用 30 秒，以便冷启动服务器
        # (pip install、docker pull、慢速导入) 不会触发与
        # 每次调用 tool_timeout 相同的短超时。
        init_timeout = max(self.server_config.tool_timeout, 30.0)
        return Client(
            transport,
            name=self.server_name,
            timeout=self.server_config.tool_timeout,
            init_timeout=init_timeout,
        )

    async def _list_tools(self) -> list[mcp_types.Tool]:
        """列出远程工具，在瞬态失败时单次重试。

        Returns:
            远程 MCP 工具定义。

        Raises:
            Exception: 传播非瞬态或耗尽的失败。
        """
        return await self._run_with_retry("list_tools", self._list_tools_once)

    async def _list_tools_once(self) -> list[mcp_types.Tool]:
        """列出远程工具，不进行重试处理。

        Returns:
            远程 MCP 工具定义。
        """
        async with self._client_factory() as client:
            return await client.list_tools()

    async def _call_tool(self, remote_name: str, arguments: dict[str, Any]) -> CallToolResult:
        """调用远程工具，带超时且无自动重试。

        Args:
            remote_name: 远程工具名。
            arguments: 要转发的参数。

        Returns:
            解析后的 FastMCP 调用结果。

        Raises:
            Exception: 传播非瞬态或耗尽的失败。
        """
        async def _invoke() -> CallToolResult:
            async with self._client_factory() as client:
                return await client.call_tool(
                    remote_name,
                    arguments=arguments,
                    timeout=self.server_config.tool_timeout,
                    raise_on_error=False,
                )

        # 远程 MCP 工具是任意的，可能改变外部状态。如果在服务器
        # 已提交操作后发生超时/连接断开，在此处重试会重复副作用。
        return await _invoke()

    async def _run_with_retry(
        self,
        operation_name: str,
        operation: Callable[[], Awaitable[ResultT]],
    ) -> ResultT:
        """运行异步 MCP 操作，在瞬态失败时单次重试。

        Args:
            operation_name: 人类可读的操作标签。
            operation: 要执行的异步操作。

        Returns:
            操作结果。

        Raises:
            Exception: 当不允许重试或两次尝试都失败时重新抛出最后的失败。
        """
        attempts = 2
        for attempt in range(1, attempts + 1):
            try:
                return await operation()
            except Exception as exc:
                if attempt >= attempts or not _is_retryable_error(exc):
                    raise
                logger.warning(
                    "Retrying MCP operation %s for server %s after transient failure: %s",
                    operation_name,
                    self.server_name,
                    exc,
                )


class MCPRemoteTool(BaseTool):
    """已发现远程 MCP 工具的 BaseTool 包装器。"""

    name = ""
    description = ""
    parameters: dict[str, Any]
    repeatable = True
    is_readonly = False

    def __init__(self, adapter: MCPServerAdapter, spec: MCPRemoteToolSpec) -> None:
        """初始化远程 MCP 工具包装器。

        Args:
            adapter: 用于调用远程服务器的适配器。
            spec: 远程工具的已解析本地元数据。
        """
        self._adapter = adapter
        self._spec = spec
        self.name = spec.local_name
        self.description = spec.description
        self.parameters = spec.parameters

    def execute(self, **kwargs: Any) -> str:
        """执行远程 MCP 工具并返回标准化 JSON。

        Args:
            **kwargs: 来自 Agent 循环的工具参数。

        Returns:
            包含标准化成功或错误载荷的 JSON 字符串。
        """
        payload = self._adapter.call_tool(
            self._spec.remote_name,
            self._filter_arguments(kwargs),
            local_name=self.name,
        )
        return json.dumps(payload, ensure_ascii=False, default=_json_default)

    def _filter_arguments(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """在转发到远程工具之前丢弃仅限本地的参数。

        Args:
            arguments: 来自本地 Agent 循环的原始参数。

        Returns:
            与远程工具 schema 兼容的过滤后参数。
        """
        allowed_keys = _collect_top_level_property_names(self.parameters)
        allow_additional = _schema_allows_additional_top_level_keys(self.parameters)

        if allowed_keys:
            return {
                key: value
                for key, value in arguments.items()
                if key in allowed_keys or (allow_additional and key not in _LOCAL_ONLY_ARGUMENTS)
            }

        if allow_additional:
            return {
                key: value
                for key, value in arguments.items()
                if key not in _LOCAL_ONLY_ARGUMENTS
            }

        return {}


def _run_sync(operation: Callable[[], Coroutine[Any, Any, ResultT]]) -> ResultT:
    """从同步代码运行异步操作。

    Args:
        operation: 要执行的异步可调用对象。

    Returns:
        异步可调用对象返回的结果。

    Raises:
        BaseException: 重新抛出异步操作中的异常。
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(operation())

    result: dict[str, ResultT] = {}
    failure: dict[str, BaseException] = {}

    def _runner() -> None:
        try:
            result["value"] = asyncio.run(operation())
        except BaseException as exc:
            failure["error"] = exc

    thread = threading.Thread(target=_runner, daemon=True)
    thread.start()
    thread.join()

    if "error" in failure:
        raise failure["error"]
    return result["value"]


def _sanitize_name_segment(value: str) -> str:
    """标准化服务器或工具名称段以实现稳定的本地命名。

    Args:
        value: 原始服务器或工具名。

    Returns:
        小写 ASCII 安全标识符段。
    """
    normalized = _NAME_SEGMENT_RE.sub("_", value.strip().lower()).strip("_")
    return normalized or "tool"


def _dedupe_server_name_segment(base_segment: str, server_name: str, used_segments: set[str]) -> str:
    """消歧标准化后冲突的服务器名段。

    Args:
        base_segment: 首选的标准化服务器名段。
        server_name: 配置中的原始服务器名。
        used_segments: 已分配的本地服务器名段。

    Returns:
        唯一的本地服务器名段。
    """
    suffix_source = server_name.encode("utf-8")
    unique_segment = f"{base_segment}_{hashlib.sha1(suffix_source).hexdigest()[:8]}"
    salt = 1
    while unique_segment in used_segments:
        unique_segment = (
            f"{base_segment}_{hashlib.sha1(suffix_source + f':{salt}'.encode('utf-8')).hexdigest()[:8]}"
        )
        salt += 1
    return unique_segment


def _dedupe_local_tool_name(candidate: str, remote_name: str, seen_names: dict[str, str]) -> str:
    """确定性地消歧冲突的本地 MCP 工具名称。

    Args:
        candidate: 首选的本地工具名称。
        remote_name: 原始远程工具名。
        seen_names: 已分配的本地名称到远程名称的映射。

    Returns:
        一个服务器的唯一本地工具名称。
    """
    existing_remote = seen_names.get(candidate)
    if existing_remote is None:
        seen_names[candidate] = remote_name
        return candidate
    if existing_remote == remote_name:
        return candidate

    suffix_source = remote_name.encode("utf-8")
    unique_name = f"{candidate}_{hashlib.sha1(suffix_source).hexdigest()[:8]}"
    salt = 1
    while unique_name in seen_names and seen_names[unique_name] != remote_name:
        unique_name = f"{candidate}_{hashlib.sha1(suffix_source + f':{salt}'.encode('utf-8')).hexdigest()[:8]}"
        salt += 1

    logger.warning("Disambiguated MCP tool name collision: %s -> %s", remote_name, unique_name)
    seen_names[unique_name] = remote_name
    return unique_name


def _tool_is_enabled(tool_name: str, enabled_tools: list[str]) -> bool:
    """检查远程工具是否通过配置白名单。

    Args:
        tool_name: 远程工具名。
        enabled_tools: 已配置的白名单。

    Returns:
        当工具应在本地暴露时返回 ``True``。
    """
    if not enabled_tools:
        return False
    return "*" in enabled_tools or tool_name in enabled_tools


def _normalize_schema_node(value: Any) -> Any:
    """递归标准化可空 JSON Schema 片段。

    Args:
        value: Schema 片段。

    Returns:
        标准化后的 schema 片段。
    """
    if isinstance(value, dict):
        normalized = {key: _normalize_schema_node(item) for key, item in value.items()}
        normalized_type = normalized.get("type")
        if isinstance(normalized_type, list):
            non_null_types = [item for item in normalized_type if item != "null"]
            if not non_null_types:
                normalized.pop("type", None)
            elif len(non_null_types) == 1:
                normalized["type"] = non_null_types[0]
            else:
                normalized["type"] = non_null_types
        elif normalized_type == "null":
            normalized.pop("type", None)

        for key in ("anyOf", "oneOf"):
            norm_branches = normalized.get(key)
            orig_branches = value.get(key)
            if isinstance(norm_branches, list) and isinstance(orig_branches, list):
                # 在递归标准化将 {"type": "null"} → {} 的 "type" 键
                # 剥离之前，根据 *原始* 分支检查空值。
                # 这保留了 Copilot 的要求：{} 在 JSON Schema 中表示
                # "接受任何内容"，绝不能被视为仅空值。
                normalized[key] = [
                    nb for nb, ob in zip(norm_branches, orig_branches)
                    if not _is_null_schema(ob)
                ]

        return normalized

    if isinstance(value, list):
        return [_normalize_schema_node(item) for item in value]

    return value


def _collapse_nullable_union(schema: dict[str, Any]) -> dict[str, Any]:
    """当存在单个非空分支时折叠顶层可空联合。

    Args:
        schema: 已标准化的 schema。

    Returns:
        可能时折叠后的 schema；否则返回原始 schema。
    """
    for key in ("anyOf", "oneOf"):
        branches = schema.get(key)
        if isinstance(branches, list) and len(branches) == 1 and isinstance(branches[0], dict):
            merged = dict(schema)
            merged.pop(key, None)
            merged.update(branches[0])
            return merged
    return schema


def _schema_looks_object_like(schema: dict[str, Any]) -> bool:
    """判断 schema 是否看起来描述一个顶层对象。"""
    if schema.get("type") == "object":
        return True
    if isinstance(schema.get("properties"), dict):
        return True
    if "additionalProperties" in schema or "patternProperties" in schema or "$ref" in schema:
        return True

    for key in _SCHEMA_COMPOSITION_KEYS:
        branches = schema.get(key)
        if isinstance(branches, list) and any(isinstance(branch, dict) and _schema_looks_object_like(branch) for branch in branches):
            return True

    return False


def _schema_uses_composed_top_level_rules(schema: dict[str, Any]) -> bool:
    """判断 schema 是否依赖顶层组合或引用。"""
    if "$ref" in schema or "patternProperties" in schema:
        return True
    return any(isinstance(schema.get(key), list) and schema[key] for key in _SCHEMA_COMPOSITION_KEYS)


def _collect_top_level_property_names(schema: dict[str, Any] | None) -> set[str]:
    """跨组合对象 schema 收集顶层属性名。"""
    if not isinstance(schema, dict):
        return set()

    names: set[str] = set()
    properties = schema.get("properties")
    if isinstance(properties, dict):
        names.update(key for key in properties if isinstance(key, str))

    for key in _SCHEMA_COMPOSITION_KEYS:
        branches = schema.get(key)
        if isinstance(branches, list):
            for branch in branches:
                names.update(_collect_top_level_property_names(branch))

    return names


def _schema_allows_additional_top_level_keys(schema: dict[str, Any] | None) -> bool:
    """判断 schema 是否可能接受已知属性之外的顶层键。"""
    if not isinstance(schema, dict):
        return False
    if "$ref" in schema:
        return True
    if _schema_keyword_allows_values(schema.get("additionalProperties")):
        return True

    pattern_properties = schema.get("patternProperties")
    if isinstance(pattern_properties, dict) and pattern_properties:
        return True

    for key in _SCHEMA_COMPOSITION_KEYS:
        branches = schema.get(key)
        if isinstance(branches, list) and any(_schema_allows_additional_top_level_keys(branch) for branch in branches):
            return True

    return False


def _schema_keyword_allows_values(value: Any) -> bool:
    """判断 schema 关键字是否编码了开放式允许。"""
    return value is not None and value is not False


def _is_null_schema(schema: Any) -> bool:
    """判断 schema 分支是否仅表示 ``null``。

    Args:
        schema: 候选 schema 分支。

    Returns:
        当分支编码仅空值 schema 时返回 ``True``。
    """
    if not isinstance(schema, dict):
        return False
    branch_type = schema.get("type")
    return branch_type == "null" or branch_type == ["null"]


def _normalize_call_tool_result(result: CallToolResult) -> dict[str, Any]:
    """将 FastMCP 调用结果转换为本地 JSON 载荷格式。

    Args:
        result: 解析后的 FastMCP 工具结果。

    Returns:
        包含 ``status`` 以及结构化/文本内容的标准化载荷。
    """
    if result.is_error:
        return {
            "status": "error",
            "error": _extract_result_error(result),
        }

    payload: dict[str, Any] = {"status": "ok"}
    if result.data is not None:
        payload["data"] = _make_jsonable(result.data)
    if result.structured_content is not None:
        payload["structured_content"] = _make_jsonable(result.structured_content)
    if result.content:
        payload["content"] = [_make_jsonable(block) for block in result.content]
        text = _extract_text_content(result.content)
        if text:
            payload["text"] = text
    return payload


def _extract_result_error(result: CallToolResult) -> str:
    """从失败的 MCP 结果中提取可读错误消息。

    Args:
        result: 失败的 FastMCP 结果。

    Returns:
        人类可读的错误文本。
    """
    text = _extract_text_content(result.content)
    if text:
        return text
    if result.structured_content is not None:
        return _to_display_text(result.structured_content)
    if result.data is not None:
        return _to_display_text(result.data)
    return "Remote MCP tool returned an error"


def _extract_text_content(content: list[Any]) -> str:
    """拼接 FastMCP 响应中的文本内容块。

    Args:
        content: 内容块列表。

    Returns:
        拼接后的文本块内容。
    """
    texts: list[str] = []
    for block in content:
        raw = _make_jsonable(block)
        if isinstance(raw, dict) and raw.get("type") == "text" and isinstance(raw.get("text"), str):
            texts.append(raw["text"])
    return "\n".join(texts).strip()


def _is_retryable_error(exc: Exception) -> bool:
    """判断失败是否应获得单次重试。

    Args:
        exc: MCP 操作抛出的异常。

    Returns:
        瞬态超时/连接失败返回 ``True``。
    """
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError, BrokenPipeError, ConnectionError, EOFError, OSError)):
        return True

    if isinstance(exc, McpError) and getattr(exc, "error", None) is not None:
        error_code = getattr(exc.error, "code", None)
        if error_code == mcp_types.CONNECTION_CLOSED:
            return True
        message = getattr(exc.error, "message", "")
        return _message_looks_transient(message)

    # ToolError 表示远程业务/验证错误，不是连接级瞬态失败。不重试。
    if isinstance(exc, ToolError):
        return False

    return _message_looks_transient(str(exc))


def _message_looks_transient(message: str) -> bool:
    """检查异常消息是否看起来是瞬态的。

    Args:
        message: 异常消息。

    Returns:
        当消息匹配常见瞬态失败标记时返回 ``True``。
    """
    lowered = message.lower()
    return any(token in lowered for token in _TRANSIENT_ERROR_TOKENS)


def _format_exception_message(exc: Exception) -> str:
    """将异常渲染为面向用户的错误字符串。

    Args:
        exc: 要格式化的异常。

    Returns:
        人类可读的错误消息。
    """
    if isinstance(exc, McpError) and getattr(exc, "error", None) is not None:
        return getattr(exc.error, "message", str(exc))
    return str(exc) or type(exc).__name__


def _make_jsonable(value: Any) -> Any:
    """将 FastMCP 响应载荷转换为 JSON 可序列化对象。

    Args:
        value: 任意响应值。

    Returns:
        JSON 可序列化的等价物。
    """
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", by_alias=True, exclude_none=True)
    if isinstance(value, list):
        return [_make_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _make_jsonable(item) for key, item in value.items()}
    return value


def _json_default(value: Any) -> Any:
    """``json.dumps`` 使用的回退序列化器。

    Args:
        value: 被标准编码器拒绝的值。

    Returns:
        JSON 可序列化的表示。
    """
    return _make_jsonable(value)


def _to_display_text(value: Any) -> str:
    """将结构化值渲染为紧凑的人类可读文本。

    Args:
        value: 结构化响应值。

    Returns:
        人类可读的字符串。
    """
    jsonable = _make_jsonable(value)
    if isinstance(jsonable, str):
        return jsonable
    return json.dumps(jsonable, ensure_ascii=False, sort_keys=True)


__all__ = [
    "MCPRemoteTool",
    "MCPRemoteToolSpec",
    "MCPServerAdapter",
    "build_mcp_tool_wrappers",
    "format_mcp_server_name_collision_warning",
    "make_mcp_tool_name",
    "normalize_mcp_tool_schema",
    "resolve_mcp_server_tool_name_segments",
]
