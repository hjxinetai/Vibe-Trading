/** 聊天消息类型 */
export type AgentMessageType =
  | "user" | "thinking" | "tool_call" | "tool_result"
  | "answer" | "error" | "run_complete" | "compact";

export interface AgentMessage {
  id: string;
  type: AgentMessageType;
  content: string;
  tool?: string;
  args?: Record<string, string>;
  status?: "running" | "ok" | "error";
  elapsed_ms?: number;
  timestamp: number;
  runId?: string;
  metrics?: Record<string, number>;
  equityCurve?: Array<{ time: string; equity: number | string }>;
  /** 思考条目的阶段标签 */
  stage?: string;
  /** Shadow Account id，如果本回合触发了 render_shadow_report（RunCompleteCard 渲染"查看影子报告"按钮）。 */
  shadowId?: string;
}

/** 工具调用跟踪条目 */
export interface ToolCallEntry {
  id: string;
  tool: string;
  arguments: Record<string, string>;
  status: "running" | "ok" | "error";
  preview?: string;
  elapsed_ms?: number;
  /** 工具运行时的实时已用秒数（心跳）。 */
  elapsed_s?: number;
  /**
   * 工具发出的结构化进度。所有字段可选 —
   * `current`/`total > 0` 的存在表示确定的进度信号。
   */
  progress?: {
    stage?: string;
    current?: number;
    total?: number;
    message?: string;
  };
  timestamp: number;
}
