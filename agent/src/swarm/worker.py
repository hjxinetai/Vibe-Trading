"""Swarm Worker：独立的工作器执行引擎，采用轻量级 ReAct 循环。

直接使用 ChatLLM.chat + 手动 for 循环（不实例化 AgentLoop），
保持工作器自包含且代理核心不变。
"""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from src.agent.context import ContextBuilder
from src.agent.progress import HeartbeatTimer
from src.agent.skills import SkillsLoader
from src.agent.tools import ToolRegistry
from src.config.schema import AgentConfig
from src.providers.chat import ChatLLM
from src.swarm.models import (
    SwarmAgentSpec,
    SwarmEvent,
    SwarmTask,
    WorkerResult,
)
from src.tools import build_swarm_registry
from src.tools.mcp import MCPRemoteTool
from src.tools.redaction import is_sensitive_arg, redact_payload

logger = logging.getLogger(__name__)

_DEFAULT_MAX_ITERATIONS = int(os.getenv("SWARM_WORKER_MAX_ITER", "50"))
_DEFAULT_TIMEOUT_SECONDS = int(os.getenv("SWARM_WORKER_TIMEOUT", "300"))


def _heartbeat_interval_s() -> float:
    """从环境变量解析心跳间隔，对异常值具有鲁棒性。

    与 :func:`SwarmStore.compute_stale_threshold` 中的解析规则保持一致
    —— 两端使用相同的环境变量，因此必须以相同方式失败。无效值
    （``"abc"``、空值）回退到 3.0 秒，而不是导致导入崩溃。
    """
    try:
        return float(os.getenv("SWARM_HEARTBEAT_INTERVAL_S", "3.0"))
    except ValueError:
        return 3.0


_HEARTBEAT_INTERVAL_S = _heartbeat_interval_s()
_MAX_TOKEN_ESTIMATE = 60_000


def _emit(
    callback: Callable[[SwarmEvent], None] | None,
    event_type: str,
    agent_id: str,
    task_id: str,
    data: dict | None = None,
) -> None:
    """通过回调函数发射 swarm 事件（如果提供了回调）。

    Args:
        callback: 可选的事件回调函数。
        event_type: 事件类型字符串。
        agent_id: 代理标识符。
        task_id: 任务标识符。
        data: 附加事件数据。
    """
    if callback is None:
        return
    event = SwarmEvent(
        type=event_type,
        agent_id=agent_id,
        task_id=task_id,
        data=data or {},
        timestamp=datetime.now(timezone.utc).isoformat(),
    )
    try:
        callback(event)
    except Exception:
        logger.warning("Event callback failed for %s", event_type, exc_info=True)


def _filter_skill_descriptions(loader: SkillsLoader, skill_names: list[str]) -> str:
    """返回按给定白名单过滤的技能描述。

    Args:
        loader: 已加载所有技能的 SkillsLoader 实例。
        skill_names: 要包含的技能名称。空列表表示包含全部。

    Returns:
        格式化的技能描述字符串。
    """
    if not skill_names:
        return loader.get_descriptions()
    lines: list[str] = []
    for skill in loader.skills:
        if skill.name in skill_names:
            lines.append(f"  - {skill.name}: {skill.description}")
    return "\n".join(lines) if lines else "(no matching skills)"


