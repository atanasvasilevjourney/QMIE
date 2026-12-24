"""
Monte Carlo prop-firm simulator for Breakout 1-Step Turbo.

Signal-only. Replays closed TEMA / Channel trades against Turbo equity
limits. Does not place orders.

Breakout Turbo $5k (program rules, Oct 2026):
  start $5,000 · target +$450 ($5,450) · static floor $4,850
  daily loss 3% of balance at 00:30 UTC · fees 0.04%/side
  swap 0.033%/day · BTC 10x · most alts 5x · no time limit

Usage:
    cd python
    python -m backtest.prop_mc
    python -m backtest.prop_mc --risk-usd 25 --n-sims 2000
"""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

import numpy as np
import pandas as pd

RESULTS_DIR = Path(__file__).parent / "results"
TEMA_PARQUET = RESULTS_DIR / "latest.parquet"
TEMA_15M_PARQUET = RESULTS_DIR / "tema_15m" / "latest.parquet"
CHANNEL_PARQUET = RESULTS_DIR / "channel_latest.parquet"

TF_HOURS = {"15m": 0.25, "1h": 1.0, "4h": 4.0, "1d": 24.0}

# Breakout Terminal leverage (auto-applied). Keys are QMIE USDT-M symbols.
BREAKOUT_LEVERAGE: dict[str, float] = {
    "BTCUSDT": 10.0,
    "ETHUSDT": 5.0,
    "SOLUSDT": 5.0,
    "BNBUSDT": 5.0,
    "XRPUSDT": 5.0,
    "DOGEUSDT": 5.0,
    "ADAUSDT": 5.0,
    "AVAXUSDT": 5.0,
    "LINKUSDT": 5.0,
    "DOTUSDT": 5.0,
}
DEFAULT_LEVERAGE = 2.0

BOOKS = (
    "tema_4h_aplus",
    "tema_15m_aplus",
    "channel_15m",
    "channel_1h",
    "channel_15m_1h",
    "combined",
)


@dataclass(frozen=True)
class PropPlan:
    name: str = "Breakout Turbo $5k"
    start_equity: float = 5000.0
    profit_target: float = 450.0
    max_drawdown: float = 150.0
    daily_loss_pct: float = 0.03
    fee_per_side: float = 0.0004
    swap_per_day: float = 0.00033
    reset_hour: int = 0
    reset_minute: int = 30

    @property
    def pass_equity(self) -> float:
        return self.start_equity + self.profit_target

    @property
    def max_floor(self) -> float:
        return self.start_equity - self.max_drawdown


TURBO_5K = PropPlan()


@dataclass
class EvalResult:
    status: str  # pass | fail_daily | fail_maxdd | incomplete
    final_equity: float
    peak_equity: float
    min_equity: float
    trades_taken: int
    trades_skipped: int
    wins: int
    days: float
    fees: float
    swap: float
    fail_reason: str = ""
    curve: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("curve", None)
        return d


def leverage_for(symbol: str) -> float:
    return float(BREAKOUT_LEVERAGE.get(str(symbol).upper(), DEFAULT_LEVERAGE))


def _utc(ts: Any) -> pd.Timestamp:
    t = pd.Timestamp(ts)
    if t.tzinfo is None:
        return t.tz_localize("UTC")
    return t.tz_convert("UTC")


def session_anchor(ts: pd.Timestamp, plan: PropPlan = TURBO_5K) -> pd.Timestamp:
    """Breakout daily-loss session starts at 00:30 UTC."""
    t = _utc(ts)
    anchor = t.normalize() + pd.Timedelta(hours=plan.reset_hour, minutes=plan.reset_minute)
    if t < anchor:
        anchor -= pd.Timedelta(days=1)
    return anchor


def _risk_pct(entry: float, stop: float) -> float:
    if entry <= 0:
        return 0.0
    return abs(float(entry) - float(stop)) / float(entry)


def _hold_days(row: pd.Series) -> float:
    tf = str(row.get("timeframe") or "4h").lower()
    hours = TF_HOURS.get(tf, 4.0)
    bars = row.get("bars_to_outcome")
    if pd.notna(bars) and float(bars) > 0:
        return float(bars) * hours / 24.0
    if "exit_ts" in row and pd.notna(row["exit_ts"]) and pd.notna(row["timestamp"]):
        delta = _utc(row["exit_ts"]) - _utc(row["timestamp"])
        return max(delta.total_seconds() / 86400.0, 0.0)
    return hours / 24.0


