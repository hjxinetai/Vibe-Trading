"""Swarm DAG 编排运行时。

核心编排器：按拓扑层调度工作器，层内并行、层间串行。执行在后台守护线程中
运行，支持取消和事件回调。
"""

from __future__ import annotations

import logging
import os
import threading
from concurrent.futures import (
    Future,
    ThreadPoolExecutor,
    TimeoutError as FuturesTimeoutError,
    as_completed,
)
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from src.config.schema import AgentConfig
from src.swarm import grounding
from src.swarm.models import (
    RunStatus,
    SwarmAgentSpec,
    SwarmEvent,
    SwarmRun,
    SwarmTask,
    TaskStatus,
    WorkerResult,
)
from src.swarm.presets import build_run_from_preset
from src.swarm.store import SwarmStore
from src.swarm.task_store import (
    TaskStore,
    resolve_dependencies,
    topological_layers,
    validate_dag,
)
from src.tools.redaction import redact_internal_paths
from src.swarm.worker import run_worker

logger = logging.getLogger(__name__)


class SwarmRuntime:
    """Swarm DAG 编排引擎。

    管理 swarm 运行的完整生命周期：创建、调度、执行和取消。
    每次运行在独立的后台守护线程中执行；层内任务通过
    ThreadPoolExecutor 并行运行。

    Attributes:
        _store: SwarmStore 持久化层。
        _max_workers: ThreadPoolExecutor 中的最大并发工作器数。
    """

    def __init__(
        self,
        store: SwarmStore,
        max_workers: int = 4,
        agent_config: AgentConfig | None = None,
    ) -> None:
        """初始化 SwarmRuntime。

        Args:
            store: 用于运行持久化的 SwarmStore 实例。
            max_workers: 最大并发工作线程数。
            agent_config: 可选的已解析代理配置，携带远程 MCP 服务器定义。
                启动时/操作者信任的；绝不来自 swarm 调用者。转发给每次
                运行的每个工作器，使工作器能组装包含远程 MCP 工具的
                注册表。``None``（默认值）逐字节保留当前的仅本地工具行为。
        """
        self._store = store
        self._max_workers = max_workers
        self._agent_config = agent_config
        self._cancel_events: dict[str, threading.Event] = {}
        self._live_callbacks: dict[str, Callable] = {}
        self._lock = threading.Lock()

    def start_run(
        self,
        preset_name: str,
        user_vars: dict[str, str],
        live_callback: Callable | None = None,
        include_shell_tools: bool = False,
    ) -> SwarmRun:
        """启动 swarm 运行。立即返回，执行在后台进行。

        Args:
            preset_name: 要执行的 YAML 预设名称。
            user_vars: 用户提供的提示模板变量。
            live_callback: 可选的实时事件回调。
            include_shell_tools: 工作器是否可以注册 shell 工具。

        Returns:
            创建的 SwarmRun 实例（初始状态为 pending）。

        Raises:
            FileNotFoundError: 如果预设不存在。
            ValueError: 如果 DAG 验证失败。
        """
        # 清理之前运行但其宿主进程在未完成的情况下终止的运行。
        # 阈值根据代理超时 + 心跳间隔按运行计算（参见
        # SwarmStore.compute_stale_threshold），因此合法的慢速
        # 长时间运行任务不会被终止。
        try:
            reaped = self._store.reap_stale_running_runs()
            if reaped:
                logger.info("Reaped %d stale swarm run(s): %s", len(reaped), reaped)
        except Exception:
            logger.warning("Stale-run reaper failed", exc_info=True)

        run = build_run_from_preset(preset_name, user_vars)
        validate_dag(run.tasks)

        # 捕获运行启动时的提供商/模型，使序列化的 run.json 包含
        # 足够的上下文用于成本审计和事后调试。直接从提供商层使用
        # 的相同环境变量读取（src/providers/llm.py:136,195）——这样
        # 通过 os.environ 应用的覆盖仍然会显示。逐代理覆盖仍然
        # 在 SwarmAgentSpec.model_name 上可见。
        run.provider = (os.getenv("LANGCHAIN_PROVIDER") or "").strip().lower() or None
        run.model = (os.getenv("LANGCHAIN_MODEL_NAME") or "").strip() or None

        self._store.create_run(run)

        cancel_event = threading.Event()
        with self._lock:
            self._cancel_events[run.id] = cancel_event
            if live_callback is not None:
                self._live_callbacks[run.id] = live_callback

        thread = threading.Thread(
            target=self._execute_run,
            args=(run, cancel_event, include_shell_tools),
            name=f"swarm-{run.id}",
            daemon=True,
        )
        thread.start()

        return run

    def cancel_run(self, run_id: str) -> bool:
        """向运行中的 swarm 发送取消信号。

        Args:
            run_id: 要取消的运行 ID。

        Returns:
            如果发送了取消信号返回 True，运行未找到返回 False。
        """
        with self._lock:
            cancel_event = self._cancel_events.get(run_id)
        if cancel_event is None:
            return False
        cancel_event.set()
        return True

    def _emit_event(self, run_id: str, event: SwarmEvent) -> None:
        """持久化事件并转发到已注册的实时回调。

        Args:
            run_id: 运行标识符。
            event: 要持久化的事件。
        """
        try:
            self._store.append_event(run_id, event)
        except Exception:
            logger.warning("Failed to persist event for run %s", run_id, exc_info=True)
        with self._lock:
            cb = self._live_callbacks.get(run_id)
        if cb is not None:
            try:
                cb(event)
            except Exception:
                logger.warning("Live callback failed for run %s", run_id, exc_info=True)

    def _make_event(
        self,
        event_type: str,
        agent_id: str | None = None,
        task_id: str | None = None,
        data: dict | None = None,
    ) -> SwarmEvent:
        """创建带当前时间戳的 SwarmEvent。

        Args:
            event_type: 事件类型字符串。
            agent_id: 可选的代理标识符。
            task_id: 可选的任务标识符。
            data: 可选的附加数据。

        Returns:
            SwarmEvent 实例。
        """
        return SwarmEvent(
            type=event_type,
            agent_id=agent_id,
            task_id=task_id,
            data=data or {},
            timestamp=datetime.now(timezone.utc).isoformat(),
        )

    def _execute_run(
        self,
        run: SwarmRun,
        cancel_event: threading.Event,
        include_shell_tools: bool = False,
    ) -> None:
        """核心编排循环（在后台线程中运行）。

        步骤：
            1. 更新运行状态为 running
            2. 初始化 TaskStore，保存所有任务
            3. 计算拓扑层
            4. 对每一层：
               a. 检查取消
               b. 提交所有任务到 ThreadPoolExecutor
               c. 收集结果，解析依赖，更新存储
            5. 更新运行状态为 completed/failed

        Args:
            run: 要执行的 SwarmRun。
            cancel_event: 用于取消信号的线程事件。
            include_shell_tools: 工作器是否可以注册 shell 工具。
        """
        run_id = run.id
        run_dir = self._store.run_dir(run_id)

        # 标记为运行中
        run.status = RunStatus.running
        self._store.update_run(run)
        self._emit_event(run_id, self._make_event("run_started"))

        self._prefetch_grounding_data(run)

        # 初始化任务存储
        task_store = TaskStore(run_dir)
        for task in run.tasks:
            task_store.save_task(task)

        # 构建代理查找表
        agent_map: dict[str, SwarmAgentSpec] = {a.id: a for a in run.agents}

        # 一次性渲染基础数据块并传递给此运行的每个工作器。
        # 当未检测到符号时该块为空，工作器不会看到额外部分。
        grounding_block = grounding.format_grounding_block(run.grounding_data or {})

        # 计算执行层
        layers = topological_layers(run.tasks)
        task_summaries: dict[str, str] = {}
        all_succeeded = True

        try:
            for layer_idx, layer_task_ids in enumerate(layers):
                # 在层间检查取消
                if cancel_event.is_set():
                    logger.info("Run %s cancelled at layer %d", run_id, layer_idx)
                    self._cancel_remaining_tasks(task_store, layer_task_ids, run.tasks)
                    all_succeeded = False
                    break

                self._emit_event(
                    run_id,
                    self._make_event(
                        "layer_started",
                        data={"layer": layer_idx, "tasks": layer_task_ids},
                    ),
                )

                # 并行执行本层所有任务
                layer_results = self._execute_layer(
                    run=run,
                    task_store=task_store,
                    agent_map=agent_map,
                    layer_task_ids=layer_task_ids,
                    task_summaries=task_summaries,
                    run_dir=run_dir,
                    cancel_event=cancel_event,
                    include_shell_tools=include_shell_tools,
                    grounding_block=grounding_block,
                )

                # 处理结果
                for tid, result in layer_results.items():
                    # 累加 token 计数到运行总计
                    run.total_input_tokens += result.input_tokens
                    run.total_output_tokens += result.output_tokens

                    if result.status == "completed":
                        task_summaries[tid] = result.summary
                        now_iso = datetime.now(timezone.utc).isoformat()
                        task_store.update_status(
                            tid,
                            TaskStatus.completed,
                            summary=result.summary,
                            completed_at=now_iso,
                            artifacts=result.artifact_paths,
                            worker_iterations=result.iterations,
                        )
                        resolve_dependencies(run_dir / "tasks", tid)
                        self._emit_event(
                            run_id,
                            self._make_event(
                                "task_completed",
                                task_id=tid,
                                data={
                                    "status": result.status,
                                    "iterations": result.iterations,
                                    "input_tokens": result.input_tokens,
                                    "output_tokens": result.output_tokens,
                                },
                            ),
                        )
                    else:
                        all_succeeded = False
                        task_store.update_status(
                            tid,
                            TaskStatus.failed,
                            error=redact_internal_paths(result.error)
                            or f"worker did not complete (status={result.status})",
                            completed_at=datetime.now(timezone.utc).isoformat(),
                            worker_iterations=result.iterations,
                        )
                        self._emit_event(
                            run_id,
                            self._make_event(
                                "task_failed",
                                task_id=tid,
                                data={
                                    "error": redact_internal_paths(result.error),
                                    "input_tokens": result.input_tokens,
                                    "output_tokens": result.output_tokens,
                                },
                            ),
                        )

                # 被失败上游阻塞的任务从未被调度，因此不会出现在
                # layer_results 中——它们已在 _execute_layer 中标记为
                # TaskStatus.blocked 并发射了 task_blocked。在运行级别
                # 状态中计入它们，使运行被标记为 failed 而非静默 completed。
                for tid in layer_task_ids:
                    if tid not in layer_results:
                        all_succeeded = False

                # 在层边界快照 run.json，使 list_runs 和任何直接读取
                # run.json 的客户端能看到最新的任务状态，而无需按任务
                # 的 I/O 刷写。每层一次写入开销很低。
                self._sync_run_tasks_snapshot(run, task_store)

        except Exception as exc:
            logger.error("Run %s failed with exception", run_id, exc_info=True)
            all_succeeded = False
            self._emit_event(
                run_id,
                self._make_event("run_error", data={"error": redact_internal_paths(str(exc))}),
            )

        # 完成运行
        final_status = (
            RunStatus.cancelled if cancel_event.is_set() else RunStatus.completed if all_succeeded else RunStatus.failed
        )
        run.status = final_status
        run.completed_at = datetime.now(timezone.utc).isoformat()

        # 将任务同步回运行模型
        run.tasks = task_store.load_all()

        # 从聚合任务（最后一个任务）设置最终报告（如果可用）
        if task_summaries:
            last_layer = layers[-1] if layers else []
            for tid in last_layer:
                if tid in task_summaries:
                    run.final_report = task_summaries[tid]
                    break

        self._store.update_run(run)
        self._emit_event(run_id, self._make_event("run_completed", data={"status": final_status.value}))

        # 清理取消事件和实时回调
        with self._lock:
            self._cancel_events.pop(run_id, None)
            self._live_callbacks.pop(run_id, None)

    def _sync_run_tasks_snapshot(self, run: SwarmRun, task_store: TaskStore) -> None:
        """在安全时间点将实时 ``tasks/*.json`` 镜像回 ``run.json``。

        仅在层边界调用——而非按任务——以保持 run.json 作为
        ``list_runs`` 和不按请求水合的 CLI/Web 调用者的有用粗粒度
        快照。失败会被记录但绝不致命：按任务文件仍是实时真相来源。
        """
        try:
            run.tasks = task_store.load_all()
            self._store.update_run(run)
        except Exception:
            logger.warning("Layer-boundary run.json sync failed", exc_info=True)

    def _prefetch_grounding_data(self, run: SwarmRun) -> None:
        """获取运行级别的基础数据，不阻塞 ``start_run``。"""
        symbols = grounding.extract_symbols_from_user_vars(run.user_vars)
        if not symbols:
            return

        symbol_limit = grounding.max_grounding_symbols()
        if len(symbols) > symbol_limit:
            logger.warning(
                "grounding: limiting run %s symbols from %d to %d",
                run.id,
                len(symbols),
                symbol_limit,
            )
            symbols = symbols[:symbol_limit]

        # 多符号基础数据获取在慢速加载器上可能需要 30 秒以上。
        # 用心跳包裹，使 events.jsonl 在获取期间获得新条目——
        # 没有这个，过期运行收割器会将一个正在等待 OHLCV API
        # 调用的健康新运行误判为过期。
        from src.agent.progress import HeartbeatTimer

        def _on_grounding_heartbeat(payload: dict) -> None:
            self._emit_event(
                run.id,
                self._make_event(
                    "run_heartbeat",
                    data={**payload, "phase": "grounding"},
                ),
            )

        try:
            interval = float(os.getenv("SWARM_HEARTBEAT_INTERVAL_S", "3.0"))
        except ValueError:
            interval = 3.0

        try:
            with HeartbeatTimer(
                tool_name=f"grounding:{len(symbols)}symbols",
                interval=interval,
                emit=_on_grounding_heartbeat,
            ):
                fetched = grounding.fetch_grounding_data(symbols)
        except Exception:
            logger.warning(
                "grounding: pre-fetch failed for run %s symbols=%s",
                run.id,
                symbols,
                exc_info=True,
            )
            return

        if fetched:
            run.grounding_data = fetched
            self._store.update_run(run)

    def _execute_layer(
        self,
        run: SwarmRun,
        task_store: TaskStore,
        agent_map: dict[str, SwarmAgentSpec],
        layer_task_ids: list[str],
        task_summaries: dict[str, str],
        run_dir: Path,
        cancel_event: threading.Event,
        include_shell_tools: bool = False,
        grounding_block: str = "",
    ) -> dict[str, WorkerResult]:
        """并行执行单层中的所有任务，失败时自动重试。

        每个任务在工作器返回 status="failed" 时最多重试
        agent_spec.max_retries 次。每次重试前发射 "task_retry" 事件。

        Args:
            run: 正在执行的 SwarmRun。
            task_store: 用于任务持久化的 TaskStore。
            agent_map: 以 agent_id 为键的代理规格。
            layer_task_ids: 本层的任务 ID。
            task_summaries: 前层累积的任务摘要。
            run_dir: 运行目录路径。
            cancel_event: 取消事件。
            include_shell_tools: 工作器是否可以注册 shell 工具。
            grounding_block: 预渲染的工作器 "Ground Truth" markdown。

        Returns:
            本层所有任务的 task_id -> WorkerResult 映射。
        """
        results: dict[str, WorkerResult] = {}

        def _event_callback(event: SwarmEvent) -> None:
            self._emit_event(run.id, event)

        # 手动管理执行器生命周期（不使用 `with`），这样 KeyboardInterrupt
        # 和层截止时间不会在 `shutdown(wait=True)` 上阻塞主线程——
        # `wait=False + cancel_futures=True` 让待处理工作丢弃，
        # CLI 立即返回。运行中的工作器自然完成。
        executor = ThreadPoolExecutor(max_workers=self._max_workers)
        futures: dict[Future[WorkerResult], str] = {}
        layer_budget = 0  # 秒——层内每任务最大（重试 × 超时）
        try:
            for tid in layer_task_ids:
                task = task_store.load_task(tid)

                # 依赖感知门控：没有此检查，失败的上游会静默产生
                # 空的 task_summaries 条目（下方上游循环只复制存在的
                # 摘要），下游工作器在没有上游上下文的情况下运行。
                # 对于 portfolio_manager depends_on=["task-risk"] 的
                # investment-committee 预设，失败的 risk_officer 会让 PM
                # 在没有风险输入的情况下产生"决策"——这是安全关键的。
                # 标记为阻塞并跳过调度；同层无共享上游的对等任务不受影响。
                blocked_upstreams: list[tuple[str, str]] = []
                for dep_id in task.depends_on:
                    try:
                        dep_task = task_store.load_task(dep_id)
                    except FileNotFoundError:
                        blocked_upstreams.append((dep_id, "missing"))
                        continue
                    if dep_task.status != TaskStatus.completed:
                        blocked_upstreams.append((dep_id, dep_task.status.value))

                if blocked_upstreams:
                    reason = ", ".join(f"{d}={s}" for d, s in blocked_upstreams)
                    blocked_by_ids = [d for d, _ in blocked_upstreams]
                    task_store.update_status(
                        tid,
                        TaskStatus.blocked,
                        error=f"Blocked: upstream not completed ({reason})",
                        blocked_by=blocked_by_ids,
                        completed_at=datetime.now(timezone.utc).isoformat(),
                    )
                    self._emit_event(
                        run.id,
                        self._make_event(
                            "task_blocked",
                            agent_id=task.agent_id,
                            task_id=tid,
                            data={"blocked_by": blocked_by_ids, "reason": reason},
                        ),
                    )
                    continue

                agent_spec = agent_map.get(task.agent_id)
                if agent_spec is None:
                    results[tid] = WorkerResult(
                        status="failed",
                        summary="",
                        error=f"Agent '{task.agent_id}' not found in preset",
                    )
                    continue

                # 标记任务为 in_progress
                task_store.update_status(
                    tid,
                    TaskStatus.in_progress,
                    started_at=datetime.now(timezone.utc).isoformat(),
                )
                self._emit_event(
                    run.id,
                    self._make_event("task_started", agent_id=agent_spec.id, task_id=tid),
                )

                # 从 input_from 映射构建上游摘要
                upstream: dict[str, str] = {}
                for context_key, source_task_id in task.input_from.items():
                    if source_task_id in task_summaries:
                        upstream[context_key] = task_summaries[source_task_id]

                future = executor.submit(
                    self._run_worker_with_retries,
                    agent_spec=agent_spec,
                    task=task,
                    upstream_summaries=upstream,
                    user_vars=run.user_vars,
                    run_dir=run_dir,
                    event_callback=_event_callback,
                    run_id=run.id,
                    include_shell_tools=include_shell_tools,
                    grounding_block=grounding_block,
                )
                futures[future] = tid
                per_task_budget = agent_spec.timeout_seconds * (agent_spec.max_retries + 1)
                layer_budget = max(layer_budget, per_task_budget)

            # 使用硬性层级截止时间收集结果——防止工作线程卡在
            # 绕过循环内超时检查的 C 扩展/阻塞 I/O 中（issue #42）。
            deadline_buffer = 60
            layer_deadline = layer_budget + deadline_buffer if layer_budget else None

            try:
                for future in as_completed(futures, timeout=layer_deadline):
                    tid = futures[future]
                    try:
                        results[tid] = future.result()
                    except Exception as exc:
                        logger.error("Worker for task %s raised exception", tid, exc_info=True)
                        results[tid] = WorkerResult(
                            status="failed",
                            summary="",
                            error=str(exc),
                        )
            except FuturesTimeoutError:
                for pending, tid in futures.items():
                    if tid in results:
                        continue
                    pending.cancel()
                    logger.error(
                        "Worker for task %s exceeded layer deadline (%ds)",
                        tid,
                        layer_deadline,
                    )
                    results[tid] = WorkerResult(
                        status="timeout",
                        summary="",
                        error=f"Worker exceeded layer deadline of {layer_deadline}s",
                    )
        except KeyboardInterrupt:
            cancel_event.set()
            logger.warning("Swarm layer interrupted — cancelling pending workers")
            raise
        finally:
            executor.shutdown(wait=False, cancel_futures=True)

        return results

    def _run_worker_with_retries(
        self,
        agent_spec: SwarmAgentSpec,
        task: SwarmTask,
        upstream_summaries: dict[str, str],
        user_vars: dict[str, str],
        run_dir: Path,
        event_callback: Callable[[SwarmEvent], None] | None,
        run_id: str,
        include_shell_tools: bool = False,
        grounding_block: str = "",
    ) -> WorkerResult:
        """运行工作器，失败时自动重试。

        最多重试 agent_spec.max_retries 次。每次重试前发射
        "task_retry" 事件。Token 计数在所有尝试中累加。

        Args:
            agent_spec: 代理角色规格。
            task: 要执行的任务。
            upstream_summaries: 上游任务的摘要。
            user_vars: 用户提供的模板变量。
            run_dir: 运行目录路径。
            event_callback: 可选的事件回调。
            run_id: 用于事件发射的运行标识符。
            include_shell_tools: 工作器是否可以注册 shell 工具。
            grounding_block: 预渲染的 "Ground Truth" markdown，
                插入工作器的系统提示。当 user_vars 中未提取到
                符号时为空字符串。

        Returns:
            最后一次尝试的 WorkerResult。
        """
        max_retries = agent_spec.max_retries
        cumulative_input_tokens = 0
        cumulative_output_tokens = 0
        result: WorkerResult | None = None

        for attempt in range(max_retries + 1):
            if attempt > 0:
                self._emit_event(
                    run_id,
                    self._make_event(
                        "task_retry",
                        agent_id=agent_spec.id,
                        task_id=task.id,
                        data={
                            "attempt": attempt + 1,
                            "max_retries": max_retries,
                            "previous_error": result.error if result else None,
                        },
                    ),
                )
                logger.info(
                    "Retrying task %s (attempt %d/%d)",
                    task.id,
                    attempt + 1,
                    max_retries + 1,
                )

            result = run_worker(
                agent_spec=agent_spec,
                task=task,
                upstream_summaries=upstream_summaries,
                user_vars=user_vars,
                run_dir=run_dir,
                event_callback=event_callback,
                include_shell_tools=include_shell_tools,
                grounding_block=grounding_block,
                agent_config=self._agent_config,
            )

            cumulative_input_tokens += result.input_tokens
            cumulative_output_tokens += result.output_tokens

            if result.status != "failed":
                # 成功（或 timeout/token_limit/completed）——不再重试
                result = result.model_copy(
                    update={
                        "input_tokens": cumulative_input_tokens,
                        "output_tokens": cumulative_output_tokens,
                    }
                )
                return result

        # 所有重试用尽，返回最后一次失败结果及累计 token
        if result is not None:
            result = result.model_copy(
                update={
                    "input_tokens": cumulative_input_tokens,
                    "output_tokens": cumulative_output_tokens,
                }
            )
        return result  # type: ignore[return-value]

    def _cancel_remaining_tasks(
        self,
        task_store: TaskStore,
        current_layer_ids: list[str],
        all_tasks: list[SwarmTask],
    ) -> None:
        """将所有未完成的任务标记为已取消。

        Args:
            task_store: 用于持久化的 TaskStore。
            current_layer_ids: 当前（被中断的）层中的任务 ID。
            all_tasks: 运行中的所有任务。
        """
        for task in all_tasks:
            if task.status not in (TaskStatus.completed, TaskStatus.failed):
                try:
                    task_store.update_status(task.id, TaskStatus.cancelled)
                except Exception:
                    logger.warning("Failed to cancel task %s", task.id, exc_info=True)