def _estimate_tokens(
    messages: list[dict],
    response: object,
) -> tuple[int, int]:
    """返回单次 LLM 调用的 token 用量，优先使用真实值。

    优先使用由 :func:`ChatLLM._parse_response` 附加到响应上的
    提供商报告计数（``usage_metadata``）。仅在提供商未返回用量数据时
    回退到字符长度启发式估算（``len // 4``）—— 保持对遗留或部分响应的
    行为兼容性，同时使每次运行的总计（用于
    ``SwarmRun.total_input_tokens`` / ``total_output_tokens``）反映
    真实计费，而非对 CJK 不友好的字符计数猜测。

    Args:
        messages: 本次调用发送给 LLM 的消息。仅在
            ``response.usage_metadata`` 缺失时用于回退估算。
        response: 来自 ``ChatLLM.chat`` /
            ``ChatLLM.stream_chat`` 的 ``LLMResponse``。

    Returns:
        (input_tokens, output_tokens) 元组。任一分量可能为零
        —— 这仅表示提供商未报告该值且回退估算也无法计算
        （例如二进制内容）。
    """
    from src.providers.chat import LLMResponse

    if isinstance(response, LLMResponse) and response.usage_metadata:
        usage = response.usage_metadata
        real_input = int(usage.get("input_tokens") or 0)
        real_output = int(usage.get("output_tokens") or 0)
        if real_input or real_output:
            return real_input, real_output

    # 回退：提供商未返回 usage_metadata。根据序列化消息长度和
    # 响应内容长度估算。约 4 个字符对应 1 个英文 token；
    # 对 CJK / 泰文 / 大量 emoji 的提示词会低估，但至少保留了原有行为。
    try:
        input_tokens = len(json.dumps(messages, ensure_ascii=False)) // 4
    except Exception:
        input_tokens = 0

    if isinstance(response, LLMResponse):
        output_tokens = len(response.content or "") // 4
    else:
        output_tokens = 0

    return input_tokens, output_tokens


def build_worker_prompt(
    agent_spec: SwarmAgentSpec,
    upstream_summaries: dict[str, str],
    skill_descriptions: str,
    grounding_block: str = "",
) -> str:
    """构建工作器的系统提示，包含角色、上游上下文和技能。

    Args:
        agent_spec: 代理的角色规格。
        upstream_summaries: context_key -> 上游任务摘要的映射。
        skill_descriptions: 预过滤的技能描述文本。
        grounding_block: 可选的 "Ground Truth" markdown，由
            :func:`src.swarm.grounding.format_grounding_block` 生成。
            插入到执行规则部分之前，使工作器在任何工具决策前看到
            真实的近期价格。空字符串则完全跳过该部分。

    Returns:
        工作器 LLM 的完整系统提示字符串。
    """
    upstream_block = ""
    if upstream_summaries:
        sections = []
        for key, summary in upstream_summaries.items():
            sections.append(f"### {key}\n{summary}")
        upstream_block = (
            "## Upstream Context (from previous agents)\n\n"
            + "\n\n".join(sections)
        )

    prompt_parts = [
        f"## Role\n\n{agent_spec.role}",
        agent_spec.system_prompt.replace("{upstream_context}", upstream_block),
    ]

    if skill_descriptions and skill_descriptions != "(no matching skills)":
        prompt_parts.append(
            f"## Available Skills (use load_skill to access full documentation)\n\n{skill_descriptions}"
        )

    if grounding_block:
        # 放在执行规则之前，以便工作器规划首次工具调用时该内容在作用域内。
        # 该块已包含明确的指令，要求优先使用这些价格而非训练数据。
        prompt_parts.append(grounding_block)

    # 通用反捏造规则。grounding_block 携带类似指令，但仅在 user_vars 提供
    # 显式符号时渲染。自由格式的提示词（如"查看 A 股短期情绪"）否则
    # 会让工作器没有任何护栏，从而愉快地引用训练数据中的价格和行业权重。
    # 此块无条件应用该规则——包括没有数据工具的聚合/综合代理，
    # 这些代理之前没有任何禁止编造数字的指令。
    prompt_parts.append(
        "## Data Citation Discipline (HARD RULE)\n\n"
        "Every specific number you cite in your output — prices, percentages, "
        "volumes, fund flows, market-cap rankings, sector weights, ETF codes, "
        "ticker recommendations — MUST be traceable to one of:\n"
        "  (a) a tool call result obtained in THIS run,\n"
        "  (b) the Ground Truth block above (if present),\n"
        "  (c) the Upstream Context above (if present and the upstream agent "
        "itself sourced it from (a) or (b)).\n\n"
        "You may NOT cite numbers from memory or training data. Markets have "
        "moved since your cutoff; any specific price/percentage you recall is "
        "wrong by default.\n\n"
        "If you cannot back a number with (a), (b), or (c), you have two "
        "choices:\n"
        "  - call a data tool to fetch it (preferred), or\n"
        "  - omit the number and qualify the statement (e.g. \"directional "
        "only — not verified against live data\").\n\n"
        "This rule applies equally to synthesis / aggregator / editor roles "
        "that lack data tools. If upstream did not provide a specific number, "
        "do NOT introduce one from training data — say the upstream omitted "
        "it and proceed without."
    )

    prompt_parts.append(
        "## Execution Rules\n\n"
        "You have a HARD LIMIT of 20 tool calls. After that you will be cut off. Work efficiently.\n\n"
        "**Phase 1 — Plan (0 tool calls):** Before calling any tool, state your plan in 3-5 bullet points.\n\n"
        "**Phase 2 — Execute (≤15 tool calls):**\n"
        "- `load_skill` first to get data access methods and analysis patterns.\n"
        "- Write ONE focused Python script via `write_file`, then run it with `bash python script.py`.\n"
        "- Do NOT write long Python code inside bash. Use write_file + bash.\n"
        "- Do NOT fetch data with curl/requests. Use the patterns from load_skill (yfinance, OKX API via Python).\n"
        "- If a script fails, read the error, fix with `edit_file`, re-run. Max 2 retries per script.\n\n"
        "**Phase 3 — Summarize (MUST use write_file):**\n"
        "- You MUST call `write_file` with path `report.md` to save your final report as a markdown file.\n"
        "- This is REQUIRED, not optional. Your final response MUST include a write_file call for report.md.\n"
        "- The report must include specific numbers, dates, and actionable conclusions.\n"
        "- After writing report.md, output a brief 2-3 sentence summary in your text response.\n"
        "- Respond in the same language as the task prompt."
    )

    now = datetime.now()
    prompt_parts.append(
        f"## Current Date & Time\n\n"
        f"Today is {now.strftime('%A, %B %d, %Y %H:%M (local)')}."
    )

    return "\n\n".join(prompt_parts)


