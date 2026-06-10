"""Vibe-Trading CLI 的集中式 Rich 样式表。

CLI 的所有可见颜色决策都在此处，使外观与 Web 应用保持一致
（参见 ``frontend/src/index.css`` 设计令牌）。品牌强调色是
2026-05-19 UI/UX 设计提案（§1.3）中选择的橙色字标颜色：

* 浅色终端: ``#d97706``（WCAG-AA 白底橙色对比度 4.8:1）
* 深色终端: ``#fa9842``（匹配 Web 暗模式下的 ``--primary``）

语义样式遵循设计提案的"橙色纪律规则"——仅品牌字标、
主 CTA 和 Agent 身份应使用 ``Theme.primary``。工具状态、
成功、危险和警告使用各自的语义令牌，使橙色保持意义。

本模块通过 :func:`get_console` 暴露一个共享的 :class:`rich.console.Console`
实例，使每个组件（横幅、引导向导、流式渲染器、状态栏）都渲染到
同一个 TTY。``NO_COLOR`` 通过在构造时强制 Rich 进入无颜色模式来遵守。
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Final

from rich.console import Console
from rich.style import Style

# ---------------------------------------------------------------------------
# 品牌调色板（单一事实来源——镜像于 frontend/src/index.css）
# ---------------------------------------------------------------------------

BRAND_ORANGE_LIGHT: Final[str] = "#d97706"
"""浅色终端上的字标 / 主 CTA 颜色（Web ``--primary`` 浅色）。"""

BRAND_ORANGE_DARK: Final[str] = "#fa9842"
"""深色终端上的字标 / 主 CTA 颜色（Web ``--primary`` 深色）。"""


def _is_dark_terminal(console: Console) -> bool:
    """启发式判断终端是否使用深色主题渲染。

    Rich 不暴露可靠的"深色模式？"探测，因此我们使用尽力而为的链：

    1. 通过 ``VIBE_TRADING_THEME`` 环境变量显式覆盖（``dark``/``light``）。
    2. ``COLORFGBG``（由 xterm/rxvt/Konsole 设置）：``;`` 之后的部分是
       背景色索引。``0``（黑色）→ 深色，其他 → 浅色。
    3. macOS Terminal.app 设置 ``TERM_PROGRAM=Apple_Terminal`` 但无颜色
       提示——假设深色（macOS Big Sur+ 的默认值）。
    4. 回退：深色（匹配 iTerm、Alacritty、Windows Terminal、
       VS Code 集成终端的现代默认值）。

    Args:
        console: Rich 控制台（用于在颜色被禁用时短路）。

    Returns:
        如果应假设深色模式则返回 ``True``。
    """

    override = os.environ.get("VIBE_TRADING_THEME", "").strip().lower()
    if override in {"dark", "light"}:
        return override == "dark"

    if console.color_system is None:
        # 完全无颜色——选择深色以便暗淡样式在后续强制为 ANSI 时可读，
        # 但实际上不会有任何着色。
        return True

    colorfgbg = os.environ.get("COLORFGBG", "")
    if ";" in colorfgbg:
        bg = colorfgbg.split(";")[-1].strip()
        if bg.isdigit():
            return int(bg) in {0, 1, 2, 3, 4, 5, 6, 7, 8}  # 低 ANSI 值 ⇒ 深色

    if os.environ.get("TERM_PROGRAM", "").lower() == "apple_terminal":
        return True

    return True


@dataclass(frozen=True)
class _ThemeStyles:
    """不可变的 Rich :class:`Style` 实例束，CLI 全局使用。"""

    primary: Style
    """品牌橙色。保留给字标、主 CTA、Agent 身份。"""

    primary_dim: Style
    """略微暗淡的品牌橙色，用于悬停/非活动变体。"""

    success: Style
    """工具完成、回测通过、环境保存（绿色）。"""

    danger: Style
    """失败、验证错误、破坏性提示（红色）。"""

    warning: Style
    """工具运行中、部分状态、非阻塞警告（琥珀色）。"""

    info: Style
    """提示、次要标题、中性关注（青色）。"""

    muted: Style
    """说明文字、暗淡元数据、分隔符（暗灰色）。"""

    bold: Style
    """章节标题、表格列标题。"""

    label: Style
    """内联标签（例如 ``Model:``）——比 ``muted`` 略粗。"""

    accent_bg: Style
    """反色强调——用于斜杠预输入高亮。"""


_NO_COLOR: Final[bool] = "NO_COLOR" in os.environ


def _build_styles(dark: bool, no_color: bool) -> _ThemeStyles:
    """为当前终端模式构建样式束。"""

    if no_color:
        plain = Style()
        return _ThemeStyles(
            primary=Style(bold=True),
            primary_dim=Style(),
            success=Style(),
            danger=Style(bold=True),
            warning=Style(),
            info=Style(),
            muted=Style(dim=True),
            bold=Style(bold=True),
            label=Style(bold=True),
            accent_bg=Style(reverse=True),
        )

    brand = BRAND_ORANGE_DARK if dark else BRAND_ORANGE_LIGHT
    brand_dim = "#a35a04" if not dark else "#c87a2f"

    return _ThemeStyles(
        primary=Style(color=brand, bold=True),
        primary_dim=Style(color=brand_dim),
        success=Style(color="#16a34a", bold=True),
        danger=Style(color="#dc2626", bold=True),
        warning=Style(color="#d97706"),  # 琥珀色，用于运行中的工具
        info=Style(color="#0891b2"),
        muted=Style(color="#737373", dim=True) if not dark else Style(color="#9ca3af", dim=True),
        bold=Style(bold=True),
        label=Style(color="#525252", bold=True) if not dark else Style(color="#d4d4d8", bold=True),
        accent_bg=Style(color=brand, reverse=True, bold=True),
    )


# ---------------------------------------------------------------------------
# 单例控制台 + 样式访问器
# ---------------------------------------------------------------------------


def _make_console() -> Console:
    """创建共享的 Rich 控制台。

    不设置 ``force_terminal``：Rich 自身的 ``isatty`` 检测是
    正确的，强制设置会向 ``docker exec -i`` / 管道输出泄漏
    ANSI 转义序列（nanobot 教训，问题 #3265）。

    ``no_color`` 遵守 ``NO_COLOR``（https://no-color.org）。
    """

    return Console(
        no_color=_NO_COLOR,
        soft_wrap=False,
        highlight=False,
        emoji=False,  # 项目规则：任何地方不使用 emoji
        markup=True,
        stderr=False,
        legacy_windows=False if sys.platform == "win32" else None,
    )


_console: Console = _make_console()
_dark: bool = _is_dark_terminal(_console)
_styles: _ThemeStyles = _build_styles(_dark, _NO_COLOR or _console.color_system is None)


def get_console() -> Console:
    """返回共享的控制台实例。

    Returns:
        ``agent/cli`` 中所有组件写入的单一 :class:`Console`。
    """

    return _console


def is_dark() -> bool:
    """如果深色模式样式处于活动状态则返回 ``True``。"""

    return _dark


class Theme:
    """CLI 全局使用的 Rich :class:`Style` 实例命名空间。

    通过属性访问（``Theme.primary``）使用，以便更换底层调色板
    只需编辑本模块。每个属性都是 :class:`rich.style.Style` 实例，
    可直接传给 ``console.print`` 或通过 ``Text("…", style=Theme.primary)``
    组合。

    示例:
        >>> from cli.theme import Theme, get_console
        >>> get_console().print("Vibe-Trading", style=Theme.primary)
    """

    primary: Final[Style] = _styles.primary
    primary_dim: Final[Style] = _styles.primary_dim
    success: Final[Style] = _styles.success
    danger: Final[Style] = _styles.danger
    warning: Final[Style] = _styles.warning
    info: Final[Style] = _styles.info
    muted: Final[Style] = _styles.muted
    bold: Final[Style] = _styles.bold
    label: Final[Style] = _styles.label
    accent_bg: Final[Style] = _styles.accent_bg

    # intro / stream 使用的便捷别名
    brand_hex: Final[str] = BRAND_ORANGE_DARK if _dark else BRAND_ORANGE_LIGHT


__all__ = [
    "Theme",
    "get_console",
    "is_dark",
    "BRAND_ORANGE_LIGHT",
    "BRAND_ORANGE_DARK",
]
