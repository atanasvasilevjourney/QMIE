"""Envelope channel exits: TP1 → BE → TP2 → TP3 (opposite band), sized legs."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Optional

import pandas as pd

from backtest.runner import MAX_LOOKAHEAD

Tp1Mode = Literal["1r", "kc_mid"]


@dataclass(frozen=True)
class LadderLegWeights:
    tp1: float = 0.30
    tp2: float = 0.30
    runner: float = 0.40

    def __post_init__(self) -> None:
        total = self.tp1 + self.tp2 + self.runner
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"ladder weights must sum to 1.0, got {total}")


@dataclass(frozen=True)
class LadderPlan:
    tp1_mode: Tp1Mode
    weights: LadderLegWeights = LadderLegWeights()
    tp2_r_mult: float = 1.5
    be_after_tp1: bool = True


def ladder_prices(
    side: str,
    entry: float,
    stop: float,
    *,
    kc_mid: float,
    kc_upper: float,
    kc_lower: float,
    plan: LadderPlan,
) -> Optional[tuple[float, float, float]]:
    """Return (tp1, tp2, tp3) in trade direction; None if levels are invalid."""
    risk = abs(entry - stop)
    if risk <= 0:
        return None
    buy = side.upper() == "BUY"
    if plan.tp1_mode == "1r":
        tp1 = entry + risk if buy else entry - risk
    else:
        tp1 = float(kc_mid)
    tp2 = entry + plan.tp2_r_mult * risk if buy else entry - plan.tp2_r_mult * risk
    tp3 = float(kc_upper) if buy else float(kc_lower)

    if buy:
        if not (tp1 > entry and tp2 > tp1 and tp3 >= tp2):
            return None
    else:
        if not (tp1 < entry and tp2 < tp1 and tp3 <= tp2):
            return None
    return tp1, tp2, tp3


def _r_at(side: str, entry: float, price: float, risk: float) -> float:
    if risk <= 0:
        return 0.0
    buy = side.upper() == "BUY"
    return (price - entry) / risk if buy else (entry - price) / risk


def evaluate_ladder(
    df: pd.DataFrame,
    signal_idx: int,
    side: str,
    entry: float,
    stop: float,
    *,
    kc_mid: float,
    kc_upper: float,
    kc_lower: float,
    plan: LadderPlan,
    max_lookahead: int = MAX_LOOKAHEAD,
) -> tuple[str, Optional[int], Optional[float], bool, bool, bool]:
    """
  Bar-forward ladder with conservative same-bar stop priority.

  Returns (outcome, bars, realized_r, tp1_hit, tp2_hit, tp3_hit).
    """
    prices = ladder_prices(
        side,
        entry,
        stop,
        kc_mid=kc_mid,
        kc_upper=kc_upper,
        kc_lower=kc_lower,
        plan=plan,
    )
    if prices is None:
        return "OPEN", None, None, False, False, False

    tp1, tp2, tp3 = prices
    risk = abs(entry - stop)
    w = plan.weights
    buy = side.upper() == "BUY"

    active_stop = stop
    locked_r = 0.0
    hit1 = hit2 = hit3 = False
    rem_w = 1.0

    for offset in range(1, max_lookahead + 1):
        i = signal_idx + offset
        if i >= len(df):
            break
        hi = float(df["high"].iloc[i])
        lo = float(df["low"].iloc[i])

        if buy:
            sl_hit = lo <= active_stop
        else:
            sl_hit = hi >= active_stop

        if sl_hit:
            if not hit1:
                return "LOSS", offset, -1.0, False, False, False
            be_r = _r_at(side, entry, active_stop, risk)
            total = locked_r + rem_w * be_r
            tag = "WIN" if total > 0 else "LOSS"
            return tag, offset, total, hit1, hit2, hit3

        # One new target per bar (no same-bar TP1→TP3 stack).
        if not hit1:
            touch = hi >= tp1 if buy else lo <= tp1
            if touch:
                hit1 = True
                locked_r += w.tp1 * _r_at(side, entry, tp1, risk)
                rem_w -= w.tp1
                if plan.be_after_tp1:
                    active_stop = entry
        elif not hit2:
            touch = hi >= tp2 if buy else lo <= tp2
            if touch:
                hit2 = True
                locked_r += w.tp2 * _r_at(side, entry, tp2, risk)
                rem_w -= w.tp2
        elif not hit3:
            touch = hi >= tp3 if buy else lo <= tp3
            if touch:
                hit3 = True
                locked_r += w.runner * _r_at(side, entry, tp3, risk)
                rem_w -= w.runner
                tag = "WIN" if locked_r > 0 else "LOSS"
                return tag, offset, locked_r, hit1, hit2, hit3

    if hit3 or hit2 or hit1:
        be_r = _r_at(side, entry, active_stop, risk) if rem_w > 0 else 0.0
        total = locked_r + rem_w * be_r
        return "OPEN", None, total, hit1, hit2, hit3
    return "OPEN", None, None, hit1, hit2, hit3