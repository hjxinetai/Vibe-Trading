"""期权组合回测引擎（v2）。

通过 Black-Scholes 模型支持欧式和美式期权，含
IV 微笑近似。从标的价格合成理论期权价格；
支持多腿策略。

v2 相对 v1 的增强：
  - 美式期权支持（看涨期权的股息提前行权启发式，
    深度实值看跌期权的始终行权检查）
  - IV 微笑模型：基于价值状态（log(K/S)）的偏斜调整
  - 组合级希腊字母聚合

信号接口：OptionsSignalEngine.generate(data_map) 返回交易指令列表。
产物：equity.csv, metrics.csv, trades.csv, greeks.csv。
"""

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
from scipy.stats import norm


# --- Black-Scholes 定价 ---


def bs_price(S: float, K: float, T: float, r: float, sigma: float,
             option_type: str = "call") -> float:
    """Black-Scholes 欧式期权定价。

    Args:
        S: 标的现货价格。
        K: 行权价。
        T: 到期时间（年）。
        r: 无风险利率（年化）。
        sigma: 年化波动率。
        option_type: 期权类型，"call" 或 "put"。

    Returns:
        理论期权价格。

    Example:
        >>> round(bs_price(100, 100, 1.0, 0.05, 0.2, "call"), 2)
        10.45
    """
    if T <= 0 or sigma <= 0:
        # 已到期：返回内在价值
        if option_type == "call":
            return max(S - K, 0.0)
        return max(K - S, 0.0)

    d1 = (np.log(S / K) + (r + sigma ** 2 / 2) * T) / (sigma * np.sqrt(T))
    d2 = d1 - sigma * np.sqrt(T)

    if option_type == "call":
        return float(S * norm.cdf(d1) - K * np.exp(-r * T) * norm.cdf(d2))
    return float(K * np.exp(-r * T) * norm.cdf(-d2) - S * norm.cdf(-d1))


# --- 希腊字母 ---


def bs_greeks(S: float, K: float, T: float, r: float, sigma: float,
              option_type: str = "call") -> Dict[str, float]:
    """计算 Black-Scholes 希腊字母。

    Args:
        S: 标的现货价格。
        K: 行权价。
        T: 到期时间（年）。
        r: 无风险利率（年化）。
        sigma: 年化波动率。
        option_type: 期权类型，"call" 或 "put"。

    Returns:
        包含 delta、gamma、theta、vega 的字典。
    """
    if T <= 0 or sigma <= 0:
        intrinsic_call = 1.0 if S > K else 0.0
        delta = intrinsic_call if option_type == "call" else intrinsic_call - 1.0
        return {"delta": delta, "gamma": 0.0, "theta": 0.0, "vega": 0.0}

    sqrt_T = np.sqrt(T)
    d1 = (np.log(S / K) + (r + sigma ** 2 / 2) * T) / (sigma * sqrt_T)
    d2 = d1 - sigma * sqrt_T
    nd1_pdf = float(norm.pdf(d1))

    # Delta
    if option_type == "call":
        delta = float(norm.cdf(d1))
    else:
        delta = float(norm.cdf(d1) - 1.0)

    # Gamma（看涨和看跌相同）
    gamma = float(nd1_pdf / (S * sigma * sqrt_T))

    # Theta（每日）
    theta_common = -(S * nd1_pdf * sigma) / (2 * sqrt_T)
    if option_type == "call":
        theta = theta_common - r * K * np.exp(-r * T) * norm.cdf(d2)
    else:
        theta = theta_common + r * K * np.exp(-r * T) * norm.cdf(-d2)
    theta = float(theta / 365.0)  # 转换为每日

    # Vega（波动率每变化 1%）
    vega = float(S * nd1_pdf * sqrt_T / 100.0)

    return {"delta": delta, "gamma": gamma, "theta": theta, "vega": vega}


# --- 历史波动率 ---


def historical_volatility(close: pd.Series, window: int = 30) -> pd.Series:
    """从收盘价序列计算年化历史波动率。

    Args:
        close: 收盘价 Series。
        window: 滚动窗口天数。

    Returns:
        年化历史波动率 Series。
    """
    log_ret = np.log(close / close.shift(1))
    hv = log_ret.rolling(window=window).std() * np.sqrt(252)
    return hv.fillna(hv.dropna().iloc[0] if len(hv.dropna()) > 0 else 0.3)


# --- IV 微笑模型（v2） ---


