"""回测结果的统计验证。

三个独立工具：
  - 蒙特卡罗置换检验：策略是否显著优于随机？
  - 自助法 Sharpe 置信区间：风险调整收益有多稳定？
  - 滚动前进分析：绩效在不同时间窗口间是否一致？

用法：当 config["validation"] 存在时由 BaseEngine.run_backtest
自动调用，或直接对回测输出调用。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd

from backtest.models import TradeRecord


# ─── 蒙特卡罗置换检验 ───


def monte_carlo_test(
    trades: List[TradeRecord],
    initial_capital: float,
    n_simulations: int = 1000,
    seed: int = 42,
) -> Dict[str, Any]:
    """打乱交易盈亏顺序以检验路径显著性。

    零假设：观察到的 Sharpe / 最大回撤不优于
    相同交易的随机排序。

    Args:
        trades: 回测中完成的往返交易。
        initial_capital: 起始资金。
        n_simulations: 随机置换次数。
        seed: 随机种子，用于可重复性。

    Returns:
        包含 actual_sharpe、p_value_sharpe、actual_max_dd、
        p_value_max_dd、simulated_sharpes（百分位数）的字典。
    """
    if len(trades) < 3:
        return {"error": "need at least 3 trades", "p_value_sharpe": 1.0}

    pnls = np.array([t.pnl for t in trades])
    actual = _path_metrics(pnls, initial_capital)

    rng = np.random.default_rng(seed)
    sharpe_count = 0
    dd_count = 0
    sim_sharpes = []

    for _ in range(n_simulations):
        shuffled = rng.permutation(pnls)
        sim = _path_metrics(shuffled, initial_capital)
        sim_sharpes.append(sim["sharpe"])
        if sim["sharpe"] >= actual["sharpe"]:
            sharpe_count += 1
        if sim["max_dd"] >= actual["max_dd"]:  # 负值越少 = "越好"
            dd_count += 1

    sim_arr = np.array(sim_sharpes)
    return {
        "actual_sharpe": round(actual["sharpe"], 4),
        "actual_max_dd": round(actual["max_dd"], 4),
        "p_value_sharpe": round(sharpe_count / n_simulations, 4),
        "p_value_max_dd": round(dd_count / n_simulations, 4),
        "simulated_sharpe_mean": round(float(sim_arr.mean()), 4),
        "simulated_sharpe_std": round(float(sim_arr.std()), 4),
        "simulated_sharpe_p5": round(float(np.percentile(sim_arr, 5)), 4),
        "simulated_sharpe_p95": round(float(np.percentile(sim_arr, 95)), 4),
        "n_simulations": n_simulations,
        "n_trades": len(trades),
    }


def _path_metrics(pnls: np.ndarray, initial_capital: float) -> Dict[str, float]:
    """从盈亏序列计算 Sharpe 和最大回撤。"""
    equity = initial_capital + np.cumsum(pnls)
    returns = np.diff(equity) / equity[:-1] if len(equity) > 1 else np.array([0.0])
    std = returns.std()
    sharpe = float(returns.mean() / (std + 1e-10) * np.sqrt(252))
    peak = np.maximum.accumulate(equity)
    dd = (equity - peak) / np.where(peak > 0, peak, 1.0)
    max_dd = float(dd.min())
    return {"sharpe": sharpe, "max_dd": max_dd}


# ─── 自助法 Sharpe 置信区间 ───


def bootstrap_sharpe_ci(
    equity_curve: pd.Series,
    n_bootstrap: int = 1000,
    confidence: float = 0.95,
    bars_per_year: int = 252,
    seed: int = 42,
) -> Dict[str, Any]:
    """重采样日收益率以估计 Sharpe 置信区间。

    Args:
        equity_curve: 权益时间序列。
        n_bootstrap: 自助法采样次数。
        confidence: 置信水平（如 0.95 表示 95% 置信区间）。
        bars_per_year: 年化因子。
        seed: 随机种子。

    Returns:
        包含 observed_sharpe、ci_lower、ci_upper、median_sharpe、
        prob_positive（Sharpe > 0 的样本比例）的字典。
    """
    returns = equity_curve.pct_change().dropna().values
    if len(returns) < 5:
        return {"error": "need at least 5 return observations"}

    observed = _sharpe(returns, bars_per_year)

    rng = np.random.default_rng(seed)
    boot_sharpes = []
    for _ in range(n_bootstrap):
        sample = rng.choice(returns, size=len(returns), replace=True)
        boot_sharpes.append(_sharpe(sample, bars_per_year))

    arr = np.array(boot_sharpes)
    alpha = (1 - confidence) / 2
    lower = float(np.percentile(arr, alpha * 100))
    upper = float(np.percentile(arr, (1 - alpha) * 100))
    prob_pos = float(np.mean(arr > 0))

    return {
        "observed_sharpe": round(observed, 4),
        "ci_lower": round(lower, 4),
        "ci_upper": round(upper, 4),
        "median_sharpe": round(float(np.median(arr)), 4),
        "prob_positive": round(prob_pos, 4),
        "confidence": confidence,
        "n_bootstrap": n_bootstrap,
    }


def _sharpe(returns: np.ndarray, bars_per_year: int = 252) -> float:
    std = returns.std()
    return float(returns.mean() / (std + 1e-10) * np.sqrt(bars_per_year))


# ─── 滚动前进分析 ───


def walk_forward_analysis(
    equity_curve: pd.Series,
    trades: List[TradeRecord],
    n_windows: int = 5,
    bars_per_year: int = 252,
) -> Dict[str, Any]:
    """将回测拆分为连续窗口，检查一致性。

    每个窗口独立评估（收益率归一化到窗口起始）。

    Args:
        equity_curve: 权益时间序列。
        trades: 已完成交易。
        n_windows: 非重叠窗口数。
        bars_per_year: 年化因子。

    Returns:
        包含每窗口统计和一致性指标的字典。
    """
    if len(equity_curve) < n_windows * 2:
        return {"error": f"need at least {n_windows * 2} bars for {n_windows} windows"}

    indices = equity_curve.index
    window_size = len(indices) // n_windows
    windows = []

    for i in range(n_windows):
        start_idx = i * window_size
        end_idx = (i + 1) * window_size if i < n_windows - 1 else len(indices)
        win_eq = equity_curve.iloc[start_idx:end_idx]
        win_start = indices[start_idx]
        win_end = indices[end_idx - 1]

        # 每窗口交易
        win_trades = [
            t for t in trades
            if win_start <= t.entry_time <= win_end
        ]

        # 每窗口指标
        ret = float(win_eq.iloc[-1] / win_eq.iloc[0] - 1) if win_eq.iloc[0] > 0 else 0.0
        win_returns = win_eq.pct_change().dropna().values
        sharpe = _sharpe(win_returns, bars_per_year) if len(win_returns) > 1 else 0.0

        peak = win_eq.cummax()
        dd = (win_eq - peak) / peak.replace(0, 1)
        max_dd = float(dd.min())

        win_pnls = [t.pnl for t in win_trades]
        win_rate = (
            len([p for p in win_pnls if p > 0]) / len(win_pnls)
            if win_pnls else 0.0
        )

        windows.append({
            "window": i + 1,
            "start": str(win_start.date()) if hasattr(win_start, "date") else str(win_start),
            "end": str(win_end.date()) if hasattr(win_end, "date") else str(win_end),
            "return": round(ret, 6),
            "sharpe": round(sharpe, 4),
            "max_dd": round(max_dd, 6),
            "trades": len(win_trades),
            "win_rate": round(win_rate, 4),
        })

    # 一致性指标
    returns_list = [w["return"] for w in windows]
    sharpes_list = [w["sharpe"] for w in windows]
    profitable_windows = sum(1 for r in returns_list if r > 0)

    return {
        "n_windows": n_windows,
        "windows": windows,
        "profitable_windows": profitable_windows,
        "consistency_rate": round(profitable_windows / n_windows, 4),
        "return_mean": round(float(np.mean(returns_list)), 6),
        "return_std": round(float(np.std(returns_list)), 6),
        "sharpe_mean": round(float(np.mean(sharpes_list)), 4),
        "sharpe_std": round(float(np.std(sharpes_list)), 4),
    }


# ─── Runner 集成 ───


def run_validation(
    config: Dict[str, Any],
    equity_curve: pd.Series,
    trades: List[TradeRecord],
    initial_capital: float,
    bars_per_year: int = 252,
) -> Dict[str, Any]:
    """运行配置的验证检查。

    从 config["validation"] 读取：
      - monte_carlo: {n_simulations, seed}
      - bootstrap: {n_bootstrap, confidence, seed}
      - walk_forward: {n_windows}

    Args:
        config: 回测配置（必须包含 "validation" 键）。
        equity_curve: 权益时间序列。
        trades: 已完成交易。
        initial_capital: 起始资金。
        bars_per_year: 年化因子。

    Returns:
        以验证类型为键的结果字典。
    """
    v_cfg = config.get("validation", {})
    results: Dict[str, Any] = {}

    if "monte_carlo" in v_cfg:
        mc_cfg = v_cfg["monte_carlo"] if isinstance(v_cfg["monte_carlo"], dict) else {}
        results["monte_carlo"] = monte_carlo_test(
            trades, initial_capital,
            n_simulations=mc_cfg.get("n_simulations", 1000),
            seed=mc_cfg.get("seed", 42),
        )

    if "bootstrap" in v_cfg:
        bs_cfg = v_cfg["bootstrap"] if isinstance(v_cfg["bootstrap"], dict) else {}
        results["bootstrap"] = bootstrap_sharpe_ci(
            equity_curve, bars_per_year=bars_per_year,
            n_bootstrap=bs_cfg.get("n_bootstrap", 1000),
            confidence=bs_cfg.get("confidence", 0.95),
            seed=bs_cfg.get("seed", 42),
        )

    if "walk_forward" in v_cfg:
        wf_cfg = v_cfg["walk_forward"] if isinstance(v_cfg["walk_forward"], dict) else {}
        results["walk_forward"] = walk_forward_analysis(
            equity_curve, trades,
            n_windows=wf_cfg.get("n_windows", 5),
            bars_per_year=bars_per_year,
        )

    return results


# ─── 独立命令行 ───


def _load_equity(run_dir: Path) -> pd.Series:
    """从 artifacts/equity.csv 加载权益曲线。"""
    path = run_dir / "artifacts" / "equity.csv"
    df = pd.read_csv(path, index_col=0, parse_dates=True)
    return df["equity"]


def _load_trades(run_dir: Path) -> List[TradeRecord]:
    """从 artifacts/trades.csv 加载交易并转换为 TradeRecord 列表。"""
    path = run_dir / "artifacts" / "trades.csv"
    df = pd.read_csv(path)
    if df.empty:
        return []

    # trades.csv 有入场+出场行对；提取出场行（pnl != 0）
    trades = []
    exit_rows = df[df["pnl"] != 0].reset_index(drop=True)
    for _, row in exit_rows.iterrows():
        trades.append(TradeRecord(
            symbol=str(row.get("code", "")),
            direction=1 if row.get("side") == "sell" else -1,
            entry_price=0.0,
            exit_price=float(row.get("price", 0)),
            entry_time=pd.Timestamp(row.get("timestamp", "2000-01-01")),
            exit_time=pd.Timestamp(row.get("timestamp", "2000-01-01")),
            size=float(row.get("qty", 0)),
            leverage=1.0,
            pnl=float(row.get("pnl", 0)),
            pnl_pct=float(row.get("return_pct", 0)),
            exit_reason=str(row.get("reason", "signal")),
            holding_bars=int(row.get("holding_days", 0)),
            commission=0.0,
        ))
    return trades


def _parse_run_dir(argv: List[str]) -> Path:
    """验证命令行输入并返回可用的运行目录路径。"""
    if len(argv) < 2:
        raise SystemExit("Usage: python -m backtest.validation <run_dir>")

    raw_run_dir = argv[1]
    if not raw_run_dir.strip():
        raise SystemExit("run_dir must be a non-empty path")
    if "\0" in raw_run_dir:
        raise SystemExit("Invalid run_dir path: embedded NUL byte")

    try:
        run_dir = Path(raw_run_dir).expanduser()
        exists = run_dir.exists()
        is_dir = run_dir.is_dir() if exists else False
    except (OSError, RuntimeError, ValueError) as exc:
        raise SystemExit(f"Invalid run_dir path: {exc}") from exc

    if not exists:
        raise SystemExit(f"run_dir does not exist: {run_dir}")
    if not is_dir:
        raise SystemExit(f"run_dir is not a directory: {run_dir}")
    return run_dir


def main(run_dir: Path) -> Dict[str, Any]:
    """对现有回测产物运行所有三项验证。

    从 run_dir 读取 equity.csv、trades.csv 和 config.json。

    Args:
        run_dir: 包含 artifacts/ 子目录的目录。

    Returns:
        验证结果字典。
    """
    import json

    # 加载配置以获取 initial_cash
    config_path = run_dir / "config.json"
    if config_path.exists():
        config = json.loads(config_path.read_text(encoding="utf-8"))
    else:
        config = {}
    initial_capital = config.get("initial_cash", 1_000_000)

    equity = _load_equity(run_dir)
    trades = _load_trades(run_dir)

    results = {
        "monte_carlo": monte_carlo_test(trades, initial_capital),
        "bootstrap": bootstrap_sharpe_ci(equity),
        "walk_forward": walk_forward_analysis(equity, trades),
    }

    # 写入结果
    out = run_dir / "artifacts" / "validation.json"
    out.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")

    print(json.dumps(results, indent=2))
    return results


if __name__ == "__main__":
    import sys

    main(_parse_run_dir(sys.argv))
