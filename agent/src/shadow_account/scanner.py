"""影子账户 — 今日信号扫描器。

确定性研究扫描器：根据注入的近期OHLCV K线评估每条影子规则。
扫描器在数据缺失时不会捏造匹配。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Callable

import pandas as pd

from src.shadow_account.backtester import _LIQUID_BASKETS, SUPPORTED_MARKETS
from src.shadow_account.models import ShadowProfile, ShadowRule

PriceFetcher = Callable[..., pd.DataFrame | None]


def scan_today_signals(
    profile: ShadowProfile,
    *,
    target_date: str | date | None = None,
    per_market: int = 3,
    price_frames: dict[str, pd.DataFrame] | None = None,
    fetcher: PriceFetcher | None = None,
) -> list[dict[str, Any]]:
    """返回 {symbol, market, rule_id, reason} 匹配列表。

    参数:
        profile: 包含规则的ShadowProfile。
        target_date: ISO "YYYY-MM-DD" 字符串、date对象或None（今天）。
        per_market: 每个市场分组的上限。
        price_frames: 可选的 symbol -> OHLCV数据帧注入，用于测试或
            已有市场数据的调用者。
        fetcher: 当 ``price_frames`` 中没有某个symbol时使用的可选可调用对象。
            它可以接受 ``(symbol, market, target_date)`` 或更少的参数。

    返回:
        可能为空的匹配候选列表。始终仅用于研究——
        调用者应展示技能中的免责声明。
    """
    if target_date is None:
        d = date.today()
    elif isinstance(target_date, date):
        d = target_date
    else:
        d = datetime.strptime(str(target_date), "%Y-%m-%d").date()

    matches: list[dict[str, Any]] = []
    for rule in profile.rules:
        market = rule.entry_condition.get("market", "other")
        if market not in SUPPORTED_MARKETS:
            continue
        basket = _LIQUID_BASKETS.get(market, [])
        lo, hi = rule.holding_days_range
        reason = f"{rule.rule_id} price features matched (hold {lo}-{hi}d)"
        market_count = 0
        for symbol in basket:
            if market_count >= max(0, per_market):
                break
            frame = _get_price_frame(symbol, market, d, price_frames, fetcher)
            if frame is None or not _entry_condition_matches(frame, rule, d):
                continue
            matches.append({
                "symbol": symbol,
                "market": market,
                "rule_id": rule.rule_id,
                "reason": reason,
            })
            market_count += 1
    return matches


def _get_price_frame(
    symbol: str,
    market: str,
    target: date,
    price_frames: dict[str, pd.DataFrame] | None,
    fetcher: PriceFetcher | None,
) -> pd.DataFrame | None:
    """返回 ``symbol`` 的注入或获取的K线，不抛出异常。"""
    if price_frames and symbol in price_frames:
        return price_frames[symbol]
    if fetcher is None:
        return None

    for args in ((symbol, market, target), (symbol, market), (symbol,)):
        try:
            return fetcher(*args)
        except TypeError:
            continue
        except Exception:
            return None
    return None


def _entry_condition_matches(frame: pd.DataFrame, rule: ShadowRule, target: date) -> bool:
    """根据影子规则评估确定性的价格特征。"""
    bars = _normalize_bars(frame, target)
    if bars is None:
        return False

    features = _compute_features(bars, rule)
    if features is None:
        return False

    checked = False
    for key, condition in rule.entry_condition.items():
        feature_name = _feature_for_condition_key(key)
        if feature_name is None:
            continue
        if feature_name not in features:
            return False
        checked = True
        if not _compare(features[feature_name], condition):
            return False

    if checked:
        return True

    if features["momentum"] <= 0 or not features["price_above_ma"]:
        return False
    if "volume_ratio" in features and features["volume_ratio"] <= 1:
        return False
    return True


def _normalize_bars(frame: pd.DataFrame, target: date) -> pd.DataFrame | None:
    """规范化OHLCV列并保留截至 ``target`` 的K线。"""
    if frame is None or frame.empty:
        return None

    bars = frame.copy()
    bars.columns = [str(c).strip().lower() for c in bars.columns]
    rename_map = {
        "vol": "volume",
        "amount": "volume",
        "trade_date": "date",
        "datetime": "date",
        "timestamp": "date",
    }
    bars = bars.rename(columns={k: v for k, v in rename_map.items() if k in bars.columns})
    if "close" not in bars.columns:
        return None

    if "date" in bars.columns:
        dates = pd.to_datetime(bars["date"], errors="coerce")
        bars = bars.loc[dates.notna()].copy()
        bars.index = dates.loc[dates.notna()]
    elif not isinstance(bars.index, pd.DatetimeIndex):
        converted = pd.to_datetime(bars.index, errors="coerce")
        bars = bars.loc[converted.notna()].copy()
        bars.index = converted[converted.notna()]

    if isinstance(bars.index, pd.DatetimeIndex):
        bars = bars.sort_index()
        bars = bars.loc[bars.index.date <= target]

    bars["close"] = pd.to_numeric(bars["close"], errors="coerce")
    bars = bars.dropna(subset=["close"])
    if "volume" in bars.columns:
        bars["volume"] = pd.to_numeric(bars["volume"], errors="coerce")
    return bars if len(bars) >= 2 else None


def _compute_features(bars: pd.DataFrame, rule: ShadowRule) -> dict[str, float | bool] | None:
    """计算近期收益率、均线位置和成交量扩张。"""
    close = bars["close"]
    if close.iloc[-1] <= 0:
        return None

    momentum_window = _window_from_rule(rule, default=5)
    lookback = min(momentum_window, len(close) - 1)
    prior = close.iloc[-lookback - 1]
    if prior == 0:
        return None

    ma_window = min(_int_condition_value(rule.entry_condition.get("ma_window"), 20), len(close))
    moving_average = close.tail(ma_window).mean()
    features: dict[str, float | bool] = {
        "momentum": float(close.iloc[-1] / prior - 1),
        "price_above_ma": bool(close.iloc[-1] > moving_average),
    }

    if "volume" in bars.columns:
        volume = bars["volume"].dropna()
        if len(volume) >= 2 and volume.iloc[-1] > 0:
            volume_window = min(_int_condition_value(rule.entry_condition.get("volume_window"), 5), len(volume) - 1)
            baseline = volume.iloc[-volume_window - 1:-1].mean()
            if baseline > 0:
                features["volume_ratio"] = float(volume.iloc[-1] / baseline)
    return features


def _window_from_rule(rule: ShadowRule, default: int) -> int:
    """从常见条件键推断近期收益率窗口。"""
    for key, value in rule.entry_condition.items():
        key_lower = str(key).lower()
        if "return" in key_lower or "momentum" in key_lower:
            parts = key_lower.replace("-", "_").split("_")
            for part in parts:
                if part.endswith("d") and part[:-1].isdigit():
                    return max(1, int(part[:-1]))
            return max(1, _int_condition_value(value, default))
    return default


def _feature_for_condition_key(key: str) -> str | None:
    """将稀疏/自由格式的入场条件键映射到扫描器特征。"""
    key_lower = str(key).lower()
    if key_lower in {"market", "ma_window", "volume_window"}:
        return None
    if "above_ma" in key_lower or "price_above" in key_lower or "close_gt_ma" in key_lower:
        return "price_above_ma"
    if "volume" in key_lower or "turnover" in key_lower:
        return "volume_ratio"
    if "return" in key_lower or "momentum" in key_lower or "roc" in key_lower:
        return "momentum"
    return None


def _compare(value: float | bool, condition: Any) -> bool:
    """将特征值与标量或 ``(op, threshold)`` 规则进行比较。"""
    if isinstance(value, bool):
        if isinstance(condition, (tuple, list)) and len(condition) >= 2:
            condition = condition[1]
        if isinstance(condition, str):
            return value == (condition.strip().lower() not in {"false", "0", "no"})
        return value == bool(condition)

    if isinstance(condition, (tuple, list)) and len(condition) >= 2:
        op, threshold = str(condition[0]), _to_float(condition[1])
    else:
        op, threshold = ">=", _to_float(condition)

    if threshold is None:
        return True
    if op in {">", "gt"}:
        return value > threshold
    if op in {">=", "gte", "ge"}:
        return value >= threshold
    if op in {"<", "lt"}:
        return value < threshold
    if op in {"<=", "lte", "le"}:
        return value <= threshold
    if op in {"==", "=", "eq"}:
        return value == threshold
    if op in {"!=", "<>", "ne"}:
        return value != threshold
    return True


def _int_condition_value(condition: Any, default: int) -> int:
    """从标量或元组条件中提取正整数。"""
    if isinstance(condition, (tuple, list)) and len(condition) >= 2:
        condition = condition[1]
    try:
        return max(1, int(condition))
    except (TypeError, ValueError):
        return default


def _to_float(value: Any) -> float | None:
    """尽力进行数值解析，用于规则阈值。"""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