def run_worker(
    agent_spec: SwarmAgentSpec,
    task: SwarmTask,
    upstream_summaries: dict[str, str],
    user_vars: dict[str, str],
    run_dir: Path,
    event_callback: Callable[[SwarmEvent], None] | None = None,
    include_shell_tools: bool = False,
    grounding_block: str = "",
    agent_config: AgentConfig | None = None,
) -> WorkerResult:
    """使用轻量级 ReAct 循环执行单个工作器任务。

    步骤：
      1. 从 agent_spec.tools 构建过滤后的 ToolRegistry
      2. 使用 agent_spec.model_name 创建 ChatLLM
      3. 构建包含角色 + 上游摘要 + 过滤技能的系统提示
      4. 使用 user_vars 解析 task.prompt_template
      5. 运行 ReAct 循环（for iteration in range(max_iterations)）
      6. 将摘要写入 artifacts/{agent_id}/summary.md
      7. 返回 WorkerResult

    Args:
        agent_spec: 代理角色规格，包含工具/技能/模型配置。
        task: 要执行的任务，包括提示模板。
        upstream_summaries: 按 input_from 键索引的上游任务摘要。
        user_vars: 用户提供的模板渲染变量。
        run_dir: .swarm/runs/{run_id}/ 目录路径。
        event_callback: 可选的 swarm 事件回调。
        include_shell_tools: 此工作器是否可以注册 shell 工具。
        grounding_block: 可选的预渲染 "Ground Truth" markdown，
            将工作器锚定在 ``user_vars`` 中提及的符号的真实近期价格上。
            原样转发给 :func:`build_worker_prompt`。
        agent_config: 可选的已解析代理配置，携带远程 MCP 服务器定义。
            从 :class:`SwarmRuntime` 传入，由 :func:`build_swarm_registry`
            消费，用于在应用代理白名单之前将远程 MCP 工具与本地工具池
            合并。``None`` 保留先前的仅本地行为。

    Returns:
        包含状态、摘要、产物和迭代次数的 WorkerResult。
    """
    agent_id = agent_spec.id
    task_id = task.id
    max_iterations = agent_spec.max_iterations or _DEFAULT_MAX_ITERATIONS
    timeout = agent_spec.timeout_seconds or _DEFAULT_TIMEOUT_SECONDS

    _emit(event_callback, "worker_started", agent_id, task_id)

    # 1. 构建每个工作器的工具注册表——本地工具池加上任何操作者
    #    暴露的 MCP 工具，投影到代理的白名单上。
    registry = build_swarm_registry(
        agent_spec.tools,
        agent_config=agent_config,
        include_shell_tools=include_shell_tools,
    )

    # 2. 创建 LLM
    llm = ChatLLM(model_name=agent_spec.model_name)

    # 3. 构建包含过滤技能的系统提示
    skills_loader = SkillsLoader()
    skill_desc = _filter_skill_descriptions(skills_loader, agent_spec.skills)
    system_prompt = build_worker_prompt(
        agent_spec, upstream_summaries, skill_desc, grounding_block=grounding_block,
    )

    # 4. 使用用户变量解析提示模板（缺失变量 → LLM 推断）
    class _FallbackDict(dict):
        """提示 LLM 推断缺失模板变量的字典。"""
        def __missing__(self, key: str) -> str:
            return f"(determine the appropriate {key} based on the objective)"

    template_vars = _FallbackDict(user_vars)

    try:
        user_prompt = task.prompt_template.format_map(_FallbackDict(template_vars))
    except (KeyError, ValueError) as exc:
        error_msg = f"Failed to render prompt template: {exc}"
        _emit(event_callback, "worker_failed", agent_id, task_id, {"error": error_msg})
        return WorkerResult(
            status="failed", summary="", iterations=0, error=error_msg,
            input_tokens=0, output_tokens=0,
        )

    # 5. 构建初始消息
    messages: list[dict] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    # 6. ReAct 循环
    artifact_dir = run_dir / "artifacts" / agent_id
    artifact_dir.mkdir(parents=True, exist_ok=True)

    t0 = time.monotonic()
    iteration = 0
    summary = ""
    total_input_tokens = 0
    total_output_tokens = 0

    # 注入"收尾"提示的阈值（预算的 80%）
    wrap_up_at = max(1, int(max_iterations * 0.8))
    last_assistant_content = ""

    _KEEP_RECENT_TOOLS = 3
    data_tool_calls = 0

    for iteration in range(max_iterations):
        # 微压缩：清除旧的工具结果以防止 token 膨胀
        tool_msgs = [m for m in messages if m.get("role") == "tool"]
        if len(tool_msgs) > _KEEP_RECENT_TOOLS:
            for msg in tool_msgs[:-_KEEP_RECENT_TOOLS]:
                content = msg.get("content", "")
                if isinstance(content, str) and len(content) > 100:
                    msg["content"] = "[cleared]"

        # 检查超时
        elapsed = time.monotonic() - t0
        if elapsed > timeout:
            summary = _best_summary(messages, last_assistant_content) or f"Worker timed out after {elapsed:.0f}s ({iteration} iterations)"
            summary = _resolve_summary(artifact_dir, summary)
            _emit(event_callback, "worker_timeout", agent_id, task_id, {"elapsed": elapsed})
            _write_summary(artifact_dir, summary)
            _persist_messages(artifact_dir, messages)
            return WorkerResult(
                status="timeout",
                summary=summary,
                artifact_paths=_collect_artifacts(artifact_dir),
                iterations=iteration,
                input_tokens=total_input_tokens,
                output_tokens=total_output_tokens,
            )

        # 检查 token 估算
        token_estimate = len(json.dumps(messages, ensure_ascii=False)) // 4
        if token_estimate > _MAX_TOKEN_ESTIMATE:
            summary = last_assistant_content or f"Worker context too large (~{token_estimate} tokens, {iteration} iterations)"
            summary = _resolve_summary(artifact_dir, summary)
            _emit(event_callback, "worker_token_limit", agent_id, task_id, {"tokens": token_estimate})
            _write_summary(artifact_dir, summary)
            return WorkerResult(
                status="token_limit",
                summary=summary,
                artifact_paths=_collect_artifacts(artifact_dir),
                iterations=iteration,
                input_tokens=total_input_tokens,
                output_tokens=total_output_tokens,
            )

        # 接近迭代限制时注入收尾提示
        if iteration == wrap_up_at:
            remaining = max_iterations - iteration
            messages.append({
                "role": "user",
                "content": (
                    f"[SYSTEM] You have {remaining} iterations remaining. "
                    "If report.md is not written yet, make one final write_file call for report.md. "
                    "Otherwise stop calling tools and output your final analysis summary as plain text."
                ),
            })

        # 在最后一次迭代时，不传工具定义调用 LLM 以强制输出文本
        is_last_iteration = iteration == max_iterations - 1
        tool_defs = None if is_last_iteration else registry.get_definitions()

        # 流式调用 LLM——moonshot/kimi 的非流式调用不可靠
        #（issue #42），且流式调用也为仪表盘提供实时进度。
        try:
            remaining_timeout = max(10, int(timeout - elapsed))

            def _on_text_chunk(delta: str) -> None:
                _emit(event_callback, "worker_text", agent_id, task_id,
                      {"content": delta, "iteration": iteration})

            # LLM 流式传输可能在请求开始和第一个文本块之间停滞 30 秒以上
            #（慢首 token 提供商、推理模型的思考阶段、无文本的纯工具调用响应）。
            # 如果没有心跳信号，过期运行收割器会在静默时间超过基于心跳的
            # 阈值时将健康运行标记为失败。使用与工具执行相同的 HeartbeatTimer
            # 包裹此调用，使 events.jsonl 无论提供商在做什么都能每隔几秒
            # 获得一条新记录。
            def _on_llm_heartbeat(payload: dict) -> None:
                _emit(
                    event_callback,
                    "task_heartbeat",
                    agent_id,
                    task_id,
                    {**payload, "iteration": iteration, "phase": "llm"},
                )

            with HeartbeatTimer(
                tool_name=f"llm:{agent_spec.model_name or 'default'}",
                interval=_HEARTBEAT_INTERVAL_S,
                emit=_on_llm_heartbeat,
            ):
                response = llm.stream_chat(
                    messages,
                    tools=tool_defs,
                    timeout=remaining_timeout,
                    on_text_chunk=_on_text_chunk,
                )
        except Exception as exc:
            error_msg = f"LLM call failed at iteration {iteration}: {exc}"
            logger.warning(error_msg)
            _emit(event_callback, "worker_failed", agent_id, task_id, {"error": error_msg})
            return WorkerResult(
                status="failed",
                summary=_resolve_summary(artifact_dir, last_assistant_content or ""),
                artifact_paths=_collect_artifacts(artifact_dir),
                iterations=iteration,
                error=error_msg,
                input_tokens=total_input_tokens,
                output_tokens=total_output_tokens,
            )

        # 累计 token 计数
        iter_in, iter_out = _estimate_tokens(messages, response)
        total_input_tokens += iter_in
        total_output_tokens += iter_out

        # 跟踪最后一条有意义的助手内容
        if response.content and len(response.content.strip()) > 20:
            last_assistant_content = response.content

        # 如果没有工具调用，这是最终响应
        if not response.has_tool_calls:
            summary = response.content or last_assistant_content or "(no summary)"
            summary = _resolve_summary(artifact_dir, summary)
            _write_summary(artifact_dir, summary)
            reason = _classify_deliverable(
                summary,
                is_data_agent=_is_data_agent(agent_spec),
                report_written=_report_written(artifact_dir),
                data_tool_calls=data_tool_calls,
            )
            if reason:
                _emit(event_callback, "worker_incomplete", agent_id, task_id,
                      {"iterations": iteration + 1, "reason": reason})
                return WorkerResult(
                    status="incomplete",
                    summary=summary,
                    artifact_paths=_collect_artifacts(artifact_dir),
                    iterations=iteration + 1,
                    error=f"output contract not met: {reason}",
                    input_tokens=total_input_tokens,
                    output_tokens=total_output_tokens,
                )
            _emit(event_callback, "worker_completed", agent_id, task_id, {"iterations": iteration + 1})
            return WorkerResult(
                status="completed",
                summary=summary,
                artifact_paths=_collect_artifacts(artifact_dir),
                iterations=iteration + 1,
                input_tokens=total_input_tokens,
                output_tokens=total_output_tokens,
            )

        # 追加包含工具调用的助手消息
        messages.append(
            ContextBuilder.format_assistant_tool_calls(
                response.tool_calls,
                content=response.content,
                reasoning_content=response.reasoning_content,
            )
        )

        # 执行每个工具调用——注入 run_dir 使工具写入 artifact_dir 内
        for tc in response.tool_calls:
            mcp_meta = _remote_tool_metadata(registry, tc.name)
            _emit(
                event_callback, "tool_call", agent_id, task_id,
                {"tool": tc.name, "iteration": iteration,
                 "arguments": _preview_tool_arguments(tc.arguments),
                 **mcp_meta},
            )
            tc_start = time.monotonic()
            args = {**tc.arguments, "run_dir": str(artifact_dir)}

            # 用心跳包裹工具执行，使 events.jsonl 尾部每隔几秒有新的时间戳。
            # 过期运行收割器依赖此信号区分挂起的工具调用和死亡的主机；
            # CLI 仪表盘 / SSE 客户端也能获得实时的"仍在工作"心跳。
            def _on_heartbeat(payload: dict) -> None:
                _emit(
                    event_callback,
                    "task_heartbeat",
                    agent_id,
                    task_id,
                    {**payload, "iteration": iteration, "phase": "tool"},
                )

            with HeartbeatTimer(
                tool_name=tc.name,
                interval=_HEARTBEAT_INTERVAL_S,
                emit=_on_heartbeat,
            ):
                result = registry.execute(tc.name, args)
            if tc.name != "load_skill" and not _is_error_result(result):
                data_tool_calls += 1
            tc_elapsed = time.monotonic() - tc_start
            _emit(
                event_callback, "tool_result", agent_id, task_id,
                {"tool": tc.name, "elapsed_ms": int(tc_elapsed * 1000),
                 "status": "ok", "iteration": iteration,
                  "result_preview": _preview_tool_result(result),
                 **mcp_meta},
            )
            messages.append(
                ContextBuilder.format_tool_result(tc.id, tc.name, result[:10_000])
            )

    # 达到迭代限制——使用最后一条有意义的内容作为摘要
    summary = _best_summary(messages, last_assistant_content) or f"Worker hit iteration limit ({max_iterations} iterations)"
    summary = _resolve_summary(artifact_dir, summary)
    _write_summary(artifact_dir, summary)
    _persist_messages(artifact_dir, messages)
    reason = _classify_deliverable(
        summary,
        is_data_agent=_is_data_agent(agent_spec),
        report_written=_report_written(artifact_dir),
        data_tool_calls=data_tool_calls,
    )
    if reason:
        _emit(event_callback, "worker_incomplete", agent_id, task_id,
              {"iterations": max_iterations, "reason": f"iteration limit; {reason}"})
        return WorkerResult(
            status="incomplete",
            summary=summary,
            artifact_paths=_collect_artifacts(artifact_dir),
            iterations=max_iterations,
            error=f"hit iteration limit without a valid deliverable: {reason}",
            input_tokens=total_input_tokens,
            output_tokens=total_output_tokens,
        )
    _emit(event_callback, "worker_iteration_limit", agent_id, task_id)
    return WorkerResult(
        status="completed",
        summary=summary,
        artifact_paths=_collect_artifacts(artifact_dir),
        iterations=max_iterations,
        input_tokens=total_input_tokens,
        output_tokens=total_output_tokens,
    )