def iv_smile_adjustment(S: float, K: float, base_iv: float,
                        skew: float = -0.15, curvature: float = 0.05) -> float:
    """使用二次微笑模型按价值状态调整 IV。

    IV(K) = base_iv + skew * log(K/S) + curvature * log(K/S)^2

    Args:
        S: 现货价格。
        K: 行权价。
        base_iv: 平值隐含波动率。
        skew: 微笑斜率（负值 = 看跌偏斜）。默认 -0.15。
        curvature: 微笑曲率（始终为正）。默认 0.05。

    Returns:
        调整后的隐含波动率，下限为 0.01。
    """
    if S <= 0 or K <= 0:
        return max(base_iv, 0.01)
    log_moneyness = np.log(K / S)
    adj = base_iv + skew * log_moneyness + curvature * log_moneyness ** 2
    return max(adj, 0.01)


# --- 期权仓位 ---


class OptionPosition:
    """单腿期权仓位。

    Attributes:
        option_type: "call" 或 "put"。
        strike: 行权价。
        expiry: 到期日。
        qty: 数量（正 = 多头，负 = 空头）。
        entry_price: 入场时的理论期权价格。
        entry_date: 入场日期字符串。
        underlying_code: 标的品种代码。
    """

    def __init__(self, option_type: str, strike: float, expiry: str,
                 qty: int, entry_price: float, entry_date: str,
                 underlying_code: str):
        self.option_type = option_type
        self.strike = strike
        self.expiry = pd.Timestamp(expiry)
        self.qty = qty
        self.entry_price = entry_price
        self.entry_date = entry_date
        self.underlying_code = underlying_code

    def time_to_expiry(self, current_date: pd.Timestamp) -> float:
        """计算距离到期的剩余时间（年）。

        Args:
            current_date: 当前日期。

        Returns:
            距离到期的年数。
        """
        days = (self.expiry - current_date).days
        return max(days / 365.0, 0.0)

    def is_expired(self, current_date: pd.Timestamp) -> bool:
        """检查期权是否已到期。

        Args:
            current_date: 当前日期。

        Returns:
            如果已到期则返回 True。
        """
        return current_date >= self.expiry

    def intrinsic_value(self, spot: float) -> float:
        """计算内在价值。

        Args:
            spot: 标的现货价格。

        Returns:
            内在价值。
        """
        if self.option_type == "call":
            return max(spot - self.strike, 0.0)
        return max(self.strike - spot, 0.0)


# --- 回测驱动 ---


