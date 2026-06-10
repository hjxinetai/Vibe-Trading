"""Swarm 多代理系统 — 数据模型。

所有 Pydantic 模型定义于此，由 store / task_store / worker / runtime 共享。
枚举使用 str+Enum 以确保 JSON 序列化兼容性。
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class TaskStatus(str, Enum):
    """SwarmTask 生命周期状态。

    转换：
        pending -> blocked -> in_progress -> completed | failed | cancelled
    """

    pending = "pending"
    blocked = "blocked"
    in_progress = "in_progress"
    completed = "completed"
    failed = "failed"
    cancelled = "cancelled"


class RunStatus(str, Enum):
    """SwarmRun 生命周期状态。

    转换：
        pending -> running -> completed | failed | cancelled
    """

    pending = "pending"
    running = "running"
    completed = "completed"
    failed = "failed"
    cancelled = "cancelled"


class WorkerStatus(str, Enum):
    """工作器返回的终止状态。

    ``incomplete`` 不同于 ``failed``：工作器运行时没有抛出异常，
    但未产生实质性交付物（仅计划的存根、捏造/模拟数字、未解析的
    工具标记，或数据代理未进行工具调用且未写报告）。它绝不能被
    归入 ``completed``（参见 P01/P03）。
    """

    completed = "completed"
    failed = "failed"
    timeout = "timeout"
    token_limit = "token_limit"
    incomplete = "incomplete"


class SwarmAgentSpec(BaseModel):
    """Swarm 中单个代理的角色定义。

    从 YAML 预设解析，描述代理的身份、可用工具和约束。

    Attributes:
        id: 唯一标识符，例如 "macro_analyst"。
        role: 角色描述。
        system_prompt: 注入到 LLM 的系统提示。
        tools: 允许的工具名称白名单。
        skills: 允许的技能名称列表。
        max_iterations: 最大 ReAct 循环迭代次数。
        timeout_seconds: 工作器超时秒数。
        model_name: 覆盖默认模型；None 使用全局配置。
        max_retries: 失败时的最大重试次数。
    """

    id: str
    role: str
    system_prompt: str
    tools: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    max_iterations: int = 25
    timeout_seconds: int = 300
    model_name: str | None = None
    max_retries: int = 2


class SwarmTask(BaseModel):
    """Swarm DAG 中的任务节点。

    每个任务绑定到一个代理。依赖通过 depends_on 声明，
    blocked_by 在运行时跟踪剩余未完成的上游任务。

    Attributes:
        id: 唯一标识符，例如 "analyze_macro"。
        agent_id: 执行此任务的代理 ID。
        prompt_template: 支持 {var} 占位符的用户提示模板。
        depends_on: DAG 声明的上游任务 ID（不可变）。
        blocked_by: 剩余未完成的上游任务 ID（运行时缩减）。
        input_from: 从上游任务拉取摘要的映射，例如 {"macro": "analyze_macro"}。
        status: 当前任务状态。
        summary: 完成后的摘要文本。
        artifacts: 输出文件路径列表。
        error: 失败时的错误消息。
        started_at: ISO 格式开始时间。
        completed_at: ISO 格式完成时间。
        worker_iterations: 工作器实际执行的 ReAct 迭代次数。
    """

    id: str
    agent_id: str
    prompt_template: str
    depends_on: list[str] = Field(default_factory=list)
    blocked_by: list[str] = Field(default_factory=list)
    input_from: dict[str, str] = Field(default_factory=dict)
    status: TaskStatus = TaskStatus.pending
    summary: str | None = None
    artifacts: list[str] = Field(default_factory=list)
    error: str | None = None
    started_at: str | None = None
    completed_at: str | None = None
    worker_iterations: int = 0


class SwarmEvent(BaseModel):
    """Swarm 事件日志条目。

    追加到 events.jsonl；支持 SSE 流式传输和运行后审计。

    Attributes:
        type: 事件类型，例如 "run_started"、"task_completed"、"task_failed"、
            "task_blocked"（上游未完成 → 下游跳过）。
        agent_id: 关联的代理 ID（可选）。
        task_id: 关联的任务 ID（可选）。
        data: 任意附加数据。
        timestamp: ISO 格式时间戳。
    """

    type: str
    agent_id: str | None = None
    task_id: str | None = None
    data: dict = Field(default_factory=dict)
    timestamp: str


class SwarmRun(BaseModel):
    """单个 Swarm 预设执行的完整状态。

    持久化为 .swarm/runs/{id}/run.json；顶层聚合根。

    Attributes:
        id: 唯一运行 ID（UUID）。
        preset_name: 使用的预设名称，例如 "research_team"。
        status: 运行状态。
        user_vars: 用户提供的模板渲染变量。
        agents: 参与代理定义列表。
        tasks: 所有任务条目。
        created_at: ISO 格式创建时间。
        completed_at: ISO 格式完成时间。
        final_report: 最终聚合报告文本。
        total_input_tokens: 所有工作器的累计输入 token。
        total_output_tokens: 所有工作器的累计输出 token。
        provider: 运行启动时生效的 LLM 提供商名称
            （例如 ``"openai"``、``"anthropic"``、``"deepseek"``）。
            在运行创建时从 ``LANGCHAIN_PROVIDER`` 捕获。``None`` 表示
            无法解析提供商。通过 :attr:`SwarmAgentSpec.model_name` 声明
            的逐代理覆盖不反映在此处；此字段是运行级别的默认值。
        model: 运行启动时生效的 LLM 模型名称，从
            ``LANGCHAIN_MODEL_NAME`` 捕获。作用域规则与 :attr:`provider` 相同。
        grounding_data: 为 :attr:`user_vars` 中提及的带后缀股票或
            加密货币符号预取的 OHLCV K 线数据。在运行创建时由
            :mod:`src.swarm.grounding` 一次性捕获，使工作器看到
            真实的近期价格而非训练数据价格。以原始符号字符串为键；
            每个值是加载器返回的 K 线列表。``None`` 表示未检测到
            符号或所有获取均失败。
    """

    id: str
    preset_name: str
    status: RunStatus = RunStatus.pending
    user_vars: dict[str, str] = Field(default_factory=dict)
    agents: list[SwarmAgentSpec] = Field(default_factory=list)
    tasks: list[SwarmTask] = Field(default_factory=list)
    created_at: str
    completed_at: str | None = None
    final_report: str | None = None
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    provider: str | None = None
    model: str | None = None
    grounding_data: dict[str, list[dict]] | None = None


class WorkerResult(BaseModel):
    """工作器执行完成后的返回值。

    Attributes:
        status: WorkerStatus — completed|failed|timeout|token_limit|incomplete。
        summary: 执行摘要。
        artifact_paths: 生成的产物文件路径列表。
        iterations: 实际执行的 ReAct 迭代次数。
        error: 失败时的错误消息。
        input_tokens: 累计输入 token（精确或估算）。
        output_tokens: 累计输出 token（精确或估算）。
    """

    status: WorkerStatus
    summary: str
    artifact_paths: list[str] = Field(default_factory=list)
    iterations: int = 0
    error: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