def _best_summary(messages: list[dict], fallback: str) -> str:
    """从所有助手消息中提取最佳摘要。"""
    texts = [
        m["content"] for m in messages
        if m.get("role") == "assistant" and m.get("content")
        and len(m["content"].strip()) > 100
    ]
    if texts:
        return max(texts, key=len)
    return fallback


def _remote_tool_metadata(registry: ToolRegistry, tool_name: str) -> dict[str, str]:
    """如果 ``tool_name`` 是远程 MCP 工具，返回其 MCP 路由元数据。

    ``events.jsonl`` 的审计者需要一眼看出 swarm 工作器访问了哪个远程
    MCP 服务器以及*原始*（无前缀的）工具名称是什么。本地侧名称已在
    ``data["tool"]`` 中；当注册工具是 :class:`MCPRemoteTool` 时，此
    辅助函数补充缺失的 ``server`` + ``remote_tool`` 对。仅本地工具
    返回空字典，使其事件负载不变。
    """
    tool = registry.get(tool_name)
    if not isinstance(tool, MCPRemoteTool):
        return {}
    spec = getattr(tool, "_spec", None)
    if spec is None:
        return {}
    return {"server": spec.server_name, "remote_tool": spec.remote_name}


def _preview_tool_arguments(arguments: dict) -> dict[str, str]:
    """返回用于流式事件的简短、脱敏的参数预览。"""
    preview: dict[str, str] = {}
    for key, value in arguments.items():
        if key == "run_dir":
            continue
        if is_sensitive_arg(key):
            preview[key] = "[redacted]"
            continue
        preview[key] = _truncate_preview(redact_payload(value))
    return preview


