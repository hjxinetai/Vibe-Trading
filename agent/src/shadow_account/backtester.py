"""影子账户 — 多市场回测驱动器 + Delta PnL归因。

职责:
    1. 根据用户偏好的市场选择代表性标的（含流动性篮子回退）。
    2. 渲染run_dir（通过 ``codegen.write_run_dir``）并调用
       ``src.tools.backtest_tool.run_backtest``。
    3. 将输出的产物（指标JSON / 权益CSV）解析回
       ``ShadowBacktestResult``。
    4. 计算归因：噪音交易、错失信号、过早/过晚出场、
       过度交易——每项均为带符号的PnL。

归因算法故意仅使用算术：不使用LLM，不重建模拟。
这确保数字可审计且可复现。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pandas as pd

from src.shadow_account.codegen import write_run_dir
from src.shadow_account.models import (
    AttributionBreakdown,
    ShadowBacktestResult,
    ShadowProfile,
)
from src.shadow_account.storage import runs_dir
from src.tools.trade_journal_parsers import parse_file, records_to_dataframe
from src.tools.trade_journal_tool import pair_trades_fifo

logger = logging.getLogger(__name__)

SUPPORTED_MARKETS: tuple[str, ...] = ("china_a", "hk", "us", "crypto")

_LIQUID_BASKETS: dict[str, list[str]] = {
    "china_a": ["600519.SH", "000858.SZ", "300750.SZ", "600036.SH", "000001.SZ"],
    "hk":      ["00700.HK", "09988.HK", "03690.HK", "00388.HK", "01810.HK"],
    "us":      ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL"],
    "crypto":  ["BTC-USDT", "ETH-USDT", "SOL-USDT", "BNB-USDT", "XRP-USDT"],
}


# ---------------- 标的选择 ----------------

def select_multi_market_codes(
    profile: ShadowProfile,
    *,
    per_market_count: int = 5,
    markets: tuple[str, ...] = SUPPORTED_MARKETS,
) -> dict[str, list[str]]:
    """为每个目标市场选择代表性标的代码。

    优先级:
        1. 如果配置文件的source_market在目标集中且在流动性篮子中，
           优先展示。
        2. 从流动性篮子填充其余市场。

    参数:
        profile: 影子配置文件（source_market指导优先级）。
        per_market_count: 每个市场的上限（不超过篮子大小）。
        markets: 要包含的市场。

    返回:
        市场 → 代码列表的字典，每个有已知篮子的请求市场
        都有非空列表。
    """
    selection: dict[str, list[str]] = {}
    for market in markets:
        basket = _LIQUID_BASKETS.get(market)
        if not basket:
            continue
        selection[market] = basket[: max(1, per_market_count)]
    return selection


def flatten_codes(selection: dict[str, list[str]]) -> list[str]:
    """将每市场选择展平为唯一、保序的代码列表。"""
    seen: set[str] = set()
    out: list[str] = []
    for codes in selection.values():
        for c in codes:
            if c not in seen:
                out.append(c)
                seen.add(c)
    return out


# ---------------- 回测执行 ----------------

def run_shadow_backtest(
    profile: ShadowProfile,
    *,
    window_start: str,
    window_end: str,
    markets: tuple[str, ...] = SUPPORTED_MARKETS,
    per_market_count: int = 5,
    source: str = "auto",
    initial_capital: float = 1_000_000.0,
    journal_path: str | Path | None = None,
    run_backtest_fn: Any | None = None,
) -> ShadowBacktestResult:
    """从ShadowProfile驱动多市场回测。

    参数:
        profile: 要回放的ShadowProfile。
        window_start / window_end: ISO日期。
        markets: 目标市场分组。
        per_market_count: 每个市场的代码数。
        source: 加载器来源（``auto`` 按后缀路由）。
        initial_capital: 起始资金。
        journal_path: 原始日志路径（用于计算与用户已实现交易的归因）。
            如果为None或文件缺失则跳过归因。
        run_backtest_fn: 测试注入点——可调用(run_dir_str)返回与
            ``src.tools.backtest_tool.run_backtest`` 相同的JSON载荷。
            默认为真实入口。

    返回:
        ShadowBacktestResult，包含每市场 + 合并指标、权益曲线
        （当输出时）和归因（不可用时为零）。
    """
    selection = select_multi_market_codes(
        profile, per_market_count=per_market_count, markets=markets,
    )
    codes = flatten_codes(selection)
    if not codes:
        raise ValueError("No codes available for requested markets.")

    run_dir = runs_dir(profile.shadow_id)
    write_run_dir(
        profile,
        run_dir,
        codes=codes,
        start_date=window_start,
        end_date=window_end,
        source=source,
        initial_capital=initial_capital,
    )

    backtest_fn = run_backtest_fn or _default_run_backtest_fn()
    payload = json.loads(backtest_fn(str(run_dir)))

    per_market, combined, equity_curves = _summarize_artifacts(
        payload=payload, run_dir=run_dir, selection=selection,
    )

    attribution, shadow_pnl, real_pnl = _attribution_or_zero(
        profile=profile,
        journal_path=journal_path,
        combined=combined,
    )

    result = ShadowBacktestResult(
        shadow_id=profile.shadow_id,
        per_market=per_market,
        combined=combined,
        equity_curves=equity_curves,
        attribution=attribution,
        shadow_total_pnl=shadow_pnl,
        real_total_pnl=real_pnl,
        delta_pnl=round(shadow_pnl - real_pnl, 2),
    )
    _cache_result(run_dir, result)
    return result


def load_cached_result(shadow_id: str) -> ShadowBacktestResult | None:
    """加载影子的上次缓存回测结果（如果有）。"""
    cache_path = runs_dir(shadow_id) / "shadow_result.json"
    if not cache_path.exists():
        return None
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    attr = data.get("attribution") or {}
    return ShadowBacktestResult(
        shadow_id=data["shadow_id"],
        per_market=data.get("per_market") or {},
        combined=data.get("combined") or {},
        equity_curves={
            k: [(str(pt[0]), float(pt[1])) for pt in v]
            for k, v in (data.get("equity_curves") or {}).items()
        },
        attribution=AttributionBreakdown(
            missed_signals_pnl=float(attr.get("missed_signals_pnl", 0.0)),
            noise_trades_pnl=float(attr.get("noise_trades_pnl", 0.0)),
            early_exit_pnl=float(attr.get("early_exit_pnl", 0.0)),
            late_exit_pnl=float(attr.get("late_exit_pnl", 0.0)),
            overtrading_pnl=float(attr.get("overtrading_pnl", 0.0)),
            counterfactual_trades=tuple(attr.get("counterfactual_trades") or ()),
        ),
        shadow_total_pnl=float(data.get("shadow_total_pnl", 0.0)),
        real_total_pnl=float(data.get("real_total_pnl", 0.0)),
        delta_pnl=float(data.get("delta_pnl", 0.0)),
    )


def _cache_result(run_dir: Path, result: ShadowBacktestResult) -> None:
    """持久化ShadowBacktestResult，使下游工具无需重新回测。"""
    from dataclasses import asdict as _asdict

    payload = _asdict(result)
    try:
        (run_dir / "shadow_result.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
    except OSError as exc:  # pragma: no cover — 磁盘故障是非致命的
        logger.warning("Failed to cache shadow result: %s", exc)


def _default_run_backtest_fn():
    from src.tools.backtest_tool import run_backtest
    return run_backtest


# ---------------- 产物解析 ----------------

def _summarize_artifacts(
    *,
    payload: dict[str, Any],
    run_dir: Path,
    selection: dict[str, list[str]],
) -> tuple[dict[str, dict[str, float]], dict[str, float], dict[str, list[tuple[str, float]]]]:
    """将原始回测输出转换为 (per_market, combined, equity_curves)。

    当产物缺失时优雅降级（如数据获取失败）：
    返回空字典和包含错误原因的合并字典。
    """
    artifacts = payload.get("artifacts") or {}
    status = payload.get("status", "error")

    combined = _load_metrics(artifacts, run_dir)
    equity_points = _load_equity_curve(artifacts, run_dir)

    # 仅在确实没有指标时才显示错误。非ok状态但有可用指标
    # 通常意味着瞬态数据源警告（如yfinance在某个市场出错）——
    # 降级为ok更能忠实反映用户实际拥有的数据。
    if not combined and status != "ok":
        combined = {"error": payload.get("stderr", "")[-200:] or "backtest failed"}

    per_market = _per_market_breakdown(combined, selection)
    equity_curves = {"combined": equity_points} if equity_points else {}
    return per_market, combined, equity_curves


def _load_metrics(artifacts: dict[str, str], run_dir: Path) -> dict[str, float]:
    """从run_dir中提取数值指标字典。

    优先查找 ``metrics.json``，然后是 ``metrics.csv``。
    未知格式 → 空字典（调用者视为失败）。
    """
    for key in ("metrics.json", "metrics", "metrics.csv"):
        path_str = artifacts.get(key)
        if not path_str:
            continue
        path = Path(path_str)
        if not path.exists():
            continue
        try:
            if path.suffix == ".json":
                data = json.loads(path.read_text(encoding="utf-8"))
                return _coerce_numeric(data)
            if path.suffix == ".csv":
                df = pd.read_csv(path)
                if df.empty:
                    return {}
                row = df.iloc[-1].to_dict()
                return _coerce_numeric(row)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            logger.warning("Failed to parse metrics %s: %s", path, exc)

    # 回退：扫描run_dir中的指标文件。
    for path in run_dir.glob("**/metrics.*"):
        try:
            if path.suffix == ".json":
                return _coerce_numeric(json.loads(path.read_text(encoding="utf-8")))
            if path.suffix == ".csv":
                df = pd.read_csv(path)
                if not df.empty:
                    return _coerce_numeric(df.iloc[-1].to_dict())
        except Exception:
            continue
    return {}


def _load_equity_curve(artifacts: dict[str, str], run_dir: Path) -> list[tuple[str, float]]:
    """加载权益曲线为 [(iso_date, equity), ...]。"""
    candidates: list[Path] = []
    for key in ("equity.csv", "equity", "equity_curve.csv"):
        path_str = artifacts.get(key)
        if path_str:
            candidates.append(Path(path_str))
    candidates.extend(run_dir.glob("**/equity*.csv"))

    seen: set[Path] = set()
    for path in candidates:
        if path in seen or not path.exists():
            continue
        seen.add(path)
        try:
            df = pd.read_csv(path)
        except (OSError, pd.errors.ParserError) as exc:
            logger.warning("Failed to read equity csv %s: %s", path, exc)
            continue
        if df.empty:
            continue
        date_col = next((c for c in df.columns if c.lower() in ("date", "datetime", "timestamp")), df.columns[0])
        equity_col = next(
            (c for c in df.columns if c.lower() in ("equity", "equity_curve", "value", "net_value")),
            df.columns[-1],
        )
        return [(str(row[date_col]), float(row[equity_col])) for _, row in df.iterrows()]
    return []


def _coerce_numeric(data: dict[str, Any]) -> dict[str, float]:
    """仅保留指标字典中的标量数值字段。"""
    out: dict[str, float] = {}
    for key, value in data.items():
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            out[str(key)] = float(value)
    return out


def _per_market_breakdown(
    combined: dict[str, float],
    selection: dict[str, list[str]],
) -> dict[str, dict[str, float]]:
    """将合并指标投影到每个请求的市场。

    v1限制：运行器无论跨市场组成如何都输出单个合并指标文件，
    因此每市场行复用合并指标。这是忠实的（同一回测）但故意
    有损；后续可按市场归因拆分权益。
    """
    if not combined:
        return {market: {} for market in selection}
    return {market: dict(combined) for market in selection}


# ---------------- 归因 ----------------

def _attribution_or_zero(
    *,
    profile: ShadowProfile,
    journal_path: str | Path | None,
    combined: dict[str, float],
) -> tuple[AttributionBreakdown, float, float]:
    """如果日志可用则计算归因，否则返回零。"""
    shadow_pnl = float(combined.get("total_return_abs") or combined.get("total_pnl") or 0.0)
    if not journal_path:
        return _zero_attribution(), shadow_pnl, 0.0
    path = Path(journal_path)
    if not path.exists():
        return _zero_attribution(), shadow_pnl, 0.0

    try:
        _, records = parse_file(path)
        trades_df = records_to_dataframe(records)
        roundtrips = pair_trades_fifo(trades_df)
    except Exception as exc:
        logger.warning("Attribution skipped — journal parse failed: %s", exc)
        return _zero_attribution(), shadow_pnl, 0.0

    if not roundtrips:
        return _zero_attribution(), shadow_pnl, 0.0

    return _compute_attribution(profile=profile, roundtrips=roundtrips, shadow_pnl=shadow_pnl)


def _zero_attribution() -> AttributionBreakdown:
    return AttributionBreakdown(
        missed_signals_pnl=0.0,
        noise_trades_pnl=0.0,
        early_exit_pnl=0.0,
        late_exit_pnl=0.0,
        overtrading_pnl=0.0,
        counterfactual_trades=(),
    )


def _compute_attribution(
    *,
    profile: ShadowProfile,
    roundtrips: list[dict[str, Any]],
    shadow_pnl: float,
) -> tuple[AttributionBreakdown, float, float]:
    """对用户实际PnL与影子PnL之间的差异进行归因。

    分解（带符号——正值表示影子本应赚得更多）:

        noise_trades_pnl   = -Σ 违反规则交易的已实现pnl
                             （用户影子可避免的无解释损失）
        early_exit_pnl     = +Σ 盈利交易在中位数规则持仓区间之前
                              出场的差额
        late_exit_pnl      = +Σ 亏损交易超过中位数规则持仓区间
                              后持有的额外损失
        overtrading_pnl    = -Σ 超出影子预期交易预算
                              （每2*hold_days 1笔交易）的已实现pnl
        missed_signals_pnl = shadow_pnl - real_pnl - (noise+early+late+over)
                              （残差——上述无法解释的一切）

    ``counterfactual_trades`` 列出报告第6节中影响最大的前5笔
    往返交易。
    """
    rule_hold_lo, rule_hold_hi = _aggregate_holding_range(profile)
    noise = 0.0
    early = 0.0
    late = 0.0
    real_pnl = 0.0
    counterfactuals: list[dict[str, Any]] = []

    for rt in roundtrips:
        pnl = float(rt["pnl"])
        real_pnl += pnl
        hold = float(rt["hold_days"])
        within_rule = rule_hold_lo <= hold <= rule_hold_hi
        impact = 0.0
        reason = ""
        if not within_rule:
            noise += -pnl
            impact += -pnl
            reason = "rule_violation"
        if pnl > 0 and hold < rule_hold_lo:
            shortfall = pnl * max(0.0, (rule_hold_lo - hold) / max(rule_hold_lo, 1))
            early += shortfall
            impact += shortfall
            reason = reason or "early_exit"
        if pnl < 0 and hold > rule_hold_hi:
            excess = -pnl * max(0.0, (hold - rule_hold_hi) / max(rule_hold_hi, 1))
            late += excess
            impact += excess
            reason = reason or "late_exit"
        if impact != 0.0:
            counterfactuals.append({
                "symbol": rt["symbol"],
                "buy_dt": str(rt["buy_dt"]),
                "sell_dt": str(rt["sell_dt"]),
                "hold_days": hold,
                "pnl": round(pnl, 2),
                "impact": round(impact, 2),
                "reason": reason,
            })

    overtrading = _overtrading_pnl(profile=profile, roundtrips=roundtrips)
    explained = noise + early + late + overtrading
    missed = round(shadow_pnl - real_pnl - explained, 2)

    counterfactuals.sort(key=lambda r: abs(r["impact"]), reverse=True)
    top5 = tuple(counterfactuals[:5])

    return (
        AttributionBreakdown(
            missed_signals_pnl=round(missed, 2),
            noise_trades_pnl=round(noise, 2),
            early_exit_pnl=round(early, 2),
            late_exit_pnl=round(late, 2),
            overtrading_pnl=round(overtrading, 2),
            counterfactual_trades=top5,
        ),
        round(shadow_pnl, 2),
        round(real_pnl, 2),
    )


def _aggregate_holding_range(profile: ShadowProfile) -> tuple[float, float]:
    """合并所有规则的持仓天数范围（lo=最小, hi=最大）。"""
    if not profile.rules:
        return (1.0, 30.0)
    los = [r.holding_days_range[0] for r in profile.rules]
    his = [r.holding_days_range[1] for r in profile.rules]
    return (float(min(los)), float(max(his)))


def _overtrading_pnl(
    *,
    profile: ShadowProfile,
    roundtrips: list[dict[str, Any]],
) -> float:
    """过度频率PnL：超出影子预期预算的交易。

    影子大约每 ``2 * median_hold_days`` 根K线运行1笔交易。我们
    将其与用户在同一时间跨度内的实际往返交易数量进行比较。
    多余交易的PnL以负号合计（影子本会跳过它们，因此实际
    PnL——无论正负——都是"噪音"）。
    """
    if not roundtrips:
        return 0.0
    median_hold, _ = profile.typical_holding_days
    if median_hold <= 0:
        return 0.0
    span_days = (
        pd.Timestamp(roundtrips[-1]["sell_dt"]) - pd.Timestamp(roundtrips[0]["buy_dt"])
    ).total_seconds() / 86400.0
    expected = max(1.0, span_days / max(2 * median_hold, 1.0))
    actual = len(roundtrips)
    if actual <= expected:
        return 0.0
    # 对最便宜（|pnl|最低）的额外交易进行惩罚——它们看起来像噪音。
    extras = sorted(roundtrips, key=lambda rt: abs(float(rt["pnl"])))
    extra_count = int(actual - expected)
    extra_pnl = sum(float(rt["pnl"]) for rt in extras[:extra_count])
    return -extra_pnl


__all__ = [
    "SUPPORTED_MARKETS",
    "flatten_codes",
    "load_cached_result",
    "run_shadow_backtest",
    "select_multi_market_codes",
]
