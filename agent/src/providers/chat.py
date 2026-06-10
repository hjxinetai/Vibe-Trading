"""ChatLLM：支持函数调用的原始 LLM 消息接口。

ChatLLM 专为 AgentLoop ReAct 循环设计。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from src.providers.llm import build_llm


def _dedupe_finish_reason(raw: str) -> str:
    """中继（OpenRouter）逐块发出 finish_reason；AIMessageChunk.__add__
    拼接为 'stopstop'、'tool_callstool_calls' 等。返回规范后缀，
    使 ReAct 等值检查能正常工作。
    """
    return next(
        (m for m in ("tool_calls", "function_call", "content_filter", "length", "stop")
         if raw.endswith(m)),
        raw,
    )


@dataclass
class ToolCallRequest:
    """LLM 返回的工具调用请求。

    Attributes:
        id: 工具调用 ID（用于匹配 tool_result 消息）。
        name: 工具名称。
        arguments: 工具参数字典。
    """

    id: str
    name: str
    arguments: Dict[str, Any]


@dataclass
class LLMResponse:
    """LLM 响应。

    Attributes:
        content: 文本内容（最终答案或思考文本）。
        tool_calls: 工具调用请求列表。
        reasoning_content: 推理模型输出的可选思考轨迹。
        finish_reason: 结束原因字符串。
        usage_metadata: 提供商报告的真实 token 计数（可用时）。
            镜像 LangChain 的 ``AIMessage.usage_metadata``——
            ``{"input_tokens": int, "output_tokens": int, "total_tokens": int}``。
            若提供商未返回用量信息则为 ``None``；调用方应回退到启发式估算。
    """

    content: Optional[str] = None
    tool_calls: List[ToolCallRequest] = field(default_factory=list)
    reasoning_content: Optional[str] = None
    finish_reason: str = "stop"
    usage_metadata: Optional[Dict[str, int]] = None

    @property
    def has_tool_calls(self) -> bool:
        """如果响应包含工具调用则返回 True。"""
        return len(self.tool_calls) > 0


class ChatLLM:
    """支持函数调用的 LLM 聊天客户端。

    使用 build_llm() 获取 ChatOpenAI 实例，并通过 bind_tools() 附加工具定义。

    Attributes:
        model_name: 模型名称。
    """

    def __init__(self, model_name: Optional[str] = None) -> None:
        """初始化 ChatLLM。

        Args:
            model_name: 模型名称；默认为环境变量值。
        """
        self.model_name = model_name
        self._llm = build_llm(model_name=model_name)

    def chat(self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None, timeout: Optional[int] = None) -> LLMResponse:
        """同步调用 LLM。

        Args:
            messages: 消息列表（OpenAI 格式）。
            tools: 工具定义列表（OpenAI 函数调用格式）。
            timeout: 可选的单次调用超时（秒）。

        Returns:
            LLMResponse。
        """
        llm = self._llm.bind_tools(tools) if tools else self._llm
        config = {"timeout": timeout} if timeout else {}
        ai_message = llm.invoke(messages, config=config)
        return self._parse_response(ai_message)

    def stream_chat(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        on_text_chunk: Optional[Any] = None,
        timeout: Optional[int] = None,
    ) -> LLMResponse:
        """流式调用 LLM，可选转发文本增量（如思考内容）。

        迭代 AIMessageChunk；每个文本增量调用 ``on_text_chunk``。
        将块聚合为一个响应；失败时回退到 ``chat()``。

        Args:
            messages: OpenAI 格式的消息列表。
            tools: 函数调用的工具定义。
            on_text_chunk: 可选回调 ``(delta: str) -> None``。
            timeout: 可选的单次调用超时（秒）。

        Returns:
            解析后的 ``LLMResponse``。
        """
        try:
            llm = self._llm.bind_tools(tools) if tools else self._llm
            config = {"timeout": timeout} if timeout else {}
            accumulated = None
            for chunk in llm.stream(messages, config=config):
                if chunk.content and on_text_chunk:
                    on_text_chunk(chunk.content)
                accumulated = chunk if accumulated is None else accumulated + chunk
            if accumulated is None:
                return LLMResponse(content="", tool_calls=[], finish_reason="stop")
            return self._parse_response(accumulated)
        except Exception:
            return self.chat(messages, tools=tools, timeout=timeout)

    @staticmethod
    def _parse_response(ai_message: Any) -> LLMResponse:
        """将 LangChain AIMessage（或 AIMessageChunk）转换为 ``LLMResponse``。

        推理内容的唯一来源：``additional_kwargs["reasoning_content"]``，
        由 ``ChatOpenAIWithReasoning`` 在流式和非流式路径中填充。

        ``usage_metadata`` 从底层消息原样转发，使下游成本/计费审计代码
        （如 swarm worker token 汇总）可使用真实提供商 token 而非字符数
        启发式估算。对于 ``AIMessageChunk``，元数据通过 LangChain 在流式
        响应期间执行的 ``__add__`` 合并进行累积；最终聚合结果与非流式
        路径具有相同结构。
        """
        usage = getattr(ai_message, "usage_metadata", None)
        # 某些提供商 / 较旧版本的 LangChain 会暴露 ``UsageMetadata``
        # TypedDict，不经转换无法 JSON 序列化。归一化为普通
        # ``dict[str, int]``，使该值可与运行状态的其余部分一起持久化，
        # 不会出现意外。
        if usage is not None and not isinstance(usage, dict):
            try:
                usage = dict(usage)
            except (TypeError, ValueError):
                usage = None
        return LLMResponse(
            content=ai_message.content,
            tool_calls=[
                ToolCallRequest(id=tc["id"], name=tc["name"], arguments=tc["args"])
                for tc in ai_message.tool_calls
            ],
            reasoning_content=ai_message.additional_kwargs.get("reasoning_content"),
            finish_reason=_dedupe_finish_reason(
                ai_message.response_metadata.get("finish_reason", "stop")
            ),
            usage_metadata=usage,
        )
