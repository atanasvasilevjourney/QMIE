"""Historical walk-forward for Iskrel S/D setups (QMIE klines + optional TEMA)."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

import pandas as pd

from backtest.runner import WARMUP_BARS, _evaluate_outcome
from iskrel_sd.exhaustion import ExhaustionConfig
from iskrel_sd.scan import SDSetup, scan_sd_setup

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
    lane: str = "exhaustion",
    require_exhaustion: bool = False,
    exhaustion_cfg: ExhaustionConfig | None = None,
) -> Optional[SDSetup]:
    if bar_i < 100 or bar_i >= len(df):
        return None
    end = min(bar_i + 2, len(df))
    window = df.iloc[:end]
    if len(window) < 2:
        return None
    bar_ts = df.index[bar_i]
    htf_slice = htf_df.loc[:bar_ts] if htf_df is not None and len(htf_df) else None
    daily_slice = daily_df.loc[:bar_ts] if daily_df is not None and len(daily_df) else None
    return scan_sd_setup(
        window,
        symbol=symbol,
        timeframe=timeframe,
        htf_df=htf_slice,
        daily_df=daily_slice,
        require_tema=require_tema,
        min_tema_grade=min_tema_grade,
        min_adx=min_adx,
        sl_atr_pad=sl_atr_pad,
        tp_rr=tp_rr,
        lane=lane,
        require_exhaustion=require_exhaustion,
        exhaustion_cfg=exhaustion_cfg,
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
    lane: str = "exhaustion",
    require_exhaustion: bool = False,
    exhaustion_cfg: ExhaustionConfig | None = None,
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
            lane=lane,
            require_exhaustion=require_exhaustion,
            exhaustion_cfg=exhaustion_cfg,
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