"""Market structure: HL intact → prior swing high as sell-side liquidity target."""
from __future__ import annotations

import pandas as pd

from iskrel_liq.levels import _confirmed_pivot_points


def liquidity_swing_high_target(
    df: pd.DataFrame,
    bar_i: int,
    entry: float,
    atr_now: float,
    *,
    lookback: int = 96,
    pivot_left: int = 3,
    pivot_right: int = 3,
) -> float | None:
    """
    Nearest pivot high above `entry` where price after that high did **not**
    make a lower low than the swing low before the high (user: high didn't make a new low).
    """
    if atr_now <= 0 or bar_i < lookback:
        return None
    pad = 0.05 * atr_now
    highs = sorted(
        _confirmed_pivot_points(df["high"], bar_i, left=pivot_left, right=pivot_right, kind="high"),
        key=lambda x: x[0],
    )
    lows = sorted(
        _confirmed_pivot_points(df["low"], bar_i, left=pivot_left, right=pivot_right, kind="low"),
        key=lambda x: x[0],
    )
    if not highs or len(lows) < 2:
        return None
    start_idx = max(0, bar_i - lookback)
    best: float | None = None
    for hi_idx, hi_px in highs:
        if hi_idx < start_idx or hi_px <= entry + pad:
            continue
        lows_before = [lv for lv in lows if lv[0] < hi_idx]
        lows_after = [lv for lv in lows if hi_idx < lv[0] <= bar_i]
        if not lows_before or not lows_after:
            continue
        ref_low = lows_before[-1][1]
        min_after = min(lv[1] for lv in lows_after)
        if min_after < ref_low - pad:
            continue
        if best is None or hi_px < best:
            best = hi_px
    return best


def liquidity_swing_low_target(
    df: pd.DataFrame,
    bar_i: int,
    entry: float,
    atr_now: float,
    *,
    lookback: int = 96,
    pivot_left: int = 3,
    pivot_right: int = 3,
) -> float | None:
    """Mirror for short channel breakdown: LH intact → swing low liquidity below."""
    if atr_now <= 0 or bar_i < lookback:
        return None
    pad = 0.05 * atr_now
    highs = sorted(
        _confirmed_pivot_points(df["high"], bar_i, left=pivot_left, right=pivot_right, kind="high"),
        key=lambda x: x[0],
    )
    lows = sorted(
        _confirmed_pivot_points(df["low"], bar_i, left=pivot_left, right=pivot_right, kind="low"),
        key=lambda x: x[0],
    )
    if not lows or len(highs) < 2:
        return None
    start_idx = max(0, bar_i - lookback)
    best: float | None = None
    for lo_idx, lo_px in lows:
        if lo_idx < start_idx or lo_px >= entry - pad:
            continue
        highs_before = [hv for hv in highs if hv[0] < lo_idx]
        highs_after = [hv for hv in highs if lo_idx < hv[0] <= bar_i]
        if not highs_before or not highs_after:
            continue
        ref_hi = highs_before[-1][1]
        max_after = max(hv[1] for hv in highs_after)
        if max_after > ref_hi + pad:
            continue
        if best is None or lo_px > best:
            best = lo_px
    return best