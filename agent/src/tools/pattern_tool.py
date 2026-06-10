"""图表形态识别工具：检测价格序列中的技术形态。

从 run_dir/artifacts/ohlcv_*.csv 读取 OHLCV 数据。
可在编码前调用（用于指导策略设计）或回测后调用（用于分析结果）。
"""

from __future__ import annotations

import json
from typing import Any, Dict

import numpy as np
import pandas as pd

from src.agent.tools import BaseTool
from src.tools.path_utils import safe_run_dir


# ---------------------------------------------------------------------------
# 形态检测函数
# ---------------------------------------------------------------------------

def find_peaks_valleys(close: pd.Series, window: int = 5) -> dict:
    """检测价格序列中的峰和谷。

    Args:
        close: 收盘价序列。
        window: 半窗口大小；有效窗口为 2*window+1。

    Returns:
        包含 "peaks" 和 "valleys" 键的字典，各为整数索引列表。
    """
    n = len(close)
    if n < 2 * window + 1:
        return {"peaks": [], "valleys": []}

    values = close.values.astype(float)
    peaks, valleys = [], []

    for i in range(window, n - window):
        seg = values[i - window : i + window + 1]
        if np.isnan(values[i]):
            continue
        seg = seg[~np.isnan(seg)]
        if len(seg) == 0:
            continue
        if values[i] == np.max(seg):
            peaks.append(i)
        if values[i] == np.min(seg):
            valleys.append(i)

    return {"peaks": peaks, "valleys": valleys}


