"""影子账户 — PDF渲染的字体处理。

尝试保证中文字符能正确渲染；当CJK资源不可用时回退到DejaVu Sans
（仅英文，记录警告）。Matplotlib和weasyprint都消费
``cjk_font_path()`` 或至少通过 ``apply_matplotlib_cjk_font``
看到字体族名称。
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

_NOTO_URL = (
    "https://github.com/notofonts/noto-cjk/raw/main/Sans/OTF/SimplifiedChinese/"
    "NotoSansCJKsc-Regular.otf"
)
_FONT_NAME = "NotoSansCJKsc-Regular.otf"
_FALLBACK_FAMILY = "DejaVu Sans"


def fonts_dir() -> Path:
    """返回影子账户字体缓存目录（自动创建）。"""
    d = Path.home() / ".vibe-trading" / "fonts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _system_cjk_candidates() -> list[Path]:
    """枚举本地安装的CJK字体，无需下载即可复用。"""
    candidates: list[Path] = []
    env = os.environ
    windir = env.get("WINDIR") or env.get("SystemRoot")
    if windir:
        win_fonts = Path(windir) / "Fonts"
        for name in (
            "msyh.ttc", "msyh.ttf", "msyhbd.ttc",
            "simhei.ttf", "simsun.ttc", "simkai.ttf",
            "NotoSansCJK-Regular.ttc",
        ):
            candidates.append(win_fonts / name)
    for p in (
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    ):
        candidates.append(Path(p))
    return candidates


def cjk_font_path(*, allow_download: bool = True, timeout: float = 10.0) -> Optional[Path]:
    """解析CJK字体文件路径。

    解析顺序:
        1. ``fonts_dir()`` 中的缓存副本。
        2. ``_system_cjk_candidates`` 中第一个可用的系统字体。
        3. 下载Noto CJK（可选）。

    当所有选项都失败时返回 ``None``——调用者应回退到DejaVu字体族。
    """
    cached = fonts_dir() / _FONT_NAME
    if cached.exists() and cached.stat().st_size > 0:
        return cached

    for candidate in _system_cjk_candidates():
        if candidate.exists():
            try:
                shutil.copy(candidate, cached)
                return cached
            except OSError as exc:
                logger.debug("Failed to cache system font %s: %s", candidate, exc)

    if not allow_download:
        return None

    try:
        import urllib.request
        req = urllib.request.Request(_NOTO_URL, headers={"User-Agent": "vibe-trading"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            cached.write_bytes(resp.read())
        if cached.stat().st_size > 0:
            return cached
    except Exception as exc:  # pragma: no cover — 依赖网络
        logger.warning("CJK font download failed (%s); falling back to DejaVu.", exc)

    return None


def apply_matplotlib_cjk_font() -> str:
    """配置matplotlib的默认字体族。

    返回实际安装的字体族名称（``"sans-serif"`` 表示CJK字体已解析，
    或放弃时返回 ``_FALLBACK_FAMILY``）。
    """
    try:
        import matplotlib
        matplotlib.use("Agg")  # 安全的无头渲染
        from matplotlib import font_manager as fm
        import matplotlib.pyplot as plt
    except Exception as exc:  # pragma: no cover — matplotlib可选
        logger.warning("matplotlib unavailable: %s", exc)
        return _FALLBACK_FAMILY

    path = cjk_font_path()
    if path is None:
        plt.rcParams["font.family"] = _FALLBACK_FAMILY
        return _FALLBACK_FAMILY

    try:
        fm.fontManager.addfont(str(path))
        prop = fm.FontProperties(fname=str(path))
        family = prop.get_name()
        plt.rcParams["font.family"] = family
        plt.rcParams["axes.unicode_minus"] = False
        return family
    except Exception as exc:
        logger.warning("Failed to register %s with matplotlib: %s", path, exc)
        plt.rcParams["font.family"] = _FALLBACK_FAMILY
        return _FALLBACK_FAMILY


def cjk_css_font_face() -> str:
    """生成weasyprint可打包的 ``@font-face`` CSS块。

    如果无法解析CJK字体则返回空字符串。
    """
    path = cjk_font_path()
    if path is None:
        return ""
    uri = path.resolve().as_uri()
    return (
        "@font-face {\n"
        "  font-family: 'Shadow CJK';\n"
        f"  src: url('{uri}');\n"
        "}\n"
    )
