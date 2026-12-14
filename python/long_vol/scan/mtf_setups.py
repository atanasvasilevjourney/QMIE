"""
Closed-bar setup labels: Donchian + rolling VWAP bands (signal-only).

Evaluates the **last fully closed** bar only (caller passes history including it).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from scanner.indicators import atr, rsi

from long_vol.features.long_vol_features import _rolling_vwap


@dataclass(frozen=True)
class SetupHit:
    setup: str
    timeframe: str
    detail: str = ""


def _donchian(df: pd.DataFrame, n: int) -> tuple[pd.Series, pd.Series]:
    up = df["high"].rolling(n, min_periods=n).max().shift(1)
    dn = df["low"].rolling(n, min_periods=n).min().shift(1)
    return up, dn


def detect_setups_on_closed_bar(
    df: pd.DataFrame,
    *,
    timeframe: str,
    donchian_n: int = 20,
    vwap_bars: int = 96,
    vwap_std_mult: float = 2.0,
) -> list[SetupHit]:
    """Return setup tags for the last row when enough history exists."""
    work = df.sort_index()
    need = max(donchian_n + 3, vwap_bars + 3)
    if len(work) < need:
        return []

    h = work.iloc[-2]
    c = work.iloc[-1]
    up, dn = _donchian(work, donchian_n)
    don_up = float(up.iloc[-1])
    don_dn = float(dn.iloc[-1])
    if np.isnan(don_up) or np.isnan(don_dn):
        return []

    hits: list[SetupHit] = []
    close = float(c["close"])
    high = float(c["high"])
    low = float(c["low"])
    prev_close = float(h["close"])

    # Donchian breakout (close through prior channel)
    if close > don_up and prev_close <= don_up:
        hits.append(SetupHit("donchian_breakout_long", timeframe))
    if close < don_dn and prev_close >= don_dn:
        hits.append(SetupHit("donchian_breakout_short", timeframe))

    # Failed breakout / fade (re-entry inside channel)
    if prev_close > don_up and close < don_up:
        hits.append(SetupHit("donchian_fade_long", timeframe, "failed upside break"))
    if prev_close < don_dn and close > don_dn:
        hits.append(SetupHit("donchian_fade_short", timeframe, "failed downside break"))

    # Reject from upper band (touch/hold above, close back below)
    if high >= don_up and close < don_up:
        hits.append(SetupHit("donchian_reject_upper", timeframe))

    if low <= don_dn and close > don_dn:
        hits.append(SetupHit("donchian_reject_lower", timeframe))

    tp = (work["high"] + work["low"] + work["close"]) / 3.0
    vwap = _rolling_vwap(tp, work["volume"], vwap_bars)
    resid = tp - vwap
    band_std = resid.rolling(vwap_bars, min_periods=vwap_bars).std()
    upper2 = vwap + vwap_std_mult * band_std
    lower2 = vwap - vwap_std_mult * band_std

    v = float(vwap.iloc[-1])
    u2 = float(upper2.iloc[-1])
    l2 = float(lower2.iloc[-1])
    prev_v = float(vwap.iloc[-2]) if len(vwap) > 1 else v

    if not np.isnan(v) and not np.isnan(u2):
        if prev_close <= prev_v and close > v:
            hits.append(SetupHit("vwap_breakout_long", timeframe))
        if prev_close >= prev_v and close < v:
            hits.append(SetupHit("vwap_breakout_short", timeframe))
        if float(h["close"]) > u2 and close < v:
            hits.append(SetupHit("vwap_fade_long", timeframe, "from +2σ band"))
        if float(h["close"]) < l2 and close > v:
            hits.append(SetupHit("vwap_fade_short", timeframe, "from -2σ band"))

    atr14 = float(atr(work, 14).iloc[-1])
    dist_atr = (close - v) / atr14 if atr14 > 0 and not np.isnan(v) else float("nan")
    rsi14 = float(rsi(work["close"], 14).iloc[-1])
    if not np.isnan(dist_atr) and dist_atr > 2.5 and rsi14 > 70:
        hits.append(SetupHit("extended_long_vol", timeframe, f"dist_atr={dist_atr:.2f} rsi={rsi14:.0f}"))
    if not np.isnan(dist_atr) and dist_atr < -2.5 and rsi14 < 30:
        hits.append(SetupHit("extended_short_vol", timeframe, f"dist_atr={dist_atr:.2f} rsi={rsi14:.0f}"))

    return hits