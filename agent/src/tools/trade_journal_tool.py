"""交易日志分析工具。

解析券商 CSV/Excel 导出文件并生成：
  - profile（画像）：持仓天数、交易频率、胜率、盈亏比、累计盈亏、
    最大回撤、热门标的、市场/时段分布
  - behavior（行为，Phase 4b）：处置效应、过度交易、追涨、锚定效应
    — 每项均带严重程度 + 数值证据

策略提取 → 回测桥接尚待完成（Phase 4c）。
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict, deque
from typing import Any

import pandas as pd

from src.agent.tools import BaseTool
from src.tools.path_utils import safe_user_path
from src.tools.trade_journal_parsers import (
    parse_file,
    records_to_dataframe,
)

logger = logging.getLogger(__name__)

_ALLOWED_EXT = {".csv", ".xlsx", ".xls"}


def pair_trades_fifo(df: pd.DataFrame) -> list[dict[str, Any]]:
    """使用 FIFO 按标的配对买卖，计算每笔往返交易的盈亏。

    Args:
        df: 标准化 DataFrame（按 datetime 排序）。

    Returns:
        字典列表：symbol、buy_dt、sell_dt、qty、buy_price、sell_price、
        hold_days、pnl、pnl_pct。未匹配的头寸被忽略。
    """
    queues: dict[str, deque] = defaultdict(deque)
    roundtrips: list[dict[str, Any]] = []

    for row in df.itertuples(index=False):
        if row.side == "buy":
            queues[row.symbol].append({
                "dt": row.datetime,
                "qty": row.quantity,
                "price": row.price,
                "fee": row.fee,
            })
            continue

        # 卖出：与最早的买入匹配
        remaining = row.quantity
        q = queues[row.symbol]
        while remaining > 1e-9 and q:
            lot = q[0]
            take = min(lot["qty"], remaining)
            hold = (row.datetime - lot["dt"]).total_seconds() / 86400.0
            gross = (row.price - lot["price"]) * take
            # 按比例分摊手续费
            buy_fee = lot["fee"] * (take / lot["qty"]) if lot["qty"] else 0.0
            sell_fee = row.fee * (take / row.quantity) if row.quantity else 0.0
            pnl = gross - buy_fee - sell_fee
            cost = lot["price"] * take
            pnl_pct = pnl / cost if cost else 0.0
            roundtrips.append({
                "symbol": row.symbol,
                "buy_dt": lot["dt"],
                "sell_dt": row.datetime,
                "qty": take,
                "buy_price": lot["price"],
                "sell_price": row.price,
                "hold_days": round(hold, 2),
                "pnl": round(pnl, 2),
                "pnl_pct": round(pnl_pct, 4),
            })
            lot["qty"] -= take
            remaining -= take
            if lot["qty"] <= 1e-9:
                q.popleft()
    return roundtrips


def _safe_div(a: float, b: float) -> float:
    return float(a) / float(b) if b else 0.0


def _compute_profile(df: pd.DataFrame) -> dict[str, Any]:
    """构建交易画像字典。

    Args:
        df: 标准化 DataFrame（datetime 已解析并排序）。

    Returns:
        包含 avg_holding_days、trade_frequency_per_week、win_rate、
        profit_loss_ratio、total_pnl、max_drawdown、top_symbols、
        market_distribution、hourly_distribution、roundtrips_sample 的字典。
    """
    if df.empty:
        return {"error": "empty trade journal"}

    rts = pair_trades_fifo(df)
    rts_df = pd.DataFrame(rts)

    total_trades = len(df)
    span_days = max(1, (df["datetime"].max() - df["datetime"].min()).days)
    freq_per_week = round(total_trades / span_days * 7, 2)

    if not rts_df.empty:
        wins = rts_df[rts_df["pnl"] > 0]
        losses = rts_df[rts_df["pnl"] < 0]
        avg_win = wins["pnl"].mean() if len(wins) else 0.0
        avg_loss = losses["pnl"].mean() if len(losses) else 0.0
        win_rate = round(len(wins) / len(rts_df), 4)
        pnl_ratio = round(_safe_div(avg_win, abs(avg_loss)), 2) if avg_loss else float("inf") if avg_win else 0.0
        avg_hold = round(rts_df["hold_days"].mean(), 2)
        total_pnl = round(rts_df["pnl"].sum(), 2)
        # 累计盈亏 → 最大回撤
        cum = rts_df.sort_values("sell_dt")["pnl"].cumsum()
        running_max = cum.cummax()
        drawdown = (cum - running_max).min()
        max_drawdown = round(float(drawdown), 2) if pd.notna(drawdown) else 0.0
    else:
        win_rate = pnl_ratio = avg_hold = total_pnl = max_drawdown = 0.0

    top_symbols = (
        df.groupby("symbol")
        .agg(trades=("symbol", "count"), total_amount=("amount", "sum"))
        .sort_values("total_amount", ascending=False)
        .head(10)
        .round(2)
        .reset_index()
        .to_dict(orient="records")
    )

    market_dist = df["market"].value_counts().to_dict()
    hourly_dist = df["datetime"].dt.hour.value_counts().sort_index().to_dict()
    hourly_dist = {int(h): int(c) for h, c in hourly_dist.items()}

    sample = rts_df.head(5).copy()
    if not sample.empty:
        sample["buy_dt"] = sample["buy_dt"].astype(str)
        sample["sell_dt"] = sample["sell_dt"].astype(str)
        roundtrips_sample = sample.to_dict(orient="records")
    else:
        roundtrips_sample = []

    return {
        "total_trades": total_trades,
        "total_roundtrips": len(rts_df),
        "avg_holding_days": avg_hold,
        "trade_frequency_per_week": freq_per_week,
        "win_rate": win_rate,
        "profit_loss_ratio": pnl_ratio,
        "total_pnl": total_pnl,
        "max_drawdown": max_drawdown,
        "top_symbols": top_symbols,
        "market_distribution": market_dist,
        "hourly_distribution": hourly_dist,
        "roundtrips_sample": roundtrips_sample,
    }


def _severity(score: float, thresholds: tuple[float, float]) -> str:
    """根据 (中阈值, 高阈值) 将数值分数映射为 low/medium/high。"""
    med, high = thresholds
    if score >= high:
        return "high"
    if score >= med:
        return "medium"
    return "low"


def _disposition_effect(rts_df: pd.DataFrame) -> dict[str, Any]:
    """检测处置效应：持有亏损头寸的时间长于盈利头寸。

    指标 = avg_loss_hold / avg_win_hold。比率 > 1 表示用户持有亏损头寸
    的时间比盈利头寸更长 — 典型的处置偏差。
    """
    if rts_df.empty:
        return {"severity": "low", "evidence": "no closed roundtrips"}
    wins = rts_df[rts_df["pnl"] > 0]
    losses = rts_df[rts_df["pnl"] < 0]
    if wins.empty or losses.empty:
        return {
            "severity": "low",
            "evidence": "not enough winners and losers to compare holding times",
        }
    win_hold = float(wins["hold_days"].mean())
    loss_hold = float(losses["hold_days"].mean())
    ratio = loss_hold / win_hold if win_hold > 0 else float("inf")
    severity = _severity(ratio, (1.2, 1.5))
    return {
        "severity": severity,
        "ratio_loss_to_win_hold": round(ratio, 2),
        "avg_winner_hold_days": round(win_hold, 2),
        "avg_loser_hold_days": round(loss_hold, 2),
        "evidence": (
            f"Losing roundtrips held {loss_hold:.1f}d vs winning "
            f"{win_hold:.1f}d (ratio {ratio:.2f}). "
            + ("Classic disposition pattern." if severity == "high"
               else "Mild hold-losers-longer tendency." if severity == "medium"
               else "Hold times roughly symmetric.")
        ),
    }


def _overtrading(df: pd.DataFrame, rts_df: pd.DataFrame) -> dict[str, Any]:
    """检测过度交易：高活跃日的盈亏更差。

    将交易日按交易量分为上四分位（繁忙）和下四分位（安静），
    然后比较卖出日落在各分组的往返交易实际盈亏。
    """
    if df.empty or rts_df.empty:
        return {"severity": "low", "evidence": "insufficient data"}

    daily_trades = df.groupby(df["datetime"].dt.date).size()
    if len(daily_trades) < 4:
        return {"severity": "low", "evidence": "fewer than 4 trading days"}

    busy_cut = daily_trades.quantile(0.75)
    quiet_cut = daily_trades.quantile(0.25)
    busy_days = set(daily_trades[daily_trades >= busy_cut].index)
    quiet_days = set(daily_trades[daily_trades <= quiet_cut].index)

    rts_df = rts_df.copy()
    rts_df["sell_date"] = pd.to_datetime(rts_df["sell_dt"]).dt.date
    busy_pnl = rts_df[rts_df["sell_date"].isin(busy_days)]["pnl"]
    quiet_pnl = rts_df[rts_df["sell_date"].isin(quiet_days)]["pnl"]
    if busy_pnl.empty or quiet_pnl.empty:
        return {"severity": "low", "evidence": "roundtrips not spread across busy/quiet days"}

    busy_avg = float(busy_pnl.mean())
    quiet_avg = float(quiet_pnl.mean())

    # 严重程度规则：繁忙日盈亏必须明显差于安静日
    gap = quiet_avg - busy_avg
    base = abs(quiet_avg) if quiet_avg != 0 else 1.0
    severity = _severity(gap / base, (0.3, 1.0)) if busy_avg < quiet_avg else "low"

    return {
        "severity": severity,
        "busy_day_avg_pnl": round(busy_avg, 2),
        "quiet_day_avg_pnl": round(quiet_avg, 2),
        "busy_day_trade_threshold": round(float(busy_cut), 1),
        "evidence": (
            f"On busy days (≥{busy_cut:.0f} trades) avg PnL {busy_avg:+.0f}; "
            f"on quiet days (≤{quiet_cut:.0f}) avg PnL {quiet_avg:+.0f}. "
            + ("High activity hurts returns." if severity == "high"
               else "Some drag from busy-day trading." if severity == "medium"
               else "Activity level does not materially hurt PnL.")
        ),
    }


def _chasing_momentum(df: pd.DataFrame) -> dict[str, Any]:
    """检测追涨：买入集中在同一标的价格近期上涨之后。

    对于每笔买入，查看用户在该标的的最近 3 笔交易。如果价格呈上涨趋势
    （最后一笔交易价格比倒数第三笔高 > 3%），则将该买入计为追涨。
    追涨买入比例 → 严重程度。
    """
    buys = df[df["side"] == "buy"].sort_values(["symbol", "datetime"]).copy()
    if buys.empty:
        return {"severity": "low", "evidence": "no buys"}

    buys["prev3_price"] = buys.groupby("symbol")["price"].shift(3)
    matured = buys.dropna(subset=["prev3_price"])
    if matured.empty:
        return {
            "severity": "low",
            "evidence": "not enough repeat buys per symbol to evaluate chasing",
        }
    chased = matured[matured["price"] > matured["prev3_price"] * 1.03]
    ratio = len(chased) / len(matured)
    severity = _severity(ratio, (0.4, 0.6))
    return {
        "severity": severity,
        "chase_ratio": round(ratio, 3),
        "buys_evaluated": int(len(matured)),
        "evidence": (
            f"{len(chased)}/{len(matured)} buys ({ratio:.0%}) came after a >3% "
            "price run-up in the same symbol. "
            + ("Strong chasing pattern." if severity == "high"
               else "Some chasing tendency." if severity == "medium"
               else "No clear chasing bias.")
        ),
    }


def _anchoring(df: pd.DataFrame) -> dict[str, Any]:
    """检测价格锚定：重复交易集中在狭窄的价格区间。

    对于每个交易次数 ≥5 的标的，计算 σ(price)/mean(price)。低比率
    （<0.05）表示用户持续在同一价格区域交易，暗示他们锚定于某个参考
    价格而非对行情变化做出反应。
    """
    grouped = df.groupby("symbol")
    rows: list[dict[str, Any]] = []
    for sym, sub in grouped:
        if len(sub) < 5:
            continue
        mean = float(sub["price"].mean())
        std = float(sub["price"].std())
        if mean == 0:
            continue
        cv = std / mean
        rows.append({"symbol": sym, "trades": len(sub), "mean_price": round(mean, 2), "cv": round(cv, 4)})

    if not rows:
        return {"severity": "low", "evidence": "no symbol has ≥5 trades to evaluate anchoring"}

    anchored = [r for r in rows if r["cv"] < 0.05]
    ratio = len(anchored) / len(rows)
    severity = _severity(ratio, (0.33, 0.66))
    return {
        "severity": severity,
        "anchored_symbol_ratio": round(ratio, 3),
        "symbols_evaluated": len(rows),
        "anchored_symbols": anchored[:5],
        "evidence": (
            f"{len(anchored)}/{len(rows)} frequently-traded symbols stayed in a "
            "narrow price band (CV<5%). "
            + ("Strong anchoring — repeated trades at the same price." if severity == "high"
               else "Some anchoring on select symbols." if severity == "medium"
               else "Prices vary naturally across repeat trades.")
        ),
    }


def _compute_behavior(df: pd.DataFrame) -> dict[str, Any]:
    """运行全部 4 项行为诊断。

    Args:
        df: 标准化 DataFrame（按 datetime 排序）。

    Returns:
        包含 disposition_effect / overtrading / chasing_momentum /
        anchoring 键的字典，每项为 {severity, evidence, ...metrics}。
    """
    if df.empty:
        return {"error": "empty trade journal"}
    rts_df = pd.DataFrame(pair_trades_fifo(df))
    return {
        "disposition_effect": _disposition_effect(rts_df),
        "overtrading": _overtrading(df, rts_df),
        "chasing_momentum": _chasing_momentum(df),
        "anchoring": _anchoring(df),
    }


def _apply_filter(df: pd.DataFrame, expr: str) -> pd.DataFrame:
    """按简单表达式过滤 DataFrame。

    支持：
        - "YYYY-MM to YYYY-MM" 或 "YYYY-MM-DD to YYYY-MM-DD"（日期范围）
        - "symbol=XXX"（精确匹配）
        - "market=china_a|us|hk|crypto"

    Args:
        df: 标准化 DataFrame。
        expr: 过滤表达式。

    Returns:
        过滤后的 DataFrame（可能为空）。
    """
    expr = expr.strip()
    if not expr:
        return df

    if " to " in expr:
        try:
            lo_raw, hi_raw = (p.strip() for p in expr.split(" to ", 1))
            lo = pd.to_datetime(lo_raw)
            hi = pd.to_datetime(hi_raw) + pd.Timedelta(days=1)
            return df[(df["datetime"] >= lo) & (df["datetime"] < hi)]
        except Exception as exc:
            logger.warning("filter date parse failed: %s", exc)
            return df

    if "=" in expr:
        key, val = (p.strip() for p in expr.split("=", 1))
        if key in df.columns:
            return df[df[key].astype(str).str.upper() == val.upper()]
    return df


def analyze_trade_journal(file_path: str, analysis_type: str = "full", filter_expr: str = "") -> str:
    """解析交易日志并返回 JSON 分析结果。

    Args:
        file_path: CSV/Excel 文件路径。
        analysis_type: "full" | "profile" | "behavior" | "strategy"。
            "profile" 和 "behavior" 已完整实现；"strategy" 仍返回
            Phase 4c 占位符。
        filter_expr: 可选过滤器。示例："2026-01 to 2026-03"、
            "symbol=600519.SH"、"market=china_a"。

    Returns:
        JSON 字符串。键：status、file、format_detected、total_records、
        date_range、market、profile / behavior（适用时）。
    """
    try:
        path = safe_user_path(file_path)
    except ValueError as exc:
        return json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False)
    if not path.exists():
        return json.dumps({"status": "error", "error": f"File not found: {file_path}"}, ensure_ascii=False)
    if path.suffix.lower() not in _ALLOWED_EXT:
        return json.dumps(
            {"status": "error", "error": f"Unsupported extension {path.suffix}. Expected .csv/.xlsx/.xls"},
            ensure_ascii=False,
        )

    try:
        fmt, records = parse_file(path)
    except (ValueError, FileNotFoundError) as exc:
        return json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False)

    if not records:
        return json.dumps(
            {"status": "error", "error": "No trade records parsed"}, ensure_ascii=False
        )

    df = records_to_dataframe(records)
    filtered = _apply_filter(df, filter_expr)

    result: dict[str, Any] = {
        "status": "ok",
        "file": path.name,
        "format_detected": fmt,
        "total_records": len(filtered),
        "date_range": _format_range(filtered),
        "symbols_count": int(filtered["symbol"].nunique()) if not filtered.empty else 0,
        "market": _pick_dominant_market(filtered),
    }
    if filter_expr:
        result["filter_applied"] = filter_expr

    if analysis_type in {"full", "profile"}:
        result["profile"] = _compute_profile(filtered)

    if analysis_type in {"full", "behavior"}:
        result["behavior"] = _compute_behavior(filtered)

    if analysis_type in {"full", "strategy"}:
        result["strategy_features"] = {
            "status": "pending",
            "note": "Strategy extraction → backtest bridging lands in Phase 4c.",
        }

    return json.dumps(result, ensure_ascii=False, default=str)


def _format_range(df: pd.DataFrame) -> str:
    """返回 'YYYY-MM-DD ~ YYYY-MM-DD' 或空字符串。"""
    if df.empty:
        return ""
    return f"{df['datetime'].min().date()} ~ {df['datetime'].max().date()}"


def _pick_dominant_market(df: pd.DataFrame) -> str:
    """返回交易量最大的市场；df 为空时返回空字符串。"""
    if df.empty:
        return ""
    return df["market"].value_counts().idxmax()


class TradeJournalTool(BaseTool):
    """交易日志分析工具（通过自动发现注册）。"""

    name = "analyze_trade_journal"
    description = (
        "Analyze a user's trade journal (CSV/Excel broker export). "
        "Parses 同花顺/东方财富/富途/generic formats. Returns: "
        "(1) trading profile — holding days, frequency, win rate, PnL ratio, "
        "top symbols, market/hourly distribution; "
        "(2) behavior diagnostics — disposition effect, overtrading, chasing "
        "momentum, anchoring (each with severity + numeric evidence)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "file_path": {
                "type": "string",
                "description": "Path to the uploaded CSV/Excel file.",
            },
            "analysis_type": {
                "type": "string",
                "enum": ["full", "profile", "behavior", "strategy"],
                "description": "Which analysis to run. 'full' = profile (behavior/strategy are Phase 4b placeholders).",
                "default": "full",
            },
            "filter_expr": {
                "type": "string",
                "description": "Optional filter, e.g. '2026-01 to 2026-03', 'symbol=600519.SH', 'market=china_a'.",
                "default": "",
            },
        },
        "required": ["file_path"],
    }
    repeatable = True

    def execute(self, **kwargs: Any) -> str:
        return analyze_trade_journal(
            file_path=kwargs["file_path"],
            analysis_type=kwargs.get("analysis_type", "full"),
            filter_expr=kwargs.get("filter_expr", ""),
        )