def _preview_tool_result(result: str) -> str:
    """返回用于流式事件的简短、脱敏的结果预览。"""
    try:
        parsed = json.loads(result)
    except (TypeError, ValueError):
        return _truncate_preview(result)
    return _truncate_preview(redact_payload(parsed))


def _truncate_preview(value: Any, *, limit: int = 200) -> str:
    """将事件预览负载字符串化并截断。"""
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False, default=str)
    else:
        text = str(value)
    return text if len(text) <= limit else text[:limit] + "..."


# 本身不获取/计算市场数据的工具。如果代理的整个工具集是这些工具的
# 子集，则该代理是综合/编辑角色（例如 equity_research_team 中的
# 研究编辑），可以合法地产生无工具调用的文本交付物——不得因
# "无工具证据"而判定为失败（否则会回退正确运行；参见 #115 框架）。
_GENERIC_TOOLS = {"bash", "read_file", "write_file", "load_skill", "edit_file"}

_UNPARSED_TOOL_MARKERS = (
    "<\uff5ctool\u2581calls\u2581begin\uff5c>",
    "<tool_calls_begin>",
    "<tool_call_begin>",
    "<tool_sep>",
    "tool\u2581sep",
)
_FABRICATION_MARKERS = ("mock data", "without actual data", "fabricated data", "placeholder data")
_PLAN_PREFIXES = (
    "# phase 1", "## phase 1", "### phase 1",
    "phase 1 \u2014 plan", "phase 1 - plan", "phase 1: plan",
    "# plan", "## plan", "### plan", "**plan**",
)
_HANDOFF_TAILS = (
    "execute", "execute.", "execute:", "skills.", "skills", "proceed?",
    "proceed.", "without writing files.", "let me adjust the approach",
    "let me adjust the approach.", "stand by for final synthesis.",
)


