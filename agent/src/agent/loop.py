"""AgentLoop: ReAct 核心循环。

五层上下文管理：
  第1层 (microcompact)     — 每次迭代静默裁剪旧的工具结果
  第2层 (context_collapse) — 无需 LLM 调用即可折叠长文本块（零成本）
  第3层 (auto_compact)     — LLM 结构化摘要，带 token 预算尾部保护
  第4层 (compact tool)     — 模型显式调用 compact 工具触发第3层
  第5层 (iterative update) — 第N次压缩更新前一次摘要，而非从头开始

工具执行：
  - 读写批处理：连续的只读工具通过线程并行运行
"""

from __future__ import annotations

import concurrent.futures
import json
import logging
import os
import time as _time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from src.agent.context import ContextBuilder
from src.agent.memory import WorkspaceMemory
from src.agent.progress import HeartbeatTimer, ProgressEvent, _set_emitter
from src.agent.tools import ToolRegistry
from src.agent.trace import TraceWriter
from src.core.state import RunStateStore
from src.goal.context import (
    format_goal_continuation_prompt,
    get_current_goal_context,
    goal_needs_continuation,
    goal_progress_tuple,
)
from src.providers.chat import ChatLLM
from src.tools.background_tools import get_background_manager

RUNS_DIR = Path(__file__).resolve().parents[2] / "runs"
TOKEN_THRESHOLD = int(os.getenv("TOKEN_THRESHOLD", "40000"))
KEEP_RECENT = 3
TOOL_RESULT_LIMIT = 10_000
HEARTBEAT_INTERVAL_S = float(os.getenv("VT_HEARTBEAT_INTERVAL_S", "3.0"))
GOAL_MAX_CONTINUATIONS = int(os.getenv("VIBE_TRADING_GOAL_MAX_CONTINUATIONS", "3"))

# 第2层：上下文折叠阈值
COLLAPSE_THRESHOLD = int(TOKEN_THRESHOLD * 0.7)
COLLAPSE_PRESERVE_RECENT = 6
COLLAPSE_TEXT_MIN = 2400
COLLAPSE_HEAD = 900
COLLAPSE_TAIL = 500

# 第3层：Token 预算尾部保护
TAIL_TOKEN_BUDGET = 20_000

logger = logging.getLogger(__name__)


def estimate_tokens(messages: list) -> int:
    """粗略的 token 计数估算（约4个字符/token）。

    Args:
        messages: 消息列表。

    Returns:
        估算的 token 数量。
    """
    return len(json.dumps(messages, default=str, ensure_ascii=False)) // 4


def _microcompact(messages: list) -> None:
    """第1层：静默裁剪旧的工具结果，保留最近 N 条完整。

    Args:
        messages: 消息列表（原地修改）。
    """
    tool_msgs = [m for m in messages if m.get("role") == "tool"]
    if len(tool_msgs) <= KEEP_RECENT:
        return
    for msg in tool_msgs[:-KEEP_RECENT]:
        content = msg.get("content", "")
        if isinstance(content, str) and len(content) > 100:
            msg["content"] = "[cleared]"


def _context_collapse(messages: list) -> None:
    """第2层：无需 LLM 调用即可折叠旧消息中的长文本块。

    保留大文本的头部 + 尾部，折叠中间部分。
    零 API 成本 — 纯字符串操作。

    Args:
        messages: 消息列表（原地修改）。
    """
    if len(messages) <= COLLAPSE_PRESERVE_RECENT + 1:
        return
    for msg in messages[1:-COLLAPSE_PRESERVE_RECENT]:
        content = msg.get("content")
        if not isinstance(content, str) or len(content) <= COLLAPSE_TEXT_MIN:
            continue
        if content == "[cleared]":
            continue
        head = content[:COLLAPSE_HEAD]
        tail = content[-COLLAPSE_TAIL:]
        trimmed = len(content) - COLLAPSE_HEAD - COLLAPSE_TAIL
        msg["content"] = f"{head}\n\n...[{trimmed} chars collapsed]...\n\n{tail}"


