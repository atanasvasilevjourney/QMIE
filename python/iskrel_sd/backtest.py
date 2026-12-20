"""Historical walk-forward for Iskrel S/D setups (QMIE klines + optional TEMA)."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

import pandas as pd

from backtest.runner import WARMUP_BARS, _evaluate_outcome
from iskrel_sd.scan import SDSetup, _grade_ok
from iskrel_sd.zones import build_zones, zone_for_bar
from scanner.indicators import atr as atr_series
from scanner.signal_engine import compute_signal

logger = logging.getLogger(__name__)

WINDOW = 400


@dataclass
class SDBacktestRow:
    symbol: str
    timeframe: str
    timestamp: pd.Timestamp
    side: str
    zone_kind: str
    tema_grade: str | None
    entry: float
    stop_loss: float
    take_profit: float
    rr_ratio: float
    outcome: str
    bars_to_outcome: int | None
    realized_r: float | None


def sd_setup_at_bar(
    df: pd.DataFrame,
    bar_i: int,
    *,
    symbol: str,
    timeframe: str,
    htf_df: pd.DataFrame | None = None,
    daily_df: pd.DataFrame | None = None,
    require_tema: bool = True,
    min_tema_grade: str = "A",
    min_adx: float = 0.0,
    sl_atr_pad: float = 0.3,
    tp_rr: float = 2.0,
) -> Optional[SDSetup]:
    if bar_i < 100 or bar_i >= len(df):
        return None
    closed = df.iloc[: bar_i + 1]
    bar = closed.iloc[-1]
    bar_ts = closed.index[-1]
    atr_s = atr_series(closed, 14)
    atr_now = float(atr_s.iloc[-1])
    if atr_now <= 0:
        return None

    zones = build_zones(closed)
    z = zone_for_bar(
        float(bar["low"]),
        float(bar["high"]),
        float(bar["close"]),
        zones,
        atr_now,
    )
    if z is None:
        return None

    side = "BUY" if z.kind == "demand" else "SELL"
    price = float(bar["close"])
    if side == "BUY":
        sl = z.bottom - sl_atr_pad * atr_now
        risk = price - sl
        tp = price + tp_rr * risk if risk > 0 else price + tp_rr * atr_now
    else:
        sl = z.top + sl_atr_pad * atr_now
        risk = sl - price
        tp = price - tp_rr * risk if risk > 0 else price - tp_rr * atr_now

    tema = None
    slice_base = closed.iloc[max(0, len(closed) - WINDOW) :]
    need_tema = require_tema or min_adx > 0
    if need_tema and len(slice_base) >= 220:
        bar_ts_cut = closed.index[-1]
        htf_slice = None
        if htf_df is not None and len(htf_df) >= 10:
            htf_slice = htf_df.loc[:bar_ts_cut].iloc[-WINDOW:]
        daily_slice = None
        if daily_df is not None and len(daily_df) >= 200:
            daily_slice = daily_df.loc[:bar_ts_cut]
        tema = compute_signal(
            slice_base,
            symbol=symbol,
            timeframe=timeframe,
            htf_df=htf_slice,
            daily_df=daily_slice,
        )

    grade_s: str | None = None
    score_f: float | None = None
    if tema is not None:
        grade_s = str(tema.grade)
        score_f = float(tema.score)

    if require_tema:
        if tema is None or tema.side != side:
            return None
        if not _grade_ok(grade_s or "REJECT", min_tema_grade):
            return None
        if min_adx > 0 and float(tema.adx_value) < min_adx:
            return None

    return SDSetup(
        symbol=symbol,
        timeframe=timeframe.lower(),
        side=side,
        zone=z,
        signal_price=price,
        stop_loss=round(sl, 8),
        take_profit=round(tp, 8),
        bar_ts=bar_ts,
        tema_grade=grade_s,
        tema_score=score_f,
        reason="backtest",
    )


def run_sd_backtest(
    df: pd.DataFrame,
    *,
    symbol: str,
    timeframe: str,
    htf_df: pd.DataFrame | None = None,
    daily_df: pd.DataFrame | None = None,
    require_tema: bool = True,
    min_tema_grade: str = "A",
    min_adx: float = 0.0,
    tp_rr: float = 2.0,
    max_lookahead: int = 100,
) -> list[SDBacktestRow]:
    rows: list[SDBacktestRow] = []
    n = len(df)
    for i in range(max(WARMUP_BARS, 120), n - 1):
        setup = sd_setup_at_bar(
            df,
            i,
            symbol=symbol,
            timeframe=timeframe,
            htf_df=htf_df,
            daily_df=daily_df,
            require_tema=require_tema,
            min_tema_grade=min_tema_grade,
            min_adx=min_adx,
            tp_rr=tp_rr,
        )
        if setup is None:
            continue
        risk = abs(setup.signal_price - setup.stop_loss)
        reward = abs(setup.take_profit - setup.signal_price)
        rr = reward / risk if risk > 0 else 0.0
        outcome, bars, mae, mfe = _evaluate_outcome(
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
            SDBacktestRow(
                symbol=symbol,
                timeframe=timeframe,
                timestamp=setup.bar_ts,
                side=setup.side,
                zone_kind=setup.zone.kind,
                tema_grade=setup.tema_grade,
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


def summarize_rows(rows: list[SDBacktestRow]) -> dict[str, float]:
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