def _report_written(artifact_dir: Path) -> bool:
    """当且仅当工作器实际生成了非空的 report.md 时返回 True。"""
    try:
        p = artifact_dir / "report.md"
        return p.is_file() and bool(p.read_text(encoding="utf-8").strip())
    except Exception:
        return False


def _is_data_agent(agent_spec: SwarmAgentSpec) -> bool:
    """拥有至少一个超出通用工具集的数据/分析工具的代理。"""
    return bool(set(agent_spec.tools or []) - _GENERIC_TOOLS)


def _is_error_result(result: str) -> bool:
    """工具调用是否返回了顶层错误信封？

    将结果解析为 JSON 并检查顶层 ``status == "error"``。
    嵌套的 ``status``（例如在 ``data`` 内部）被有意忽略——只有
    信封对交付物合约有影响。

    对于截断或非 JSON 负载，回退到对头部进行快速子串检查，
    因此该函数对流式/部分输出具有鲁棒性，且不会抛出异常。
    """
    text = (result or "").strip()
    if not text or not text.startswith("{"):
        return False
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError):
        # 截断/非 JSON 负载——保留原始启发式方法，以便我们永远不会
        # 在工作器热路径上的分类器中抛出异常。
        head = text[:160].lower()
        return '"status": "error"' in head or '"status":"error"' in head
    return isinstance(parsed, dict) and parsed.get("status") == "error"