def _fix_tool_pairs(messages: list) -> None:
    """修复压缩后孤立的 tool_call / tool_result 配对。

    两种修复：
      1. 移除匹配的 tool_call 已被压缩掉的工具结果。
      2. 为结果已被压缩掉的 tool_call 插入存根结果。

    Args:
        messages: 消息列表（原地修改）。
    """
    # 收集所有来自 assistant 消息的 tool_call ID
    call_ids: set[str] = set()
    for msg in messages:
        if msg.get("role") == "assistant":
            for tc in msg.get("tool_calls", []):
                tc_id = tc.get("id", "")
                if tc_id:
                    call_ids.add(tc_id)

    # 移除孤立的工具结果
    i = 0
    while i < len(messages):
        msg = messages[i]
        if msg.get("role") == "tool" and msg.get("tool_call_id") not in call_ids:
            messages.pop(i)
        else:
            i += 1

    # 收集已有的结果 ID
    result_ids: set[str] = set()
    for msg in messages:
        if msg.get("role") == "tool":
            tcid = msg.get("tool_call_id", "")
            if tcid:
                result_ids.add(tcid)

    # 为孤立的 tool_call 插入存根结果
    inserts: list[tuple[int, dict]] = []
    for idx, msg in enumerate(messages):
        if msg.get("role") != "assistant":
            continue
        for tc in msg.get("tool_calls", []):
            tc_id = tc.get("id", "")
            if tc_id and tc_id not in result_ids:
                stub = {
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "name": tc.get("function", {}).get("name", "unknown"),
                    "content": "[Result from earlier context — see summary above]",
                }
                inserts.append((idx + 1, stub))
                result_ids.add(tc_id)

    for pos, stub in reversed(inserts):
        messages.insert(pos, stub)


# -- 结构化摘要模板 ----------------------------------------------------------

_STRUCTURED_SUMMARY_PROMPT = """\
Summarize this conversation for handoff to a fresh context window.
This summary is the ONLY context available — omitted information is lost.

Use EXACTLY this structure:

## Goal
What the user is trying to accomplish.

## Constraints & Preferences
User-stated requirements: risk tolerance, strategy parameters, asset preferences.

## Progress
### Done
- Completed steps with key results and specific numbers.
### In Progress
- Current work when compression triggered.

## Key Decisions
Choices made and rationale.

## Resolved Questions
Questions already answered — do NOT re-answer these.

## Pending User Asks
Unfinished requests still needing action.

## Relevant Files
File paths, run_dir, signal engines, artifact locations.

## Remaining Work
What still needs to be done (background reference, NOT active instructions).

## Critical Context
Specific numbers, parameters, error messages, configuration values.

## Tools & Patterns
Which tools worked, what failed, effective approaches.

IMPORTANT: This is a handoff — background reference, NOT active instructions.
Preserve ALL specific numbers, file paths, and parameter values.
{focus_section}
Conversation to summarize:
"""

_FOCUS_SECTION = """
FOCUS TOPIC: {topic}
Allocate 60-70% of the summary budget to content related to this topic.
Aggressively compress unrelated content to make room.
"""

_ITERATIVE_UPDATE_PROMPT = """\
Update the existing summary with new conversation turns.

PREVIOUS SUMMARY:
{previous_summary}

NEW TURNS TO INCORPORATE:
{new_turns}

Rules:
- PRESERVE all existing information from the previous summary.
- ADD new progress, decisions, and findings.
- Move "In Progress" items to "Done" when completed.
- Move answered questions to "Resolved Questions".
- Keep the same section structure.
- Do NOT drop any critical context from the previous summary.
{focus_section}"""


def _is_tool_success(result: str) -> bool:
    """如果工具结果看起来不像错误响应，则返回 True。"""
    try:
        data = json.loads(result)
        if isinstance(data, dict) and data.get("status") == "error":
            return False
    except (json.JSONDecodeError, TypeError):
        pass
    return True


def _normalize_tool_run_dir(args: dict[str, Any], memory_run_dir: str | None) -> dict[str, Any]:
    """尽可能将工具参数中的 ``run_dir`` 规范化为绝对路径。

    如果模型提供了相对 ``run_dir``（例如 ``"."`` 或
    ``"risk_parity_run"``），则根据当前活动的运行目录进行解析。
    """
    normalized = dict(args)
    if not memory_run_dir:
        return normalized

    if "run_dir" not in normalized:
        normalized["run_dir"] = memory_run_dir
        return normalized

    run_dir_value = str(normalized["run_dir"]).strip()
    if not run_dir_value:
        normalized["run_dir"] = memory_run_dir
        return normalized

    candidate = Path(run_dir_value)
    if not candidate.is_absolute():
        normalized["run_dir"] = str((Path(memory_run_dir) / candidate).resolve())
    return normalized


