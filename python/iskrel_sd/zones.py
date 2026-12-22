"""Iskrel supply/demand zones from confirmed pivots + tight bases (closed-bar causal)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from scanner.indicators import atr as atr_series, pivots


@dataclass(frozen=True)
class SDZone:
    kind: str  # demand | supply
    top: float
    bottom: float
    pivot_ts: pd.Timestamp
    pivot_idx: int


def _confirmed_pivot_indices(series: pd.Series, left: int, right: int, kind: str) -> list[int]:
    pv = pivots(series, left, right, kind=kind)
    n = len(series)
    out: list[int] = []
    cutoff = n - 1 - right
    for i in range(cutoff, -1, -1):
        if not np.isnan(pv.iloc[i]):
            out.append(i)
    return out


def build_zones(
    df: pd.DataFrame,
    *,
    pivot_left: int = 5,
    pivot_right: int = 5,
    base_bars: int = 4,
    max_base_range_atr: float = 0.75,
    keep: int = 12,
) -> list[SDZone]:
    """Demand at pivot lows, supply at pivot highs (base = consolidation into pivot)."""
    if len(df) < pivot_left + pivot_right + base_bars + 20:
        return []
    atr = atr_series(df, 14)
    zones: list[SDZone] = []
    idx = df.index

    for i in _confirmed_pivot_indices(df["low"], pivot_left, pivot_right, "low"):
        start = max(0, i - base_bars + 1)
        base = df.iloc[start : i + 1]
        a = float(atr.iloc[i]) if not np.isnan(atr.iloc[i]) else 0.0
        if a <= 0:
            continue
        rng = float(base["high"].max() - base["low"].min())
        if rng / a > max_base_range_atr:
            continue
        zones.append(
            SDZone(
                kind="demand",
                top=float(base["high"].max()),
                bottom=float(base["low"].min()),
                pivot_ts=idx[i],
                pivot_idx=i,
            )
        )

    for i in _confirmed_pivot_indices(df["high"], pivot_left, pivot_right, "high"):
        start = max(0, i - base_bars + 1)
        base = df.iloc[start : i + 1]
        a = float(atr.iloc[i]) if not np.isnan(atr.iloc[i]) else 0.0
        if a <= 0:
            continue
        rng = float(base["high"].max() - base["low"].min())
        if rng / a > max_base_range_atr:
            continue
        zones.append(
            SDZone(
                kind="supply",
                top=float(base["high"].max()),
                bottom=float(base["low"].min()),
                pivot_ts=idx[i],
                pivot_idx=i,
            )
        )

    zones.sort(key=lambda z: z.pivot_idx, reverse=True)
    return zones[:keep]


def zone_for_bar(
    bar_low: float,
    bar_high: float,
    bar_close: float,
    zones: list[SDZone],
    atr_now: float,
    *,
    proximity_atr: float = 0.35,
) -> SDZone | None:
    """Return the freshest zone tapped on this closed bar (rejection-style)."""
    if atr_now <= 0:
        return None
    pad = proximity_atr * atr_now
    for z in zones:
        if z.kind == "demand":
            if bar_low <= z.top + pad and bar_close >= z.top - pad:
                return z
        else:
            if bar_high >= z.bottom - pad and bar_close <= z.bottom + pad:
                return z
    return None