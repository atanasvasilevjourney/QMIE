"""Walk-forward backtest for Iskrel liquidity sweeps."""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from backtest.runner import WARMUP_BARS, _evaluate_outcome
from iskrel_liq.scan import liq_setup_at_bar


@dataclass
class LiqBacktestRow:
    symbol: str
    timeframe: str
    timestamp: pd.Timestamp
    side: str
    pool_kind: str
    entry: float
    stop_loss: float
    take_profit: float
    rr_ratio: float
    outcome: str
    bars_to_outcome: int | None
    realized_r: float | None


def run_liq_backtest(
    df: pd.DataFrame,
    *,
    symbol: str,
    timeframe: str,
    htf_df: pd.DataFrame | None = None,
    daily_df: pd.DataFrame | None = None,
    require_tema: bool = False,
    min_tema_grade: str = "A",
    min_adx: float = 0.0,
    max_lookahead: int = 100,
    **scan_kw,
) -> list[LiqBacktestRow]:
    rows: list[LiqBacktestRow] = []
    n = len(df)
    for i in range(max(WARMUP_BARS, 120), n - 1):
        setup = liq_setup_at_bar(
            df,
            i,
            symbol=symbol,
            timeframe=timeframe,
            htf_df=htf_df,
            daily_df=daily_df,
            require_tema=require_tema,
            min_tema_grade=min_tema_grade,
            min_adx=min_adx,
            **scan_kw,
        )
        if setup is None:
            continue
        risk = abs(setup.signal_price - setup.stop_loss)
        reward = abs(setup.take_profit - setup.signal_price)
        rr = reward / risk if risk > 0 else 0.0
        outcome, bars, _, _ = _evaluate_outcome(
            df,
            i,
            setup.side,
            setup.signal_price,
            setup.take_profit,
            setup.stop_loss,
            max_lookahead=max_lookahead,
        )
        if outcome == "WIN":
            realized = rr
        elif outcome == "LOSS":
            realized = -1.0
        else:
            realized = None
        rows.append(
            LiqBacktestRow(
                symbol=symbol,
                timeframe=timeframe,
                timestamp=setup.bar_ts,
                side=setup.side,
                pool_kind=setup.pool_kind,
                entry=setup.signal_price,
                stop_loss=setup.stop_loss,
                take_profit=setup.take_profit,
                rr_ratio=round(rr, 3),
                outcome=outcome,
                bars_to_outcome=bars,
                realized_r=realized,
            )
        )
    return rows


def summarize_rows(rows: list[LiqBacktestRow]) -> dict[str, float]:
    closed = [r for r in rows if r.outcome in ("WIN", "LOSS")]
    if not closed:
        return {"n": 0, "win_pct": float("nan"), "expectancy_r": float("nan"), "pf": float("nan")}
    wins = [r for r in closed if r.outcome == "WIN"]
    win_pct = len(wins) / len(closed)
    exp = sum(r.realized_r or 0 for r in closed) / len(closed)
    wins_r = sum(r.realized_r or 0 for r in wins)
    losses_r = float(len(closed) - len(wins))
    pf = wins_r / losses_r if losses_r else float("inf")
    return {
        "n": len(closed),
        "win_pct": win_pct,
        "expectancy_r": exp,
        "pf": pf,
    }