class AgentLoop:
    """ReAct Agent 核心循环。

    Attributes:
        registry: 工具注册表。
        llm: ChatLLM 客户端。
        memory: 工作区内存。
        max_iterations: 最大迭代次数。
    """

    def __init__(
        self,
        registry: ToolRegistry,
        llm: ChatLLM,
        memory: Optional[WorkspaceMemory] = None,
        event_callback: Optional[Callable[[str, Dict[str, Any]], None]] = None,
        max_iterations: int = 50,
        persistent_memory: Optional[Any] = None,
    ) -> None:
        """初始化 AgentLoop。

        Args:
            registry: 工具注册表。
            llm: ChatLLM 客户端。
            memory: 工作区内存（如未提供则新建）。
            event_callback: 事件回调 (event_type, data)。
            max_iterations: 最大循环迭代次数。
            persistent_memory: 用于跨会话记忆的 PersistentMemory。
        """
        self.registry = registry
        self.llm = llm
        self.memory = memory or WorkspaceMemory()
        self._event_callback = event_callback
        self.max_iterations = max_iterations
        self._called_ok: set[str] = set()
        self._cancelled: bool = False
        self._previous_summary: str = ""
        self._persistent_memory = persistent_memory

    def cancel(self) -> None:
        """取消当前循环。

        主循环将在下一次迭代检查时退出。
        """
        self._cancelled = True

    def run(self, user_message: str, history: Optional[List[Dict[str, Any]]] = None, session_id: str = "") -> Dict[str, Any]:
        """同步运行 ReAct 循环。

        Args:
            user_message: 用户消息。
            history: 之前的对话消息。
            session_id: 会话 ID。

        Returns:
            执行结果字典。
        """
        # 重置每次运行的状态（可安全在多次 run() 调用间复用）
        self._cancelled = False
        self._called_ok = set()
        self._previous_summary = ""

        state_store = RunStateStore()
        RUNS_DIR.mkdir(parents=True, exist_ok=True)

        if self.memory.run_dir and Path(self.memory.run_dir).exists():
            run_dir = Path(self.memory.run_dir)
        else:
            run_dir = state_store.create_run_dir(RUNS_DIR)
            self.memory.run_dir = str(run_dir)

        state_store.save_request(run_dir, user_message, {"session_id": session_id})

        context = ContextBuilder(self.registry, self.memory,
                                  persistent_memory=self._persistent_memory)
        goal_context, active_goal_id = get_current_goal_context(session_id) if session_id else ("", None)
        llm_user_message = user_message
        if goal_context:
            llm_user_message = (
                f"{goal_context}\n\n"
                f"<user-message>\n{user_message}\n</user-message>"
            )
        goal_store = None
        goal_turn_accounted = False
        messages = context.build_messages(llm_user_message, history)
        react_trace: List[Dict[str, Any]] = []

        trace = TraceWriter(run_dir)
        trace.write({"type": "start", "prompt": user_message[:500]})

        iteration = 0
        final_content = ""
        goal_continuations = 0
        goal_last_progress: tuple[int, int] | None = None
        wrap_up_at = max(1, int(self.max_iterations * 0.8))

        try:
            while iteration < self.max_iterations:
                if self._cancelled:
                    trace.write({"type": "cancelled", "iter": iteration})
                    logger.info("AgentLoop cancelled by user")
                    break

                iteration += 1

                # 注入后台任务通知
                bg = get_background_manager()
                notifs = bg.drain_notifications()
                if notifs:
                    notif_text = "\n".join(f"[bg:{n['task_id']}] {n['status']}: {n['result']}" for n in notifs)
                    messages.append({"role": "user", "content": f"<background-results>\n{notif_text}\n</background-results>"})
                    messages.append({"role": "assistant", "content": "Noted background results."})

                # 第1层：microcompact（每次迭代）
                _microcompact(messages)

                # 第2层：上下文折叠（折叠长文本，零 API 成本）
                tokens = estimate_tokens(messages)
                if tokens > COLLAPSE_THRESHOLD:
                    _context_collapse(messages)
                    tokens = estimate_tokens(messages)

                # 第3层：auto_compact（超过 token 阈值）
                if tokens > TOKEN_THRESHOLD:
                    logger.info(f"Auto compact triggered: {tokens} tokens > {TOKEN_THRESHOLD}")
                    self._auto_compact(messages, run_dir, trace)

                logger.info(f"ReAct iteration {iteration}/{self.max_iterations}")

                # 在接近迭代上限时注入收尾提示。
                # 跳过第一次迭代（预算极小）和最后一次迭代
                # （强制纯文本路径已保证在那里会有回答），
                # 以免提示取代活跃目标上下文成为最新的用户消息。
                if iteration == wrap_up_at and 1 < iteration < self.max_iterations:
                    remaining = self.max_iterations - iteration
                    messages.append({
                        "role": "user",
                        "content": (
                            f"[SYSTEM] You have {remaining} iterations remaining out of "
                            f"{self.max_iterations}. Please wrap up your work. "
                            "Stop calling tools and provide your final answer as plain text. "
                            "If you have partial results, summarize what you have so far."
                        ),
                    })

                # 流式输出 + 收集思考文本
                thinking_chunks: List[str] = []

                def _on_text_chunk(delta: str) -> None:
                    thinking_chunks.append(delta)
                    self._emit("text_delta", {"delta": delta, "iter": iteration})

                # 在最后一次迭代时，移除工具定义以强制文本输出
                is_last_iteration = (iteration == self.max_iterations)
                tool_defs = None if is_last_iteration else self.registry.get_definitions()
                if is_last_iteration:
                    trace.write({"type": "forced_text_only", "iter": iteration})

                response = self.llm.stream_chat(
                    messages,
                    tools=tool_defs,
                    on_text_chunk=_on_text_chunk,
                )
                usage = getattr(response, "usage_metadata", None) or {}
                if usage:
                    self._emit(
                        "llm_usage",
                        {
                            "input_tokens": int(usage.get("input_tokens") or 0),
                            "output_tokens": int(usage.get("output_tokens") or 0),
                            "total_tokens": int(usage.get("total_tokens") or 0),
                            "iter": iteration,
                        },
                    )
                if active_goal_id and session_id:
                    token_delta = int(usage.get("total_tokens") or 0) if usage else 0
                    turn_delta = 0 if goal_turn_accounted else 1
                    if token_delta or turn_delta:
                        try:
                            if goal_store is None:
                                from src.goal import GoalStore

                                goal_store = GoalStore()
                            goal_store.account_usage(
                                session_id=session_id,
                                goal_id=active_goal_id,
                                expected_goal_id=active_goal_id,
                                token_delta=token_delta,
                                turn_delta=turn_delta,
                            )
                            goal_turn_accounted = True
                            snapshot = goal_store.get_goal_snapshot(active_goal_id)
                            if snapshot is not None:
                                self._emit(
                                    "goal.updated",
                                    {"goal": snapshot["goal"], "snapshot": snapshot},
                                )
                        except Exception as exc:  # noqa: BLE001
                            logger.debug("Goal usage accounting skipped: %s", exc)

                thinking_text = "".join(thinking_chunks)
                if thinking_text:
                    trace.write({"type": "thinking", "iter": iteration, "content": thinking_text[:2000]})
                    self._emit("thinking_done", {"iter": iteration, "content": thinking_text[:500]})

                if not response.has_tool_calls:
                    final_content = response.content or ""
                    should_continue_goal = False
                    continuation_snapshot = None
                    if active_goal_id and session_id and GOAL_MAX_CONTINUATIONS > 0:
                        try:
                            if goal_store is None:
                                from src.goal import GoalStore

                                goal_store = GoalStore()
                            continuation_snapshot = goal_store.get_goal_snapshot(active_goal_id)
                            should_continue_goal = bool(
                                continuation_snapshot
                                and goal_needs_continuation(continuation_snapshot)
                            )
                        except Exception as exc:  # noqa: BLE001
                            logger.debug("Goal continuation check skipped: %s", exc)

                    if should_continue_goal and continuation_snapshot is not None:
                        current_progress = goal_progress_tuple(continuation_snapshot)
                        no_new_progress = (
                            goal_last_progress is not None
                            and current_progress <= goal_last_progress
                        )
                        if goal_continuations >= GOAL_MAX_CONTINUATIONS or (
                            no_new_progress and goal_continuations > 0
                        ):
                            trace.write(
                                {
                                    "type": "goal_continuation_suppressed",
                                    "iter": iteration,
                                    "goal_id": active_goal_id,
                                    "progress": current_progress,
                                    "continuations": goal_continuations,
                                }
                            )
                        else:
                            trace.write(
                                {
                                    "type": "goal_intermediate_answer",
                                    "iter": iteration,
                                    "goal_id": active_goal_id,
                                    "content": final_content[:2000],
                                    "progress": current_progress,
                                }
                            )
                            react_trace.append(
                                {"type": "goal_intermediate_answer", "content": final_content[:500]}
                            )
                            messages.append({"role": "assistant", "content": final_content})
                            messages.append(
                                {
                                    "role": "user",
                                    "content": format_goal_continuation_prompt(
                                        continuation_snapshot,
                                        previous_answer=final_content,
                                    ),
                                }
                            )
                            goal_last_progress = current_progress
                            goal_continuations += 1
                            continue

                    trace.write({"type": "answer", "iter": iteration, "content": final_content[:2000]})
                    react_trace.append({"type": "answer", "content": final_content[:500]})
                    break

                messages.append(
                    context.format_assistant_tool_calls(
                        response.tool_calls,
                        content=response.content,
                        reasoning_content=response.reasoning_content or thinking_text or None,
                    )
                )

                # 使用读写批处理执行工具
                compact_requested, focus_topic = self._process_tool_calls(
                    response.tool_calls, context, messages, trace, react_trace, iteration,
                )

                # 第3层：所有工具执行完毕后压缩
                if compact_requested:
                    logger.info("Manual compact triggered by model")
                    self._auto_compact(messages, run_dir, trace, focus_topic=focus_topic)

        except Exception as exc:
            logger.exception(f"AgentLoop error: {exc}")
            trace.write({"type": "end", "status": "error", "reason": str(exc), "iterations": iteration})
            trace.close()
            state_store.mark_failure(run_dir, str(exc))
            return {
                "status": "failed",
                "reason": str(exc),
                "run_dir": str(run_dir),
                "run_id": run_dir.name,
                "content": "",
                "react_trace": react_trace,
            }

        # 确定最终状态。原因也会传递到返回的字典中，
        # 以便 SessionService 可以显示有意义的 UI 消息，
        # 而不是"执行失败：未知"（issue #114）。
        final_reason: str | None = None
        if self._cancelled:
            final_reason = "cancelled by user"
            state_store.mark_failure(run_dir, final_reason)
            final_status = "cancelled"
        elif (run_dir / "artifacts" / "metrics.csv").exists() or final_content:
            state_store.mark_success(run_dir)
            final_status = "success"
        else:
            final_reason = (
                f"reached max iterations ({self.max_iterations}) without final answer"
            )
            state_store.mark_failure(run_dir, final_reason)
            final_status = "failed"

        end_event: dict[str, Any] = {
            "type": "end",
            "status": final_status,
            "iterations": iteration,
        }
        if final_reason is not None:
            end_event["reason"] = final_reason
        trace.write(end_event)
        trace.close()

        result: dict[str, Any] = {
            "status": final_status,
            "run_dir": str(run_dir),
            "run_id": run_dir.name,
            "content": final_content,
            "react_trace": react_trace,
            "iterations": iteration,
            "max_iterations": self.max_iterations,
        }
        if final_reason is not None:
            result["reason"] = final_reason
        return result

    # -- 读写批处理的工具执行 ----------------------------------------------------

    def _process_tool_calls(
        self,
        tool_calls: list,
        context: ContextBuilder,
        messages: list,
        trace: TraceWriter,
        react_trace: list,
        iteration: int,
    ) -> tuple[bool, str]:
        """预处理工具调用：处理 compact、过滤重复、批量执行。

        Args:
            tool_calls: LLM 响应中的原始工具调用。
            context: 用于格式化消息的 ContextBuilder。
            messages: 对话消息（原地追加）。
            trace: TraceWriter。
            react_trace: React 追踪列表。
            iteration: 当前迭代编号。

        Returns:
            元组 (compact_requested, focus_topic)。
        """
        compact_requested = False
        focus_topic = ""
        to_execute = []

        for tc in tool_calls:
            # 第4层：compact 工具 — 标记后延迟执行
            if tc.name == "compact":
                compact_requested = True
                focus_topic = tc.arguments.get("focus_topic", "")
                messages.append(context.format_tool_result(tc.id, "compact", '{"status":"ok","message":"Compressing..."}'))
                trace.write({"type": "compact_requested", "iter": iteration})
                continue

            tool_def = self.registry.get(tc.name)
            is_repeatable = tool_def.repeatable if tool_def else False
            if tc.name in self._called_ok and not is_repeatable:
                logger.warning(f"Blocked duplicate call: {tc.name} (already succeeded)")
                skip_msg = json.dumps({"skipped": True, "reason": f"{tc.name} already completed successfully. Use the previous result."})
                messages.append(context.format_tool_result(tc.id, tc.name, skip_msg))
                trace.write({"type": "tool_skipped", "iter": iteration, "tool": tc.name})
                react_trace.append({"type": "tool_skipped", "tool": tc.name})
                continue

            to_execute.append(tc)

        if not to_execute:
            return compact_requested, focus_topic

        # 批量执行：连续只读 → 并行，写入 → 串行
        if len(to_execute) == 1:
            self._execute_single(to_execute[0], context, messages, trace, react_trace, iteration)
        else:
            self._batch_execute(to_execute, context, messages, trace, react_trace, iteration)

        return compact_requested, focus_topic

    def _batch_execute(
        self,
        tool_calls: list,
        context: ContextBuilder,
        messages: list,
        trace: TraceWriter,
        react_trace: list,
        iteration: int,
    ) -> None:
        """使用读写批处理执行工具。

        连续的只读工具通过 ThreadPoolExecutor 并行运行。
        写入工具在只读批次之间串行运行。

        Args:
            tool_calls: 要执行的工具调用。
            context: ContextBuilder。
            messages: 对话消息。
            trace: TraceWriter。
            react_trace: React 追踪列表。
            iteration: 当前迭代。
        """
        # 分批：连续只读 → 并行，写入 → 串行
        batches: list[tuple[str, list]] = []
        current_ro: list = []

        for tc in tool_calls:
            tool_def = self.registry.get(tc.name)
            if tool_def and tool_def.is_readonly:
                current_ro.append(tc)
            else:
                if current_ro:
                    batches.append(("parallel", current_ro))
                    current_ro = []
                batches.append(("serial", [tc]))
        if current_ro:
            batches.append(("parallel", current_ro))

        for mode, batch in batches:
            if mode == "parallel" and len(batch) > 1:
                self._execute_parallel(batch, context, messages, trace, react_trace, iteration)
            else:
                for tc in batch:
                    self._execute_single(tc, context, messages, trace, react_trace, iteration)

    def _execute_parallel(
        self,
        tool_calls: list,
        context: ContextBuilder,
        messages: list,
        trace: TraceWriter,
        react_trace: list,
        iteration: int,
    ) -> None:
        """使用线程并行执行只读工具。

        Args:
            tool_calls: 要并行执行的只读工具调用。
            context: ContextBuilder。
            messages: 对话消息。
            trace: TraceWriter。
            react_trace: React 追踪列表。
            iteration: 当前迭代。
        """
        # 准备参数 + 发射事件
        runnable: list[tuple] = []
        for tc in tool_calls:
            args = _normalize_tool_run_dir(tc.arguments, self.memory.run_dir)
            self._emit("tool_call", {"tool": tc.name, "arguments": {k: str(v)[:200] for k, v in args.items()}, "iter": iteration})
            trace.write({"type": "tool_call", "iter": iteration, "tool": tc.name, "args": {k: str(v)[:200] for k, v in args.items()}})
            runnable.append((tc, args))

        # 并行执行 — 每个工作线程拥有自己的心跳 + 进度发射器。
        def _run(tc_args: tuple) -> tuple:
            tc, args = tc_args
            result, elapsed_ms = self._invoke_tool(tc.name, args)
            return tc, result, elapsed_ms

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(runnable), 8)) as pool:
            futures = [pool.submit(_run, item) for item in runnable]
            results = []
            for i, f in enumerate(futures):
                try:
                    results.append(f.result())
                except Exception as exc:
                    tc = runnable[i][0]
                    results.append((tc, json.dumps({"status": "error", "error": str(exc)}), 0))

        # 按顺序处理结果
        for tc, result, elapsed_ms in results:
            self._finalize_tool_result(tc, result, elapsed_ms, context, messages, trace, react_trace, iteration)

    def _execute_single(
        self,
        tc: Any,
        context: ContextBuilder,
        messages: list,
        trace: TraceWriter,
        react_trace: list,
        iteration: int,
    ) -> None:
        """执行单个工具调用。

        Args:
            tc: 工具调用对象。
            context: ContextBuilder。
            messages: 对话消息。
            trace: TraceWriter。
            react_trace: React 追踪列表。
            iteration: 当前迭代。
        """
        args = _normalize_tool_run_dir(tc.arguments, self.memory.run_dir)

        self._emit("tool_call", {"tool": tc.name, "arguments": {k: str(v)[:200] for k, v in args.items()}, "iter": iteration})
        trace.write({"type": "tool_call", "iter": iteration, "tool": tc.name, "args": {k: str(v)[:200] for k, v in args.items()}})
        logger.info(f"Tool call: {tc.name}({list(args.keys())})")

        result, elapsed_ms = self._invoke_tool(tc.name, args)

        self._finalize_tool_result(tc, result, elapsed_ms, context, messages, trace, react_trace, iteration)

    def _invoke_tool(self, tool_name: str, args: Dict[str, Any]) -> tuple[str, int]:
        """执行工具，带心跳 + 结构化进度发射。

        安装线程局部进度发射器，使工具可以调用
        ``emit_progress()`` 而无需接收回调参数，并运行
        后台心跳定时器，每隔 ``HEARTBEAT_INTERVAL_S``
        秒触发一次。两个事件流都通过 ``self._emit``
        转发，因此会进入与普通工具事件相同的
        SSE 总线和 CLI 仪表板。

        Args:
            tool_name: 要执行的工具名称。
            args: 工具参数字典。

        Returns:
            元组 (result_str, elapsed_ms)。
        """
        def _on_progress(event: ProgressEvent) -> None:
            payload = event.to_dict()
            payload["tool"] = tool_name
            self._emit("tool_progress", payload)

        def _on_heartbeat(payload: Dict[str, Any]) -> None:
            self._emit("tool_heartbeat", payload)

        _set_emitter(_on_progress)
        t0 = _time.perf_counter()
        try:
            with HeartbeatTimer(
                tool_name=tool_name,
                interval=HEARTBEAT_INTERVAL_S,
                emit=_on_heartbeat,
            ):
                result = self.registry.execute(tool_name, args)
        finally:
            _set_emitter(None)
        elapsed_ms = int((_time.perf_counter() - t0) * 1000)
        return result, elapsed_ms

    def _finalize_tool_result(
        self,
        tc: Any,
        result: str,
        elapsed_ms: int,
        context: ContextBuilder,
        messages: list,
        trace: TraceWriter,
        react_trace: list,
        iteration: int,
    ) -> None:
        """记录工具结果：更新内存、追加消息、写入追踪、发射事件。

        Args:
            tc: 工具调用对象。
            result: 原始工具结果字符串。
            elapsed_ms: 执行时间（毫秒）。
            context: ContextBuilder。
            messages: 对话消息。
            trace: TraceWriter。
            react_trace: React 追踪列表。
            iteration: 当前迭代。
        """
        self._update_memory(tc.name)

        success = _is_tool_success(result)
        if success:
            self._called_ok.add(tc.name)

        status = "ok" if success else "error"
        truncated = result[:TOOL_RESULT_LIMIT]
        messages.append(context.format_tool_result(tc.id, tc.name, truncated))

        trace.write({"type": "tool_result", "iter": iteration, "tool": tc.name, "status": status, "elapsed_ms": elapsed_ms, "preview": result[:200]})
        react_trace.append({"type": "tool_call", "tool": tc.name, "result_preview": result[:200]})
        self._emit("tool_result", {"tool": tc.name, "status": status, "elapsed_ms": elapsed_ms, "preview": result[:200]})

    # -- 上下文压缩 -------------------------------------------------------------

    def _auto_compact(self, messages: list, run_dir: Path, trace: TraceWriter,
                      focus_topic: str = "") -> None:
        """第3/4/5层：带 token 预算尾部保护的结构化 LLM 摘要。

        相比原始版本的升级：
          - Token 预算尾部：保留约 20K token 的近期消息（而非固定数量）。
          - 结构化摘要模板：保留目标、进度、决策、文件等。
          - 迭代更新：第N次压缩更新前一次摘要，零信息衰减。
          - 工具配对修复：压缩后修复孤立的 tool_call/tool_result。
          - 聚焦主题：可选地在摘要中优先处理特定主题。

        Args:
            messages: 消息列表（原地替换）。
            run_dir: 运行目录。
            trace: TraceWriter。
            focus_topic: 可选的在摘要中优先处理的主题。
        """
        # 压缩前保存完整转录
        transcript_path = run_dir / f"transcript_{int(_time.time())}.jsonl"
        with open(transcript_path, "w", encoding="utf-8") as f:
            for msg in messages:
                f.write(json.dumps(msg, default=str, ensure_ascii=False) + "\n")

        system_msg = messages[0]
        body = messages[1:]

        # Token 预算尾部：从后向前遍历以确定要保留多少条近期消息
        accumulated = 0
        cut_idx = len(body)
        for i in range(len(body) - 1, -1, -1):
            content = body[i].get("content", "")
            msg_tokens = (len(str(content)) // 4) + 10
            if accumulated + msg_tokens > TAIL_TOKEN_BUDGET:
                cut_idx = i + 1
                break
            accumulated += msg_tokens
            cut_idx = i

        # 不要在 tool_call/tool_result 配对中间分割
        while 0 < cut_idx < len(body) and body[cut_idx].get("role") == "tool":
            cut_idx += 1

        head = body[:cut_idx]
        tail = body[cut_idx:]

        if not head:
            # 所有消息体都在尾部预算内 — 强制分割以避免无限循环
            if len(body) > 2:
                cut_idx = max(1, len(body) // 2)
                head = body[:cut_idx]
                tail = body[cut_idx:]
            else:
                logger.warning("Auto compact: nothing to compress (body too small)")
                return

        # 构建聚焦主题部分
        focus_section = _FOCUS_SECTION.format(topic=focus_topic) if focus_topic else ""

        # 构建摘要提示（结构化模板或迭代更新）
        conv_text = json.dumps(head, default=str, ensure_ascii=False)[:80000]

        if self._previous_summary:
            prompt = _ITERATIVE_UPDATE_PROMPT.format(
                previous_summary=self._previous_summary,
                new_turns=conv_text,
                focus_section=focus_section,
            )
        else:
            prompt = _STRUCTURED_SUMMARY_PROMPT.format(focus_section=focus_section) + conv_text

        summary_resp = self.llm.chat([{"role": "user", "content": prompt}])
        summary = summary_resp.content or ""
        self._previous_summary = summary

        tokens_before = estimate_tokens(messages)
        trace.write({"type": "compact", "tokens_before": tokens_before, "summary": summary[:500],
                      "focus_topic": focus_topic or "(none)"})
        self._emit("compact", {"tokens_before": tokens_before, "summary": summary[:200]})

        # 重建：系统消息 + 摘要 + 确认 + 保留的尾部
        state_summary = self.memory.to_summary()
        compressed = f"[Conversation compressed — handoff summary. Transcript: {transcript_path}]\n\n{summary}"
        if state_summary and state_summary != "(empty state)":
            compressed += f"\n\nCurrent agent state:\n{state_summary}"

        messages.clear()
        messages.append(system_msg)
        messages.append({"role": "user", "content": compressed})
        messages.append({"role": "assistant", "content": "Understood. Continuing from the summary."})
        messages.extend(tail)

        # 修复重建后消息列表中孤立的工具配对
        _fix_tool_pairs(messages)

    def _emit(self, event_type: str, data: Dict[str, Any]) -> None:
        """通过回调发射事件。"""
        if self._event_callback:
            try:
                self._event_callback(event_type, data)
            except Exception:
                pass

    def _update_memory(self, tool_name: str) -> None:
        """工具执行后更新工作区内存计数器。"""
        self.memory.increment(tool_name)