def run_options_backtest(
    config: Dict[str, Any],
    loader: Any,
    engine: Any,
    run_dir: Path,
    bars_per_year: int = 252,
) -> Dict[str, Any]:
    """期权回测入口。

    逐日模拟：
    1. 读取当日标的资产价格
    2. 将所有未平仓期权仓位按 BS 模型盯市
    3. 执行信号中的交易指令（开仓/平仓）
    4. 到期时自动行权实值期权或过期虚值期权
    5. 记录盈亏和希腊字母

    Args:
        config: 回测配置；必须包含 codes、start_date、end_date、initial_cash，
                以及 options_config（risk_free_rate、iv_source）。
        loader: DataLoader 实例（必须有 fetch 方法）。
        engine: OptionsSignalEngine 实例（generate 方法返回交易指令列表）。
        run_dir: 运行目录路径。
        bars_per_year: 每年 bar 数。

    Returns:
        指标字典。

    Raises:
        SystemExit: 当未获取到数据时。
    """
    codes = config.get("codes", [])
    start_date = config.get("start_date", "")
    end_date = config.get("end_date", "")
    initial_cash = config.get("initial_cash", 1_000_000)
    commission = config.get("commission", 0.001)
    options_cfg = config.get("options_config", {})
    risk_free_rate = options_cfg.get("risk_free_rate", 0.05)
    contract_multiplier = options_cfg.get("contract_multiplier", 1.0)
    exercise_style = options_cfg.get("exercise_style", "european")  # v2: "european" 或 "american"
    iv_skew = options_cfg.get("iv_skew", 0.0)         # v2: 微笑偏斜参数（0 = 平坦）
    iv_curvature = options_cfg.get("iv_curvature", 0.0)  # v2: 微笑曲率

    # 加载标的资产数据
    data_map = loader.fetch(codes, start_date, end_date)
    if not data_map:
        print(json.dumps({"error": "No data fetched"}))
        sys.exit(1)

    # 计算隐含波动率（以历史波动率近似）
    iv_map: Dict[str, pd.Series] = {}
    for code, df in data_map.items():
        iv_map[code] = historical_volatility(df["close"])

    # 生成交易信号
    signals = engine.generate(data_map)

    # 构建交易日期序列
    all_dates = set()
    for df in data_map.values():
        all_dates.update(df.index)
    dates = sorted(all_dates)

    # 按日期索引信号
    signal_by_date: Dict[str, List[Dict[str, Any]]] = {}
    for sig in signals:
        d = sig.get("date", "")
        signal_by_date.setdefault(d, []).append(sig)

    # 逐日模拟
    cash = float(initial_cash)
    positions: List[OptionPosition] = []
    trade_records: List[Dict[str, Any]] = []
    greeks_records: List[Dict[str, Any]] = []
    equity_records: List[Dict[str, Any]] = []

    for current_date in dates:
        ts = pd.Timestamp(current_date)
        date_str = str(ts.date()) if hasattr(ts, "date") else str(ts)

        # 1. 获取当日标的资产价格和 IV
        spot_prices: Dict[str, float] = {}
        ivs: Dict[str, float] = {}
        for code, df in data_map.items():
            if ts in df.index:
                spot_prices[code] = float(df.at[ts, "close"])
                ivs[code] = float(iv_map[code].at[ts]) if ts in iv_map[code].index else 0.3
            else:
                # 使用最近可用价格
                before = df.index[df.index <= ts]
                if len(before) > 0:
                    last = before[-1]
                    spot_prices[code] = float(df.at[last, "close"])
                    ivs[code] = float(iv_map[code].at[last]) if last in iv_map[code].index else 0.3

        # 2a. 美式提前行权（v2）：当内在价值 > 持续价值时行权
        if exercise_style == "american":
            for pos in list(positions):
                if pos.is_expired(ts):
                    continue  # 下方处理
                spot = spot_prices.get(pos.underlying_code, 0.0)
                iv_val_ex = ivs.get(pos.underlying_code, 0.3)
                T_ex = pos.time_to_expiry(ts)
                if T_ex <= 0:
                    continue
                intrinsic = pos.intrinsic_value(spot)
                continuation = bs_price(spot, pos.strike, T_ex, risk_free_rate, iv_val_ex, pos.option_type)
                if intrinsic > 0 and intrinsic > continuation * 1.02:
                    # 提前行权为最优
                    settlement = intrinsic * pos.qty * contract_multiplier
                    cash += settlement
                    pnl = (intrinsic - pos.entry_price) * pos.qty * contract_multiplier
                    trade_records.append({
                        "timestamp": date_str,
                        "code": pos.underlying_code,
                        "option_type": pos.option_type,
                        "strike": pos.strike,
                        "expiry": str(pos.expiry.date()),
                        "side": "early_exercise",
                        "price": round(intrinsic, 4),
                        "qty": pos.qty,
                        "pnl": round(pnl, 4),
                        "entry_date": pos.entry_date,
                    })
                    positions.remove(pos)

        # 2b. 处理到期
        expired = [p for p in positions if p.is_expired(ts)]
        for pos in expired:
            spot = spot_prices.get(pos.underlying_code, 0.0)
            intrinsic = pos.intrinsic_value(spot)

            # 到期：回收内在价值（入场价格已在开仓时扣除）
            settlement = intrinsic * pos.qty * contract_multiplier
            cash += settlement
            pnl = (intrinsic - pos.entry_price) * pos.qty * contract_multiplier

            side = "exercise" if intrinsic > 0 else "expire"
            trade_records.append({
                "timestamp": date_str,
                "code": pos.underlying_code,
                "option_type": pos.option_type,
                "strike": pos.strike,
                "expiry": str(pos.expiry.date()),
                "side": side,
                "price": round(intrinsic, 4),
                "qty": pos.qty,
                "pnl": round(pnl, 4),
                "entry_date": pos.entry_date,
            })
            positions.remove(pos)

        # 3. 执行当日信号
        day_signals = signal_by_date.get(date_str, [])
        for sig in day_signals:
            action = sig.get("action", "")
            legs = sig.get("legs", [])
            underlying = sig.get("underlying", codes[0] if codes else "")

            spot = spot_prices.get(underlying, 0.0)
            iv_val = ivs.get(underlying, 0.3)

            for leg in legs:
                leg_type = leg.get("type", "call")
                strike = leg.get("strike", spot)
                expiry = leg.get("expiry", "")
                qty = leg.get("qty", 1)

                expiry_ts = pd.Timestamp(expiry)
                T = max((expiry_ts - ts).days / 365.0, 0.001)

                # 应用 IV 微笑调整（v2），如已配置
                adj_iv = iv_val
                if iv_skew != 0 or iv_curvature != 0:
                    adj_iv = iv_smile_adjustment(spot, strike, iv_val, iv_skew, iv_curvature)

                # Black-Scholes 定价（如启用微笑调整则使用调整后的 IV）
                opt_price = bs_price(spot, strike, T, risk_free_rate, adj_iv, leg_type)

                if action == "open":
                    # 开仓：多头支付权利金，空头收取权利金
                    abs_cost = opt_price * abs(qty) * contract_multiplier
                    if qty > 0:
                        cash -= abs_cost * (1 + commission)
                    else:
                        cash += abs_cost * (1 - commission)

                    positions.append(OptionPosition(
                        option_type=leg_type,
                        strike=strike,
                        expiry=expiry,
                        qty=qty,
                        entry_price=opt_price,
                        entry_date=date_str,
                        underlying_code=underlying,
                    ))

                    trade_records.append({
                        "timestamp": date_str,
                        "code": underlying,
                        "option_type": leg_type,
                        "strike": strike,
                        "expiry": expiry,
                        "side": "buy" if qty > 0 else "sell",
                        "price": round(opt_price, 4),
                        "qty": qty,
                        "pnl": 0.0,
                        "entry_date": date_str,
                    })

                elif action == "close":
                    # 平仓：查找匹配仓位
                    matched = _find_matching_position(
                        positions, underlying, leg_type, strike, expiry)
                    if matched:
                        pnl = (opt_price - matched.entry_price) * matched.qty * contract_multiplier
                        abs_close = opt_price * abs(matched.qty) * contract_multiplier
                        if matched.qty > 0:
                            # 多头平仓：卖出回收
                            cash += abs_close * (1 - commission)
                        else:
                            # 空头平仓：买回
                            cash -= abs_close * (1 + commission)

                        trade_records.append({
                            "timestamp": date_str,
                            "code": underlying,
                            "option_type": leg_type,
                            "strike": strike,
                            "expiry": expiry,
                            "side": "close",
                            "price": round(opt_price, 4),
                            "qty": matched.qty,
                            "pnl": round(pnl, 4),
                            "entry_date": matched.entry_date,
                        })
                        positions.remove(matched)

        # 4. 计算组合盯市价值和希腊字母
        portfolio_value = cash
        total_delta = 0.0
        total_gamma = 0.0
        total_theta = 0.0
        total_vega = 0.0

        for pos in positions:
            spot = spot_prices.get(pos.underlying_code, 0.0)
            iv_val = ivs.get(pos.underlying_code, 0.3)
            T = pos.time_to_expiry(ts)

            mark_price = bs_price(spot, pos.strike, T, risk_free_rate, iv_val, pos.option_type)
            portfolio_value += mark_price * pos.qty * contract_multiplier

            greeks = bs_greeks(spot, pos.strike, T, risk_free_rate, iv_val, pos.option_type)
            total_delta += greeks["delta"] * pos.qty * contract_multiplier
            total_gamma += greeks["gamma"] * pos.qty * contract_multiplier
            total_theta += greeks["theta"] * pos.qty * contract_multiplier
            total_vega += greeks["vega"] * pos.qty * contract_multiplier

        equity_records.append({
            "timestamp": date_str,
            "equity": round(portfolio_value, 4),
            "cash": round(cash, 4),
            "positions_value": round(portfolio_value - cash, 4),
        })

        greeks_records.append({
            "timestamp": date_str,
            "delta": round(total_delta, 6),
            "gamma": round(total_gamma, 6),
            "theta": round(total_theta, 6),
            "vega": round(total_vega, 6),
            "num_positions": len(positions),
        })

    # 计算指标
    equity_df = pd.DataFrame(equity_records)
    if equity_df.empty:
        print(json.dumps({"error": "No equity data generated"}))
        sys.exit(1)

    equity_series = equity_df.set_index("timestamp")["equity"]
    metrics = _calc_options_metrics(equity_series, initial_cash, trade_records, bars_per_year)

    # 写入产物
    out = run_dir / "artifacts"
    out.mkdir(parents=True, exist_ok=True)

    for code, df in data_map.items():
        df.to_csv(out / f"ohlcv_{code}.csv")

    equity_df.to_csv(out / "equity.csv", index=False)

    trade_cols = ["timestamp", "code", "option_type", "strike", "expiry",
                  "side", "price", "qty", "pnl", "entry_date"]
    pd.DataFrame(trade_records or [], columns=trade_cols).to_csv(
        out / "trades.csv", index=False)

    pd.DataFrame(greeks_records).to_csv(out / "greeks.csv", index=False)
    pd.DataFrame([metrics]).to_csv(out / "metrics.csv", index=False)

    from backtest.run_card import write_run_card
    write_run_card(
        run_dir,
        config,
        metrics,
        data_sources=[str(getattr(loader, "name", config.get("source", "")))],
        strategy_path=run_dir / "code" / "signal_engine.py",
    )

    print(json.dumps(metrics, indent=2))
    return metrics