def prepare_trades(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize a closed-trade book for the prop simulator."""
    if df is None or df.empty:
        return pd.DataFrame(
            columns=[
                "symbol",
                "timeframe",
                "timestamp",
                "exit_ts",
                "entry",
                "stop_loss",
                "realized_r",
                "risk_pct",
                "mae_r",
                "outcome",
                "bars_to_outcome",
                "book",
            ]
        )
    out = df.copy()
    out["timestamp"] = pd.to_datetime(out["timestamp"], utc=True)
    if "exit_ts" not in out.columns or out["exit_ts"].isna().all():
        hours = out.get("timeframe", pd.Series(["4h"] * len(out))).astype(str).str.lower().map(
            lambda tf: TF_HOURS.get(tf, 4.0)
        )
        bars = out.get("bars_to_outcome", pd.Series([1] * len(out))).fillna(1).astype(int)
        out["exit_ts"] = out["timestamp"] + pd.to_timedelta(bars * hours, unit="h")
    else:
        out["exit_ts"] = pd.to_datetime(out["exit_ts"], utc=True)
    if "risk_pct" not in out.columns:
        out["risk_pct"] = [
            _risk_pct(e, s) for e, s in zip(out["entry"], out["stop_loss"])
        ]
    if "mae_r" not in out.columns:
        out["mae_r"] = 1.0
    out["mae_r"] = pd.to_numeric(out["mae_r"], errors="coerce").fillna(1.0).clip(lower=0.0)
    out = out[out["outcome"].isin(["WIN", "LOSS"])].copy()
    out = out[out["risk_pct"] > 0].copy()
    out = out[out["realized_r"].notna()].copy()
    out = out.sort_values(["timestamp", "symbol"]).reset_index(drop=True)
    hold = (out["exit_ts"] - out["timestamp"]).dt.total_seconds() / 86400.0
    out["hold_days"] = hold.clip(lower=0.0)
    return out


def load_tema_aplus(
    path: Path,
    *,
    timeframe: str = "4h",
    start: str = "2024-01-01",
    end: Optional[str] = None,
    min_adx: float = 20.0,
    min_atr_pct: float = 0.4,
    max_atr_pct: float = 4.0,
    grades: Iterable[str] = ("A+",),
    book: Optional[str] = None,
) -> pd.DataFrame:
    tf = timeframe.lower()
    df = pd.read_parquet(path)
    g = df[
        (df["grade"].isin(list(grades)))
        & (df["timeframe"].astype(str).str.lower() == tf)
        & (df["outcome"].isin(["WIN", "LOSS"]))
        & (df["adx_value"] >= min_adx)
        & (df["atr_pct"] >= min_atr_pct)
        & (df["atr_pct"] <= max_atr_pct)
    ].copy()
    g["timestamp"] = pd.to_datetime(g["timestamp"], utc=True)
    g = g[g["timestamp"] >= pd.Timestamp(start, tz="UTC")]
    if end:
        g = g[g["timestamp"] <= pd.Timestamp(end, tz="UTC")]
    g["book"] = book or f"tema_{tf}_aplus"
    return prepare_trades(g)


def load_tema_4h_aplus(
    path: Path,
    *,
    start: str = "2024-01-01",
    end: Optional[str] = None,
    min_adx: float = 20.0,
    min_atr_pct: float = 0.4,
    max_atr_pct: float = 4.0,
    grades: Iterable[str] = ("A+",),
) -> pd.DataFrame:
    return load_tema_aplus(
        path,
        timeframe="4h",
        start=start,
        end=end,
        min_adx=min_adx,
        min_atr_pct=min_atr_pct,
        max_atr_pct=max_atr_pct,
        grades=grades,
        book="tema_4h_aplus",
    )


def load_channel_book(
    path: Path,
    *,
    timeframes: Iterable[str],
    start: str = "2024-01-01",
    end: Optional[str] = None,
    modes: Optional[Iterable[str]] = None,
    book: str = "channel",
) -> pd.DataFrame:
    df = pd.read_parquet(path)
    tfs = {t.lower() for t in timeframes}
    g = df[
        (df["timeframe"].astype(str).str.lower().isin(tfs))
        & (df["outcome"].isin(["WIN", "LOSS"]))
    ].copy()
    if modes is not None and "mode" in g.columns:
        g = g[g["mode"].isin(list(modes))]
    g["timestamp"] = pd.to_datetime(g["timestamp"], utc=True)
    g = g[g["timestamp"] >= pd.Timestamp(start, tz="UTC")]
    if end:
        g = g[g["timestamp"] <= pd.Timestamp(end, tz="UTC")]
    g["book"] = book
    if "adx_value" not in g.columns and "adx" in g.columns:
        g["adx_value"] = g["adx"]
    return prepare_trades(g)


def size_trade(
    *,
    symbol: str,
    equity: float,
    risk_usd: float,
    risk_pct: float,
    plan: PropPlan = TURBO_5K,
) -> dict[str, float]:
    """Risk-based notional, capped by Breakout leverage. Fees on capped notional."""
    if risk_pct <= 0 or equity <= 0 or risk_usd <= 0:
        return {"risk_usd": 0.0, "notional": 0.0, "leverage": leverage_for(symbol)}
    lev = leverage_for(symbol)
    notional = risk_usd / risk_pct
    max_notional = max(equity, 0.0) * lev
    if notional > max_notional > 0:
        notional = max_notional
        risk_usd = notional * risk_pct
    return {"risk_usd": float(risk_usd), "notional": float(notional), "leverage": lev}


def _trade_costs(notional: float, hold_days: float, plan: PropPlan) -> tuple[float, float]:
    fees = 2.0 * plan.fee_per_side * notional
    swap = plan.swap_per_day * notional * max(hold_days, 0.0)
    return fees, swap


def simulate_eval(
    trades: pd.DataFrame,
    *,
    plan: PropPlan = TURBO_5K,
    risk_usd: float = 25.0,
    max_slots: int = 3,
    one_per_symbol: bool = True,
    guard_open_risk: bool = True,
    keep_curve: bool = False,
    prepared: bool = False,
) -> EvalResult:
    """Replay one evaluation path until pass, breach, or trades run out.

    Closed-bar SL/TP PnL, Breakout fees/swap, static max DD, 00:30 UTC
    daily loss. Intra-trade MAE can breach equity limits before the close.
    ``guard_open_risk`` skips a new fill when open 1R plus the new 1R
    would exceed remaining room to the tighter floor.
    """
    empty = EvalResult(
        status="incomplete",
        final_equity=plan.start_equity,
        peak_equity=plan.start_equity,
        min_equity=plan.start_equity,
        trades_taken=0,
        trades_skipped=0,
        wins=0,
        days=0.0,
        fees=0.0,
        swap=0.0,
        fail_reason="no_trades",
    )
    book = trades if prepared else prepare_trades(trades)
    if book.empty:
        return empty

    n = len(book)
    timestamps = list(book["timestamp"])
    exit_ts = list(book["exit_ts"])
    symbols = book["symbol"].astype(str).tolist()
    realized = book["realized_r"].astype(float).tolist()
    risk_pcts = book["risk_pct"].astype(float).tolist()
    maes = book["mae_r"].astype(float).tolist()
    outcomes = book["outcome"].astype(str).tolist()
    holds = (
        book["hold_days"].astype(float).tolist()
        if "hold_days" in book.columns
        else [1.0] * n
    )
    opens_at: dict[pd.Timestamp, list[int]] = {}
    closes_at: dict[pd.Timestamp, list[int]] = {}
    for i in range(n):
        opens_at.setdefault(timestamps[i], []).append(i)
        closes_at.setdefault(exit_ts[i], []).append(i)
    timeline = sorted(set(opens_at) | set(closes_at))

    balance = float(plan.start_equity)  # closed balance, excludes open PnL
    peak = balance
    trough = balance
    session = session_anchor(timeline[0], plan)
    day_start_balance = balance
    open_pos: dict[int, dict[str, float]] = {}
    taken = 0
    skipped = 0
    wins = 0
    fees_paid = 0.0
    swap_paid = 0.0
    curve: list[dict[str, Any]] = []
    t0 = timeline[0]

    def daily_floor() -> float:
        return day_start_balance * (1.0 - plan.daily_loss_pct)

    def tighter_floor() -> float:
        return max(plan.max_floor, daily_floor())

    def floating_worst() -> float:
        worst = 0.0
        for pos in open_pos.values():
            worst -= float(pos["mae_r"]) * float(pos["risk_usd"])
        return worst

    def equity_now() -> float:
        return balance  # closed; open MTM unknown except MAE check

    def check_breach(eq: float) -> Optional[str]:
        if eq <= plan.max_floor + 1e-9:
            return "fail_maxdd"
        if eq <= daily_floor() + 1e-9:
            return "fail_daily"
        return None

    def snap(ts: pd.Timestamp) -> None:
        nonlocal peak, trough
        eq = equity_now()
        peak = max(peak, eq)
        trough = min(trough, eq)
        if keep_curve:
            curve.append(
                {
                    "timestamp": str(ts),
                    "equity": round(eq, 2),
                    "open": len(open_pos),
                    "daily_floor": round(daily_floor(), 2),
                    "max_floor": plan.max_floor,
                }
            )

    def roll_session(ts: pd.Timestamp) -> None:
        nonlocal session, day_start_balance
        new_session = session_anchor(ts, plan)
        if new_session > session:
            session = new_session
            day_start_balance = balance

    def close_trade(i: int) -> Optional[str]:
        nonlocal balance, taken, wins, fees_paid, swap_paid
        pos = open_pos.pop(i, None)
        if pos is None:
            return None
        pnl_gross = realized[i] * float(pos["risk_usd"])
        fees, swap = _trade_costs(float(pos["notional"]), float(pos["hold_days"]), plan)
        fees_paid += fees
        swap_paid += swap
        balance += pnl_gross - fees - swap
        if outcomes[i] == "WIN":
            wins += 1
        return check_breach(balance)

    start_ts = timeline[0]
    for ts in timeline:
        roll_session(ts)
        # MAE breach while positions are open, before this bar's closes.
        worst_eq = balance + floating_worst()
        reason = check_breach(worst_eq)
        if reason:
            days = max((_utc(ts) - t0).total_seconds() / 86400.0, 0.0)
            return EvalResult(
                status=reason,
                final_equity=round(worst_eq, 2),
                peak_equity=round(peak, 2),
                min_equity=round(min(trough, worst_eq), 2),
                trades_taken=taken,
                trades_skipped=skipped,
                wins=wins,
                days=round(days, 2),
                fees=round(fees_paid, 2),
                swap=round(swap_paid, 2),
                fail_reason=reason,
                curve=curve,
            )

        for i in closes_at.get(ts, []):
            reason = close_trade(i)
            if reason:
                snap(ts)
                days = max((_utc(ts) - t0).total_seconds() / 86400.0, 0.0)
                return EvalResult(
                    status=reason,
                    final_equity=round(balance, 2),
                    peak_equity=round(peak, 2),
                    min_equity=round(min(trough, balance), 2),
                    trades_taken=taken,
                    trades_skipped=skipped,
                    wins=wins,
                    days=round(days, 2),
                    fees=round(fees_paid, 2),
                    swap=round(swap_paid, 2),
                    fail_reason=reason,
                    curve=curve,
                )
            if balance >= plan.pass_equity - 1e-9:
                snap(ts)
                days = max((_utc(ts) - t0).total_seconds() / 86400.0, 0.0)
                return EvalResult(
                    status="pass",
                    final_equity=round(balance, 2),
                    peak_equity=round(max(peak, balance), 2),
                    min_equity=round(trough, 2),
                    trades_taken=taken,
                    trades_skipped=skipped,
                    wins=wins,
                    days=round(days, 2),
                    fees=round(fees_paid, 2),
                    swap=round(swap_paid, 2),
                    curve=curve,
                )

        for i in opens_at.get(ts, []):
            if i in open_pos:
                continue
            if max_slots is not None and len(open_pos) >= max_slots:
                skipped += 1
                continue
            if one_per_symbol:
                sym = symbols[i]
                if any(p["symbol"] == sym for p in open_pos.values()):
                    skipped += 1
                    continue
            sized = size_trade(
                symbol=symbols[i],
                equity=balance,
                risk_usd=risk_usd,
                risk_pct=risk_pcts[i],
                plan=plan,
            )
            if sized["risk_usd"] <= 0:
                skipped += 1
                continue
            if guard_open_risk and open_pos:
                open_risk = sum(p["risk_usd"] for p in open_pos.values())
                room = balance - tighter_floor()
                if open_risk + sized["risk_usd"] >= room - 1e-9:
                    skipped += 1
                    continue
            open_pos[i] = {
                "symbol": symbols[i],
                "risk_usd": sized["risk_usd"],
                "notional": sized["notional"],
                "mae_r": maes[i],
                "hold_days": holds[i],
            }
            taken += 1
        snap(ts)

    days = max((_utc(timeline[-1]) - start_ts).total_seconds() / 86400.0, 0.0)
    status = "pass" if balance >= plan.pass_equity - 1e-9 else "incomplete"
    reason = "" if status == "pass" else "sample_ended"
    if balance <= plan.max_floor + 1e-9:
        status, reason = "fail_maxdd", "fail_maxdd"
    elif balance <= daily_floor() + 1e-9:
        status, reason = "fail_daily", "fail_daily"
    return EvalResult(
        status=status,
        final_equity=round(balance, 2),
        peak_equity=round(peak, 2),
        min_equity=round(trough, 2),
        trades_taken=taken,
        trades_skipped=skipped,
        wins=wins,
        days=round(days, 2),
        fees=round(fees_paid, 2),
        swap=round(swap_paid, 2),
        fail_reason=reason,
        curve=curve,
    )


def _summarize_runs(runs: list[EvalResult]) -> dict[str, Any]:
    n = len(runs)
    if n == 0:
        return {
            "n": 0,
            "pass_pct": 0.0,
            "fail_daily_pct": 0.0,
            "fail_maxdd_pct": 0.0,
            "incomplete_pct": 0.0,
        }
    statuses = [r.status for r in runs]
    passed = [r for r in runs if r.status == "pass"]
    return {
        "n": n,
        "pass_pct": round(100.0 * statuses.count("pass") / n, 2),
        "fail_daily_pct": round(100.0 * statuses.count("fail_daily") / n, 2),
        "fail_maxdd_pct": round(100.0 * statuses.count("fail_maxdd") / n, 2),
        "incomplete_pct": round(100.0 * statuses.count("incomplete") / n, 2),
        "median_days_to_pass": (
            round(float(np.median([r.days for r in passed])), 2) if passed else None
        ),
        "median_trades_to_pass": (
            round(float(np.median([r.trades_taken for r in passed])), 1) if passed else None
        ),
        "median_final_equity": round(float(np.median([r.final_equity for r in runs])), 2),
        "p05_final_equity": round(float(np.percentile([r.final_equity for r in runs], 5)), 2),
        "p95_final_equity": round(float(np.percentile([r.final_equity for r in runs], 95)), 2),
        "mean_fees": round(float(np.mean([r.fees for r in runs])), 2),
    }


def historical_start_runs(
    trades: pd.DataFrame,
    *,
    plan: PropPlan = TURBO_5K,
    risk_usd: float = 25.0,
    max_slots: int = 3,
    one_per_symbol: bool = True,
    guard_open_risk: bool = True,
    step_days: int = 7,
) -> list[EvalResult]:
    """Start a fresh Turbo eval every ``step_days`` and replay subsequent trades."""
    book = prepare_trades(trades)
    if book.empty:
        return []
    start = book["timestamp"].min().normalize()
    last = book["timestamp"].max()
    runs: list[EvalResult] = []
    t = start
    while t <= last:
        slice_ = book[book["timestamp"] >= t]
        if len(slice_) >= 3:
            runs.append(
                simulate_eval(
                    slice_,
                    plan=plan,
                    risk_usd=risk_usd,
                    max_slots=max_slots,
                    one_per_symbol=one_per_symbol,
                    guard_open_risk=guard_open_risk,
                    prepared=True,
                )
            )
        t += pd.Timedelta(days=step_days)
    return runs


def _rebuild_bootstrap_path(
    book: pd.DataFrame,
    rng: np.random.Generator,
    *,
    max_trades: int,
) -> pd.DataFrame:
    """Sample trades with replacement and rebuild a synthetic calendar."""
    n = len(book)
    idx = rng.integers(0, n, size=min(max_trades, max(n * 2, 50)))
    sampled = book.iloc[idx].copy().reset_index(drop=True)
    gaps = book["timestamp"].sort_values().diff().dropna()
    if gaps.empty:
        gaps = pd.Series([pd.Timedelta(hours=4)])
    gap_vals = gaps.to_numpy()
    t = book["timestamp"].min()
    stamps = []
    exits = []
    for i, row in sampled.iterrows():
        if i > 0:
            gap = pd.Timedelta(gap_vals[int(rng.integers(0, len(gap_vals)))])
            if gap < pd.Timedelta(minutes=1):
                gap = pd.Timedelta(minutes=15)
            t = t + gap
        stamps.append(t)
        hold = _utc(row["exit_ts"]) - _utc(row["timestamp"])
        if hold <= pd.Timedelta(0):
            hold = pd.Timedelta(hours=TF_HOURS.get(str(row.get("timeframe") or "4h"), 4.0))
        exits.append(t + hold)
    sampled["timestamp"] = stamps
    sampled["exit_ts"] = exits
    return sampled


def bootstrap_runs(
    trades: pd.DataFrame,
    *,
    n_sims: int = 1000,
    seed: int = 42,
    plan: PropPlan = TURBO_5K,
    risk_usd: float = 25.0,
    max_slots: int = 3,
    one_per_symbol: bool = True,
    guard_open_risk: bool = True,
    max_trades: int = 800,
) -> list[EvalResult]:
    book = prepare_trades(trades)
    if book.empty:
        return []
    rng = np.random.default_rng(seed)
    runs: list[EvalResult] = []
    for _ in range(n_sims):
        path = _rebuild_bootstrap_path(book, rng, max_trades=max_trades)
        runs.append(
            simulate_eval(
                path,
                plan=plan,
                risk_usd=risk_usd,
                max_slots=max_slots,
                one_per_symbol=one_per_symbol,
                guard_open_risk=guard_open_risk,
                prepared=True,
            )
        )
    return runs


def shuffle_runs(
    trades: pd.DataFrame,
    *,
    n_sims: int = 1000,
    seed: int = 42,
    plan: PropPlan = TURBO_5K,
    risk_usd: float = 25.0,
    max_slots: int = 3,
    one_per_symbol: bool = True,
    guard_open_risk: bool = True,
) -> list[EvalResult]:
    """Keep timestamps, permute realized R / outcome / MAE (path variance)."""
    book = prepare_trades(trades)
    if book.empty:
        return []
    rng = np.random.default_rng(seed)
    runs: list[EvalResult] = []
    payload = book[["realized_r", "outcome", "mae_r"]].to_numpy()
    for _ in range(n_sims):
        order = rng.permutation(len(book))
        shuffled = book.copy()
        shuffled[["realized_r", "outcome", "mae_r"]] = payload[order]
        runs.append(
            simulate_eval(
                shuffled,
                plan=plan,
                risk_usd=risk_usd,
                max_slots=max_slots,
                one_per_symbol=one_per_symbol,
                guard_open_risk=guard_open_risk,
                prepared=True,
            )
        )
    return runs


def book_stats(trades: pd.DataFrame) -> dict[str, Any]:
    book = prepare_trades(trades)
    if book.empty:
        return {"n": 0}
    wins = book[book["outcome"] == "WIN"]
    losses = book[book["outcome"] == "LOSS"]
    wr = len(wins) / len(book)
    exp = float(book["realized_r"].mean())
    win_r = float(wins["realized_r"].sum()) if len(wins) else 0.0
    loss_r = float(len(losses))
    pf = win_r / loss_r if loss_r else float("inf")
    return {
        "n": int(len(book)),
        "win_pct": round(100.0 * wr, 2),
        "expectancy_r": round(exp, 4),
        "pf": round(pf, 3) if np.isfinite(pf) else None,
        "avg_rr": round(float(book.loc[book["outcome"] == "WIN", "realized_r"].mean()), 3)
        if len(wins)
        else None,
        "avg_risk_pct": round(100.0 * float(book["risk_pct"].mean()), 3),
        "start": str(book["timestamp"].min()),
        "end": str(book["timestamp"].max()),
        "symbols": int(book["symbol"].nunique()),
    }


def load_books(
    *,
    tema_path: Path = TEMA_PARQUET,
    tema_15m_path: Path = TEMA_15M_PARQUET,
    channel_path: Path = CHANNEL_PARQUET,
    start: str = "2024-01-01",
    oos_start: str = "2025-01-01",
    sample: str = "oos",
) -> dict[str, pd.DataFrame]:
    window_start = oos_start if sample == "oos" else start
    books: dict[str, pd.DataFrame] = {}
    if tema_path.exists():
        books["tema_4h_aplus"] = load_tema_4h_aplus(tema_path, start=window_start)
    if tema_15m_path.exists():
        books["tema_15m_aplus"] = load_tema_aplus(
            tema_15m_path,
            timeframe="15m",
            start=window_start,
            book="tema_15m_aplus",
        )
    if channel_path.exists():
        books["channel_15m"] = load_channel_book(
            channel_path, timeframes=("15m",), start=window_start, book="channel_15m"
        )
        books["channel_1h"] = load_channel_book(
            channel_path, timeframes=("1h",), start=window_start, book="channel_1h"
        )
        books["channel_15m_1h"] = load_channel_book(
            channel_path,
            timeframes=("15m", "1h"),
            start=window_start,
            book="channel_15m_1h",
        )
    parts = [books[k] for k in ("tema_4h_aplus", "channel_15m", "channel_1h") if k in books]
    if parts:
        books["combined"] = prepare_trades(pd.concat(parts, ignore_index=True))
    return books


def run_book_suite(
    trades: pd.DataFrame,
    *,
    risk_usd: float,
    n_sims: int,
    seed: int,
    max_slots: int,
    guard_open_risk: bool,
    plan: PropPlan = TURBO_5K,
) -> dict[str, Any]:
    prepared = prepare_trades(trades)
    hist = historical_start_runs(
        prepared,
        plan=plan,
        risk_usd=risk_usd,
        max_slots=max_slots,
        guard_open_risk=guard_open_risk,
    )
    boot = bootstrap_runs(
        prepared,
        n_sims=n_sims,
        seed=seed,
        plan=plan,
        risk_usd=risk_usd,
        max_slots=max_slots,
        guard_open_risk=guard_open_risk,
    )
    shuf = shuffle_runs(
        prepared,
        n_sims=min(n_sims, 200),
        seed=seed,
        plan=plan,
        risk_usd=risk_usd,
        max_slots=max_slots,
        guard_open_risk=guard_open_risk,
    )
    full = simulate_eval(
        prepared,
        plan=plan,
        risk_usd=risk_usd,
        max_slots=max_slots,
        guard_open_risk=guard_open_risk,
        keep_curve=True,
        prepared=True,
    )
    return {
        "stats": book_stats(trades),
        "full_sample": full.to_dict(),
        "full_curve": full.curve[:: max(1, len(full.curve) // 200)] if full.curve else [],
        "historical_starts": _summarize_runs(hist),
        "bootstrap": _summarize_runs(boot),
        "shuffle": _summarize_runs(shuf),
    }


def run_all(
    *,
    tema_path: Path = TEMA_PARQUET,
    tema_15m_path: Path = TEMA_15M_PARQUET,
    channel_path: Path = CHANNEL_PARQUET,
    sample: str = "oos",
    risk_grid: Optional[list[float]] = None,
    n_sims: int = 1000,
    seed: int = 42,
    max_slots: int = 3,
    guard_open_risk: bool = True,
    books: Optional[list[str]] = None,
) -> dict[str, Any]:
    loaded = load_books(
        tema_path=tema_path,
        tema_15m_path=tema_15m_path,
        channel_path=channel_path,
        sample=sample,
    )
    wanted = books or [b for b in BOOKS if b in loaded]
    grid = risk_grid or [12.5, 20.0, 25.0, 37.5, 50.0]
    out: dict[str, Any] = {
        "plan": asdict(TURBO_5K),
        "sample": sample,
        "n_sims": n_sims,
        "seed": seed,
        "max_slots": max_slots,
        "guard_open_risk": guard_open_risk,
        "places_orders": False,
        "books": {},
    }
    for name in wanted:
        trades = loaded.get(name)
        if trades is None or trades.empty:
            out["books"][name] = {"error": "empty_or_missing"}
            continue
        print(f"Book {name}: {len(trades)} closed trades", flush=True)
        by_risk = {}
        for risk in grid:
            print(f"  {name}  risk=${risk:.1f} ...", flush=True)
            by_risk[str(risk)] = run_book_suite(
                trades,
                risk_usd=float(risk),
                n_sims=n_sims,
                seed=seed,
                max_slots=max_slots,
                guard_open_risk=guard_open_risk,
            )
        # Historical starts keep the real calendar, clustering, and daily clock.
        best_risk = max(
            grid,
            key=lambda r: (
                by_risk[str(r)]["historical_starts"]["pass_pct"],
                by_risk[str(r)]["bootstrap"]["pass_pct"],
            ),
        )
        out["books"][name] = {
            "stats": book_stats(trades),
            "best_risk_usd": best_risk,
            "by_risk": by_risk,
        }
    return out


def _print_report(report: dict[str, Any]) -> None:
    plan = report["plan"]
    print(
        f"{plan['name']}  start=${plan['start_equity']:.0f}  "
        f"target=${plan['start_equity'] + plan['profit_target']:.0f}  "
        f"floor=${plan['start_equity'] - plan['max_drawdown']:.0f}  "
        f"daily={100 * plan['daily_loss_pct']:.0f}%  sample={report['sample']}"
    )
    print("Signal-only Monte Carlo. places_orders=false\n")
    for name, block in report["books"].items():
        if "error" in block:
            print(f"{name}: {block['error']}")
            continue
        st = block["stats"]
        print(
            f"=== {name}  n={st.get('n')}  win={st.get('win_pct')}%  "
            f"E[R]={st.get('expectancy_r')}  PF={st.get('pf')}  "
            f"best_risk=${block['best_risk_usd']}"
        )
        print(
            f"  {'risk$':>7} {'hist_pass':>10} {'boot_pass':>10} "
            f"{'shuf_pass':>10} {'failDD':>8} {'failDay':>8} {'med_days':>9}"
        )
        for risk, suite in block["by_risk"].items():
            h = suite["historical_starts"]
            b = suite["bootstrap"]
            s = suite["shuffle"]
            print(
                f"  {float(risk):7.1f} {h['pass_pct']:9.1f}% {b['pass_pct']:9.1f}% "
                f"{s['pass_pct']:9.1f}% {b['fail_maxdd_pct']:7.1f}% "
                f"{b['fail_daily_pct']:7.1f}% {str(b.get('median_days_to_pass')):>9}"
            )
        print()


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Breakout Turbo Monte Carlo (signal-only)")
    p.add_argument("--tema-parquet", default=str(TEMA_PARQUET))
    p.add_argument("--tema-15m-parquet", default=str(TEMA_15M_PARQUET))
    p.add_argument("--channel-parquet", default=str(CHANNEL_PARQUET))
    p.add_argument("--sample", choices=("oos", "full"), default="oos")
    p.add_argument("--n-sims", type=int, default=1000)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--max-slots", type=int, default=3)
    p.add_argument("--risk-usd", type=float, nargs="+", default=[12.5, 20.0, 25.0, 37.5, 50.0])
    p.add_argument("--no-guard", action="store_true", help="Take fills even if open 1R exceeds remaining DD room")
    p.add_argument("--books", nargs="+", default=None, choices=list(BOOKS))
    p.add_argument(
        "--out",
        default=str(RESULTS_DIR / "prop_mc_turbo.json"),
        help="JSON report path (gitignored under results/)",
    )
    args = p.parse_args(argv)

    tema = Path(args.tema_parquet)
    tema_15m = Path(args.tema_15m_parquet)
    channel = Path(args.channel_parquet)
    if not tema.exists() and not tema_15m.exists() and not channel.exists():
        print(
            "Missing trade books. Run:\n"
            "  python -m backtest.run --tf 4h --start 2024-01-01 --split 2025-01-01 "
            "--min-adx 20 --min-atr-pct 0.4 --max-atr-pct 4.0\n"
            "  python -m backtest.run --tf 15m --start 2024-01-01 --split 2025-01-01 "
            "--out backtest/results/tema_15m\n"
            "  python -m backtest.channel_run --tf 15m 1h --start 2024-01-01 --split 2025-01-01"
        )
        return 1

    report = run_all(
        tema_path=tema,
        tema_15m_path=tema_15m,
        channel_path=channel,
        sample=args.sample,
        risk_grid=list(args.risk_usd),
        n_sims=args.n_sims,
        seed=args.seed,
        max_slots=args.max_slots,
        guard_open_risk=not args.no_guard,
        books=args.books,
    )
    _print_report(report)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    # Drop bulky curves from JSON except best-risk full sample.
    slim = json.loads(json.dumps(report, default=str))
    out.write_text(json.dumps(slim, indent=2))
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
