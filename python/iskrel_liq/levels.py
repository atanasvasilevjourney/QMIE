"""Equal highs / equal lows liquidity pools (causal pivots only)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from scanner.indicators import pivots


@dataclass(frozen=True)
class LiqPool:
    """buy_side = resting liquidity below equal lows; sell_side = above equal highs."""

    kind: str
    level: float
    touch_count: int
    last_pivot_idx: int


def _confirmed_pivot_points(
    series: pd.Series,
    bar_i: int,
    *,
    left: int,
    right: int,
    kind: str,
) -> list[tuple[int, float]]:
    """Pivots known at bar_i (confirmed: pivot_index + right <= bar_i)."""
    pv = pivots(series, left, right, kind=kind)
    out: list[tuple[int, float]] = []
    for idx in range(len(series)):
        if idx + right > bar_i:
            continue
        v = pv.iloc[idx]
        if not np.isnan(v):
            out.append((idx, float(v)))
    return out


def _cluster_equal(
    points: list[tuple[int, float]],
    tol: float,
    *,
    kind: str,
    min_touches: int,
) -> list[LiqPool]:
    if tol <= 0 or len(points) < min_touches:
        return []
    remaining = sorted(points, key=lambda x: x[0], reverse=True)
    pools: list[LiqPool] = []
    while remaining:
        seed_idx, seed_px = remaining.pop(0)
        group = [(seed_idx, seed_px)]
        rest: list[tuple[int, float]] = []
        for idx, px in remaining:
            if abs(px - seed_px) <= tol:
                group.append((idx, px))
            else:
                rest.append((idx, px))
        remaining = rest
        if len(group) >= min_touches:
            level = sum(p for _, p in group) / len(group)
            pools.append(
                LiqPool(
                    kind=kind,
                    level=level,
                    touch_count=len(group),
                    last_pivot_idx=max(i for i, _ in group),
                )
            )
    pools.sort(key=lambda p: p.last_pivot_idx, reverse=True)
    return pools


def find_liquidity_pools(
    df: pd.DataFrame,
    bar_i: int,
    atr_now: float,
    *,
    pivot_left: int = 3,
    pivot_right: int = 3,
    eq_tol_atr: float = 0.25,
    min_touches: int = 2,
) -> tuple[list[LiqPool], list[LiqPool]]:
    """Return (buy_side equal-low pools, sell_side equal-high pools) at bar_i."""
    if bar_i < pivot_left + pivot_right + 5 or atr_now <= 0:
        return [], []
    tol = eq_tol_atr * atr_now
    lows = _confirmed_pivot_points(
        df["low"], bar_i, left=pivot_left, right=pivot_right, kind="low"
    )
    highs = _confirmed_pivot_points(
        df["high"], bar_i, left=pivot_left, right=pivot_right, kind="high"
    )
    buy_pools = _cluster_equal(lows, tol, kind="buy_side", min_touches=min_touches)
    sell_pools = _cluster_equal(highs, tol, kind="sell_side", min_touches=min_touches)
    return buy_pools, sell_pools


def nearest_wick_target(
    df: pd.DataFrame,
    bar_i: int,
    side: str,
    entry: float,
    sell_pools: list[LiqPool],
    buy_pools: list[LiqPool],
    atr_now: float,
    *,
    lookback: int = 48,
) -> float:
    """TP at opposing equal pool or recent wick extreme (liquidity magnet)."""
    pad = 0.05 * atr_now
    if side == "BUY":
        above = [p for p in sell_pools if p.level > entry + pad]
        if above:
            return min(above, key=lambda p: p.level).level
        start = max(0, bar_i - lookback)
        wicks = float(df["high"].iloc[start : bar_i + 1].max())
        return max(wicks, entry + atr_now)
    below = [p for p in buy_pools if p.level < entry - pad]
    if below:
        return max(below, key=lambda p: p.level).level
    start = max(0, bar_i - lookback)
    wicks = float(df["low"].iloc[start : bar_i + 1].min())
    return min(wicks, entry - atr_now)