# ─── 辅助函数 ─────────────────────────────────────────────────────────────────


def _find_matching_position(
    positions: List[OptionPosition],
    underlying: str,
    option_type: str,
    strike: float,
    expiry: str,
) -> Optional[OptionPosition]:
    """查找匹配的未平仓仓位。

    Args:
        positions: 当前未平仓仓位。
        underlying: 标的品种代码。
        option_type: 期权类型。
        strike: 行权价。
        expiry: 到期日字符串。

    Returns:
        匹配的仓位，如果未找到则返回 None。
    """
    expiry_ts = pd.Timestamp(expiry)
    for pos in positions:
        if (pos.underlying_code == underlying
                and pos.option_type == option_type
                and abs(pos.strike - strike) < 1e-6
                and pos.expiry == expiry_ts):
            return pos
    return None


def _calc_options_metrics(
    equity: pd.Series,
    initial_cash: float,
    trades: List[Dict[str, Any]],
    bars_per_year: int = 252,
) -> Dict[str, Any]:
    """计算期权回测指标。

    Args:
        equity: 权益序列。
        initial_cash: 初始资金。
        trades: 交易记录列表。
        bars_per_year: 每年 bar 数。

    Returns:
        指标字典。
    """
    n = len(equity)
    if n < 2:
        return {
            "final_value": initial_cash, "total_return": 0, "annual_return": 0,
            "max_drawdown": 0, "sharpe": 0, "calmar": 0, "sortino": 0,
            "trade_count": len(trades), "win_rate": 0, "profit_loss_ratio": 0,
        }

    equity_vals = equity.astype(float)
    returns = equity_vals.pct_change().fillna(0.0)

    total_ret = float(equity_vals.iloc[-1] / initial_cash - 1)
    ann_ret = float((1 + total_ret) ** (bars_per_year / max(n, 1)) - 1)

    vol = float(returns.std())
    sharpe = float(returns.mean() / (vol + 1e-10) * np.sqrt(bars_per_year))

    peak = equity_vals.cummax()
    dd = (equity_vals - peak) / peak.replace(0, 1)
    max_dd = float(dd.min())
    calmar = ann_ret / abs(max_dd) if abs(max_dd) > 1e-10 else 0.0

    downside = returns[returns < 0]
    downside_std = float(downside.std()) if len(downside) > 1 else 1e-10
    sortino = float(returns.mean() / (downside_std + 1e-10) * np.sqrt(bars_per_year))

    # 交易统计
    closed_pnl = [t["pnl"] for t in trades if t.get("pnl", 0) != 0]
    wins = [p for p in closed_pnl if p > 0]
    losses = [p for p in closed_pnl if p < 0]
    win_rate = len(wins) / len(closed_pnl) if closed_pnl else 0.0
    avg_win = np.mean(wins) if wins else 0.0
    avg_loss = abs(np.mean(losses)) if losses else 1e-10
    pl_ratio = avg_win / avg_loss if avg_loss > 1e-10 else 0.0

    return {
        "final_value": round(float(equity_vals.iloc[-1]), 2),
        "total_return": round(total_ret, 6),
        "annual_return": round(ann_ret, 6),
        "max_drawdown": round(max_dd, 6),
        "sharpe": round(sharpe, 4),
        "calmar": round(calmar, 4),
        "sortino": round(sortino, 4),
        "trade_count": len(trades),
        "win_rate": round(win_rate, 4),
        "profit_loss_ratio": round(pl_ratio, 4),
    }
