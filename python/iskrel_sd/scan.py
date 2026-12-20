"""Scan one symbol for Iskrel S/D tap + optional TEMA confluence (FTMO swing)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pandas as pd

from iskrel_sd.zones import SDZone, build_zones, zone_for_bar
from scanner.indicators import atr as atr_series
from scanner.signal_engine import ScanResult, compute_signal


@dataclass
class SDSetup:
    symbol: str
    timeframe: str
    side: str  # BUY | SELL
    zone: SDZone
    signal_price: float
    stop_loss: float
    take_profit: float
    bar_ts: pd.Timestamp
    tema_grade: str | None
    tema_score: float | None
    reason: str


def _grade_ok(grade: str, min_grade: str) -> bool:
    order = {"A+": 4, "A": 3, "B": 2, "C": 1, "REJECT": 0}
    return order.get(grade, 0) >= order.get(min_grade, 3)


def scan_sd_setup(
    df: pd.DataFrame,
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
    """Evaluate last **closed** bar only (drop forming)."""
    if df is None or len(df) < 120:
        return None
    closed = df.iloc[:-1] if len(df) > 1 else df
    if len(closed) < 100:
        return None
    i = len(closed) - 1
    bar = closed.iloc[i]
    bar_ts = closed.index[i]
    atr_s = atr_series(closed, 14)
    atr_now = float(atr_s.iloc[i])
    if atr_now <= 0:
        return None

    zones = build_zones(closed)
    z = zone_for_bar(float(bar["low"]), float(bar["high"]), float(bar["close"]), zones, atr_now)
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

    tema: ScanResult | None = None
    if len(closed) >= 220:
        tema = compute_signal(
            closed,
            symbol=symbol,
            timeframe=timeframe,
            htf_df=htf_df,
            daily_df=daily_df,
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

    reason = (
        f"Iskrel {z.kind} zone tap @ {z.bottom:.4g}–{z.top:.4g} · "
        f"FTMO swing {tp_rr:.0f}R · manual entry only"
    )
    if grade_s:
        reason += f" · TEMA {grade_s}"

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
        reason=reason,
    )