def _classify_deliverable(
    summary: str,
    *,
    is_data_agent: bool,
    report_written: bool,
    data_tool_calls: int,
) -> str | None:
    """混合输出合约。当工作器未产生实质性交付物时返回简短原因字符串，
    否则返回 ``None``。

    内容健全性检查适用于每个代理；工具证据要求仅适用于数据代理，
    因此无工具的综合/编辑角色不会被误拒。
    """
    text = (summary or "").strip()
    if not text:
        return "empty deliverable"
    low = text.lower()
    if any(m in low for m in _UNPARSED_TOOL_MARKERS):
        return "unparsed tool-call markup (provider did not parse tool calls)"
    if any(m in low for m in _FABRICATION_MARKERS):
        return "explicitly fabricated / mock data"
    if text.startswith("{") and '"status"' in text[:40] and (
        '"content"' in text[:300] or '"ok"' in text[:40]
    ):
        return "raw tool-result envelope, not analysis"
    if low.startswith(_PLAN_PREFIXES):
        tail = low.rsplit("phase 2", 1)[-1].strip() if "phase 2" in low else ""
        if len(text) < 600 or low.rstrip().endswith(_HANDOFF_TAILS) or (
            "phase 2" in low and len(tail) < 80
        ):
            return "plan-only stub (no executed analysis / conclusion)"
    if is_data_agent and not report_written and data_tool_calls == 0:
        return "data agent produced no tool calls and no report.md"
    return None


