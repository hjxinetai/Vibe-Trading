"""单个工具调用的渲染。

布局（匹配 design_proposal §3.5）：

    ● Get Financials ("AAPL", quarterly, last 8 quarters)         1.4s · 8 quarters

* ``●`` (U+25CF 黑色圆圈) 标记，按状态着色：
    运行中 → ``--warning`` 琥珀色（当终端支持时通过 Rich 样式 ``blink`` 脉冲，
              否则纯琥珀色）
    ok      → ``--success`` 绿色，纯色
    error   → ``--danger`` 红色，纯色
* 工具名称美化打印（``get_financials`` → ``Get Financials``）
* 参数摘要优先使用 ``query`` 然后 ``prompt``，否则前 2 个
  ``key=value`` 对各截断至 40 字符
* 时长通过 :func:`agent.cli.utils.format.format_duration` 格式化
  （Parcel α 发布后）；否则使用本地回退
"""

from __future__ import annotations

from typing import Any, Iterable, Literal, Mapping

from rich.text import Text


Status = Literal["running", "ok", "error"]


# 状态 → (Rich 样式, 标记字形)。字形保持不变；样式
# 编码颜色 + 装饰（bold/blink）。dexter 仅改变标记的亮度
# 而非替换字形。
_STATUS_STYLE: dict[Status, str] = {
    # ``blink`` 在终端不支持该能力时会被 Rich 优雅忽略，
    # 因此我们始终包含它。
    "running": "bold blink #f59e0b",   # 琥珀色, F-002 警告
    "ok":      "bold #16a34a",          # 绿色, F-002 成功
    "error":   "bold #dc2626",          # 红色, F-002 危险
}

_ARG_VALUE_MAX = 40


# ---------------------------------------------------------------- 辅助 ----


def _pretty_tool_name(name: str) -> str:
    """将 ``get_financials`` 转换为 ``Get Financials``。

    存在前导 ``get_`` 前缀时去除（dexter 约定）。
    下划线和连字符变为空格；每个空白分隔的 token 首字母大写。
    全大写的缩写保留。
    """
    cleaned = name.strip()
    if cleaned.lower().startswith("get_"):
        cleaned = cleaned[4:]
    tokens = cleaned.replace("-", " ").replace("_", " ").split()
    out: list[str] = []
    for tok in tokens:
        if tok.isupper() and len(tok) <= 4:
            out.append(tok)
        else:
            out.append(tok[:1].upper() + tok[1:].lower())
    return " ".join(out) if out else cleaned


def _truncate(value: str, limit: int = _ARG_VALUE_MAX) -> str:
    if len(value) <= limit:
        return value
    return value[: limit - 1].rstrip() + "…"


def _summarize_args(args: Mapping[str, Any] | None) -> str:
    """生成单行参数摘要。

    规则：
        * ``args is None`` 或为空 → 空字符串
        * 存在 ``query`` 字段 → ``"<value>"``（带引号）
        * 存在 ``prompt`` 字段 → ``"<value>"``（带引号）
        * 否则 → 前 2 个 ``key=value`` 对，值截断至 40 字符

    返回裸摘要字符串；调用方用括号包裹。
    """
    if not args:
        return ""

    # 优先使用已知的语义键
    for primary_key in ("query", "prompt"):
        if primary_key in args:
            return f'"{_truncate(str(args[primary_key]))}"'

    pairs: list[str] = []
    for key, value in list(args.items())[:2]:
        rendered_value = _truncate(_render_value(value))
        pairs.append(f"{key}={rendered_value}")
    return ", ".join(pairs)


def _render_value(value: Any) -> str:
    """适合内联参数显示的紧凑 ``repr`` 风格格式化。"""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, (list, tuple)):
        # 显示长度以避免巨大数组撑爆行宽。
        if len(value) <= 3:
            return "[" + ", ".join(_render_value(v) for v in value) + "]"
        return f"[{len(value)} items]"
    if isinstance(value, Mapping):
        return f"{{{len(value)} keys}}"
    return str(value)


def _format_duration_local(ms: float) -> str:
    """当 ``agent.cli.utils.format.format_duration`` 不可用时的本地回退。

    Parcel α 拥有规范实现；在其上线之前，我们在此保留一个
    最小版本，使演示构建不受跨 Parcel 排序的阻塞。
    数字匹配 design_proposal §3.5 中的约定：

        < 1000ms   → "740ms"
        < 60s      → "1.4s"
        ≥ 60s      → "1m12s"
    """
    if ms < 1000:
        return f"{int(round(ms))}ms"
    seconds = ms / 1000
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes = int(seconds // 60)
    rem = int(seconds - minutes * 60)
    return f"{minutes}m{rem:02d}s"


def _format_duration(ms: float) -> str:
    """委托给共享格式化器；导入失败时本地回退。"""
    try:
        from cli.utils.format import format_duration

        return format_duration(ms)
    except Exception:  # noqa: BLE001 — 永不因辅助函数问题阻塞渲染
        return _format_duration_local(ms)


# ---------------------------------------------------------------- 公开 ----


def render_tool_event(
    name: str,
    args: Mapping[str, Any] | None = None,
    status: Status = "running",
    duration_ms: float | None = None,
    *,
    result_summary: str | None = None,
) -> Text:
    """返回描述单个工具调用的 Rich :class:`Text` 行。

    Args:
        name: 原始工具名称（``get_financials``）；输出中美化打印。
        args: 参数映射；内联摘要。
        status: ``"running"`` | ``"ok"`` | ``"error"``。
        duration_ms: 调用完成时的总挂钟时间（毫秒）。
        result_summary: 可选的单行摘要，追加在时长之后
            （例如 ``"8 quarters"``）。

    Returns:
        Rich ``Text`` 对象——调用方决定是 ``console.print``
        它、塞入 ``Group``，还是作为瞬态行流式输出。
    """
    if status not in _STATUS_STYLE:
        # 宽容处理——未知状态降级为 "running" 而非抛出异常；
        # CLI 渲染不应导致 Agent 循环崩溃。
        status = "running"

    marker = Text("● ", style=_STATUS_STYLE[status])
    line = Text()
    line.append(marker)
    line.append(_pretty_tool_name(name), style="bold")

    summary = _summarize_args(args)
    if summary:
        line.append(f" ({summary})", style="dim")

    suffix_parts: list[str] = []
    if duration_ms is not None:
        suffix_parts.append(_format_duration(duration_ms))
    if result_summary:
        suffix_parts.append(result_summary)
    if suffix_parts:
        line.append("   " + " · ".join(suffix_parts), style="dim")

    return line


def render_tool_events(events: Iterable[Mapping[str, Any]]) -> list[Text]:
    """便捷方法：渲染事件字典列表。

    每个事件字典需要 ``name`` 加上 ``args`` / ``status`` /
    ``duration_ms`` / ``result_summary`` 中的任意项。适用于
    通过 :mod:`agent.cli.commands.show` 回放存储的运行。
    """
    rendered: list[Text] = []
    for ev in events:
        rendered.append(
            render_tool_event(
                name=str(ev.get("name", "tool")),
                args=ev.get("args"),
                status=ev.get("status", "ok"),
                duration_ms=ev.get("duration_ms"),
                result_summary=ev.get("result_summary"),
            )
        )
    return rendered


__all__ = ["render_tool_event", "render_tool_events"]
