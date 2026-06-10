import type { ReactElement } from "react";
import { cn } from "@/lib/utils";

interface ProgressBarProps {
  /** 当前进度值；内部会钳位到 [0, total]。 */
  current: number;
  /** 总值；必须 > 0，否则组件不渲染任何内容。 */
  total: number;
  /** 条高度："xs" => h-1, "sm" => h-2。默认为 "xs"。 */
  height?: "xs" | "sm";
  /** 为 true 时，在进度条后追加 "{current}/{total}" 文本。 */
  showCount?: boolean;
  /** 可见上下文标签（例如 "PDF 页面进度"）。 */
  ariaLabel?: string;
  /** 外层容器的额外 Tailwind 类名。 */
  className?: string;
}

/**
 * 细水平进度条原语。
 *
 * 视觉模式与 AlphaZoo 的进度条一致
 * (`frontend/src/pages/AlphaZoo.tsx:854-859`)：
 *   `bg-muted rounded-full overflow-hidden` 轨道 + `bg-primary
 *   transition-all duration-300` 填充。
 *
 * 无障碍：使用原生 `<progress>` 元素承载语义，
 * 供辅助技术识别；视觉填充 div 纯粹是装饰性的。
 */
export function ProgressBar({
  current,
  total,
  height = "xs",
  showCount = false,
  ariaLabel,
  className,
}: ProgressBarProps): ReactElement | null {
  if (total <= 0) return null;

  const clamped = Math.min(total, Math.max(0, current));
  const pct = Math.min(100, Math.max(0, (clamped / total) * 100));
  const heightClass = height === "sm" ? "h-2" : "h-1";

  return (
    <div
      className={cn("flex items-center gap-2 min-w-0", className)}
      aria-label={ariaLabel}
    >
      <progress
        value={clamped}
        max={total}
        className="sr-only"
        aria-label={ariaLabel}
      />
      <div
        className={cn(
          "bg-muted rounded-full overflow-hidden flex-1",
          heightClass,
        )}
      >
        <div
          className="h-full bg-primary transition-all duration-300"
          style={{ width: `${pct}%` }}
        />
      </div>
      {showCount && (
        <span className="text-[10px] text-muted-foreground tabular-nums shrink-0">
          {clamped}/{total}
        </span>
      )}
    </div>
  );
}