def _resolve_summary(artifact_dir: Path, fallback: str) -> str:
    """如果 report.md 存在则返回其内容，否则回退到文本。"""
    report_path = artifact_dir / "report.md"
    try:
        if report_path.is_file():
            content = report_path.read_text(encoding="utf-8").strip()
            if content:
                return content
    except Exception:
        logger.warning("Failed to read report.md from %s", artifact_dir, exc_info=True)
    return fallback


def _persist_messages(artifact_dir: Path, messages: list[dict]) -> None:
    """将消息持久化到磁盘以供事后分析。"""
    try:
        path = artifact_dir / "messages.json"
        path.write_text(
            json.dumps(messages, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
    except Exception:
        logger.warning("Failed to persist messages to %s", artifact_dir, exc_info=True)


def _write_summary(artifact_dir: Path, summary: str) -> None:
    """将工作器摘要写入产物目录。

    Args:
        artifact_dir: artifacts/{agent_id}/ 目录路径。
        summary: 要写入的摘要文本。
    """
    try:
        summary_path = artifact_dir / "summary.md"
        summary_path.write_text(summary, encoding="utf-8")
    except Exception:
        logger.warning("Failed to write summary to %s", artifact_dir, exc_info=True)


def _collect_artifacts(artifact_dir: Path) -> list[str]:
    """收集代理产物目录中的所有产物文件路径。

    Args:
        artifact_dir: artifacts/{agent_id}/ 目录路径。

    Returns:
        产物文件路径字符串列表。
    """
    if not artifact_dir.exists():
        return []
    return [str(p) for p in artifact_dir.iterdir() if p.is_file()]