def candlestick_patterns(open_: pd.Series, high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    """检测 K 线形态：十字星、锤子线和吞没形态。

    Args:
        open_: 开盘价序列。
        high: 最高价序列。
        low: 最低价序列。
        close: 收盘价序列。

    Returns:
        值为 -1（看跌）、0（中性）、1（看涨）的序列。
    """
    body = (close - open_).abs()
    total_range = high - low
    upper_shadow = high - pd.concat([open_, close], axis=1).max(axis=1)
    lower_shadow = pd.concat([open_, close], axis=1).min(axis=1) - low

    result = pd.Series(0, index=close.index, dtype=int)

    safe_range = total_range.replace(0, np.nan)
    is_doji = body / safe_range < 0.10

    is_hammer = (lower_shadow > 2 * body) & (upper_shadow < body) & ~is_doji
    result = result.where(~is_hammer, 1)

    prev_bearish = close.shift(1) < open_.shift(1)
    curr_bullish = close > open_
    engulf_bull = prev_bearish & curr_bullish & (open_ <= close.shift(1)) & (close >= open_.shift(1)) & (body > body.shift(1))
    result = result.where(~engulf_bull, 1)

    prev_bullish = close.shift(1) > open_.shift(1)
    curr_bearish = close < open_
    engulf_bear = prev_bullish & curr_bearish & (open_ >= close.shift(1)) & (close <= open_.shift(1)) & (body > body.shift(1))
    result = result.where(~engulf_bear, -1)

    return result


def support_resistance(close: pd.Series, window: int = 20, num_levels: int = 3) -> dict:
    """通过峰/谷聚类计算支撑和阻力位。

    Args:
        close: 收盘价序列。
        window: 峰/谷检测窗口。
        num_levels: 返回的最大水平数。

    Returns:
        包含 "support" 和 "resistance" 键的字典，各为价格水平列表。
    """
    pv = find_peaks_valleys(close, window=window)
    values = close.values.astype(float)

    peak_prices = [float(values[i]) for i in pv["peaks"] if not np.isnan(values[i])]
    valley_prices = [float(values[i]) for i in pv["valleys"] if not np.isnan(values[i])]

    def cluster(prices: list, n: int) -> list:
        if not prices:
            return []
        sp = sorted(prices)
        if len(sp) <= n:
            return sp
        clusters: list[list[float]] = [[sp[0]]]
        rng = sp[-1] - sp[0]
        thr = rng * 0.05 if rng > 0 else 1.0
        for p in sp[1:]:
            if abs(p - np.mean(clusters[-1])) <= thr:
                clusters[-1].append(p)
            else:
                clusters.append([p])
        centers = [(len(c), float(np.mean(c))) for c in clusters]
        centers.sort(reverse=True)
        return [c for _, c in centers[:n]]

    return {"support": cluster(valley_prices, num_levels), "resistance": cluster(peak_prices, num_levels)}


def trend_line_slope(close: pd.Series, window: int = 20) -> pd.Series:
    """计算滚动线性拟合斜率。

    Args:
        close: 收盘价序列。
        window: 拟合窗口大小。

    Returns:
        斜率值序列；前 window-1 个值为 NaN。
    """
    n = len(close)
    slopes = np.full(n, np.nan)
    values = close.values.astype(float)
    x = np.arange(window, dtype=float)

    for i in range(window - 1, n):
        seg = values[i - window + 1 : i + 1]
        if np.any(np.isnan(seg)):
            continue
        slopes[i] = np.polyfit(x, seg, 1)[0]

    return pd.Series(slopes, index=close.index)


def head_and_shoulders(close: pd.Series, window: int = 10) -> pd.Series:
    """检测头肩顶形态。

    Args:
        close: 收盘价序列。
        window: 峰/谷检测窗口。

    Returns:
        检测到形态处为 1，否则为 0 的序列。
    """
    result = pd.Series(0, index=close.index, dtype=int)
    pv = find_peaks_valleys(close, window=window)
    peaks = pv["peaks"]
    values = close.values.astype(float)

    if len(peaks) < 3:
        return result

    for i in range(len(peaks) - 2):
        lv, hv, rv = values[peaks[i]], values[peaks[i + 1]], values[peaks[i + 2]]
        if any(np.isnan(x) for x in (lv, hv, rv)):
            continue
        if hv <= lv or hv <= rv:
            continue
        avg = (lv + rv) / 2
        if avg == 0 or abs(lv - rv) / avg > 0.05:
            continue
        result.iloc[peaks[i + 1]] = 1

    return result


def double_top_bottom(close: pd.Series, window: int = 10) -> pd.Series:
    """检测双顶和双底形态。

    Args:
        close: 收盘价序列。
        window: 峰/谷检测窗口。

    Returns:
        值为 1（双顶）、-1（双底）或 0（无）的序列。
    """
    result = pd.Series(0, index=close.index, dtype=int)
    pv = find_peaks_valleys(close, window=window)
    values = close.values.astype(float)

    for i in range(len(pv["peaks"]) - 1):
        v1, v2 = values[pv["peaks"][i]], values[pv["peaks"][i + 1]]
        if np.isnan(v1) or np.isnan(v2):
            continue
        avg = (v1 + v2) / 2
        if avg != 0 and abs(v1 - v2) / avg < 0.03:
            result.iloc[pv["peaks"][i + 1]] = 1

    for i in range(len(pv["valleys"]) - 1):
        v1, v2 = values[pv["valleys"][i]], values[pv["valleys"][i + 1]]
        if np.isnan(v1) or np.isnan(v2):
            continue
        avg = (v1 + v2) / 2
        if avg != 0 and abs(v1 - v2) / abs(avg) < 0.03:
            if result.iloc[pv["valleys"][i + 1]] == 0:
                result.iloc[pv["valleys"][i + 1]] = -1

    return result


def triangle(close: pd.Series, window: int = 20) -> pd.Series:
    """检测三角形形态。

    Args:
        close: 收盘价序列。
        window: 检测窗口大小。

    Returns:
        值为 1（上升三角形）、-1（下降三角形）或 0（无）的序列。
    """
    n = len(close)
    result = pd.Series(0, index=close.index, dtype=int)
    values = close.values.astype(float)

    for i in range(window, n):
        seg = pd.Series(values[i - window : i + 1])
        pv = find_peaks_valleys(seg, window=max(2, window // 5))
        if len(pv["peaks"]) < 2 or len(pv["valleys"]) < 2:
            continue
        pvals = [float(seg.iloc[p]) for p in pv["peaks"]]
        vvals = [float(seg.iloc[v]) for v in pv["valleys"]]
        ps = np.polyfit(np.arange(len(pvals), dtype=float), pvals, 1)[0] if len(pvals) >= 2 else 0.0
        vs = np.polyfit(np.arange(len(vvals), dtype=float), vvals, 1)[0] if len(vvals) >= 2 else 0.0
        rng = max(pvals) - min(vvals)
        if rng == 0:
            continue
        flat = rng * 0.02
        if vs > flat and abs(ps) < flat:
            result.iloc[i] = 1
        elif ps < -flat and abs(vs) < flat:
            result.iloc[i] = -1

    return result


def broadening(close: pd.Series, window: int = 20) -> pd.Series:
    """检测扩散（喇叭口）形态。

    Args:
        close: 收盘价序列。
        window: 检测窗口大小。

    Returns:
        检测到扩散形态处为 1，否则为 0 的序列。
    """
    n = len(close)
    result = pd.Series(0, index=close.index, dtype=int)
    values = close.values.astype(float)

    for i in range(window, n):
        seg = pd.Series(values[i - window : i + 1])
        pv = find_peaks_valleys(seg, window=max(2, window // 5))
        if len(pv["peaks"]) < 2 or len(pv["valleys"]) < 2:
            continue
        pvals = [float(seg.iloc[p]) for p in pv["peaks"]]
        vvals = [float(seg.iloc[v]) for v in pv["valleys"]]
        peaks_rising = all(pvals[j + 1] > pvals[j] for j in range(len(pvals) - 1))
        valleys_falling = all(vvals[j + 1] < vvals[j] for j in range(len(vvals) - 1))
        if peaks_rising and valleys_falling:
            result.iloc[i] = 1

    return result


# ---------------------------------------------------------------------------
# 可用形态注册表
# ---------------------------------------------------------------------------

_PATTERN_FUNCS = {
    "peaks_valleys": lambda df, w: find_peaks_valleys(df["close"], window=w),
    "candlestick": lambda df, w: candlestick_patterns(df["open"], df["high"], df["low"], df["close"]).value_counts().to_dict(),
    "support_resistance": lambda df, w: support_resistance(df["close"], window=w),
    "trend_slope": lambda df, w: {"mean_slope": float(trend_line_slope(df["close"], window=w).dropna().mean())} if len(df) > w else {"mean_slope": 0},
    "head_and_shoulders": lambda df, w: {"count": int(head_and_shoulders(df["close"], window=w).sum())},
    "double_top_bottom": lambda df, w: {"double_top": int((double_top_bottom(df["close"], window=w) == 1).sum()), "double_bottom": int((double_top_bottom(df["close"], window=w) == -1).sum())},
    "triangle": lambda df, w: {"ascending": int((triangle(df["close"], window=w) == 1).sum()), "descending": int((triangle(df["close"], window=w) == -1).sum())},
    "broadening": lambda df, w: {"count": int(broadening(df["close"], window=w).sum())},
}


# ---------------------------------------------------------------------------
# 工具实现
# ---------------------------------------------------------------------------

def run_pattern(run_dir: str, patterns: str = "all", window: int = 10) -> str:
    """对 run_dir 中的 OHLCV 数据运行图表形态检测。

    Args:
        run_dir: 运行目录路径。
        patterns: 逗号分隔的形态名称或 "all"。
        window: 检测窗口大小。

    Returns:
        JSON 格式的检测结果。
    """
    try:
        run_path = safe_run_dir(run_dir)
    except ValueError as exc:
        return json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False)

    arts = run_path / "artifacts"
    ohlcv_files = list(arts.glob("ohlcv_*.csv"))
    if not ohlcv_files:
        return json.dumps({"status": "error", "error": "No OHLCV data found; run backtest first"}, ensure_ascii=False)

    if patterns == "all":
        selected = list(_PATTERN_FUNCS.keys())
    else:
        selected = [p.strip() for p in patterns.split(",") if p.strip() in _PATTERN_FUNCS]
        if not selected:
            return json.dumps({"status": "error", "error": f"Invalid pattern name(s). Available: {', '.join(_PATTERN_FUNCS.keys())}"}, ensure_ascii=False)

    results: Dict[str, Any] = {}
    for f in ohlcv_files:
        code = f.stem.replace("ohlcv_", "")
        df = pd.read_csv(f, index_col=0, parse_dates=True)
        if df.empty:
            continue
        code_results: Dict[str, Any] = {}
        for pattern_name in selected:
            func = _PATTERN_FUNCS[pattern_name]
            code_results[pattern_name] = func(df, window)
        results[code] = code_results

    return json.dumps({"status": "ok", "results": results, "patterns": selected, "window": window}, ensure_ascii=False, default=str)


class PatternTool(BaseTool):
    """图表形态识别工具。"""

    name = "pattern"
    description = "Run chart pattern detection on backtest data (head-and-shoulders, double top/bottom, candlestick, support/resistance, etc.). Call after backtest."
    parameters = {
        "type": "object",
        "properties": {
            "run_dir": {"type": "string", "description": "Path to the run directory"},
            "patterns": {"type": "string", "description": "Comma-separated pattern names or 'all'. Options: peaks_valleys, candlestick, support_resistance, trend_slope, head_and_shoulders, double_top_bottom, triangle, broadening"},
            "window": {"type": "integer", "description": "Detection window size (default 10)"},
        },
        "required": ["run_dir"],
    }
    repeatable = True

    def execute(self, **kwargs) -> str:
        """运行形态检测。"""
        return run_pattern(
            run_dir=kwargs["run_dir"],
            patterns=kwargs.get("patterns", "all"),
            window=kwargs.get("window", 10),
        )
