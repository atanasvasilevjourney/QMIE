"""Liquidity sweep + impulse on closed bar (equal highs/lows, wick targets)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pandas as pd

from iskrel_liq.levels import find_liquidity_pools, nearest_wick_target
from scanner.indicators import atr as atr_series
from scanner.signal_engine import ScanResult, compute_signal


@dataclass
class LiqSetup:
    symbol: str
    timeframe: str
    side: str
    pool_kind: str
    pool_level: float
    pool_touches: int
    signal_price: float
    stop_loss: float
    take_profit: float
    bar_ts: pd.Timestamp
    sweep_low: float
    sweep_high: float
    tema_grade: str | None
    tema_score: float | None
    reason: str


def _grade_ok(grade: str, min_grade: str) -> bool:
    order = {"A+": 4, "A": 3, "B": 2, "C": 1, "REJECT": 0}
    return order.get(grade, 0) >= order.get(min_grade, 3)


def _bar_metrics(bar: pd.Series) -> tuple[float, float, float, float, float]:
    o, h, l, c = float(bar["open"]), float(bar["high"]), float(bar["low"]), float(bar["close"])
    body_top = max(o, c)
    body_bot = min(o, c)
    rng = max(h - l, 1e-12)
    upper_wick = h - body_top
    lower_wick = body_bot - l
    return rng, upper_wick, lower_wick, body_top, body_bot


def _sweep_buy(
    bar: pd.Series,
    pool_level: float,
    atr_now: float,
    *,
    penetration_atr: float,
    impulse_range_atr: float,
    min_wick_pct: float,
) -> bool:
    rng, _, lower_wick, _, _ = _bar_metrics(bar)
    low, close = float(bar["low"]), float(bar["close"])
    pen = penetration_atr * atr_now
    if low >= pool_level - pen:
        return False
    if close <= pool_level:
        return False
    if lower_wick / rng < min_wick_pct:
        return False
    if rng < impulse_range_atr * atr_now:
        return False
    if close <= float(bar["open"]):
        return False
    return True


def _sweep_sell(
    bar: pd.Series,
    pool_level: float,
    atr_now: float,
    *,
    penetration_atr: float,
    impulse_range_atr: float,
    min_wick_pct: float,
) -> bool:
    rng, upper_wick, _, _, _ = _bar_metrics(bar)
    high, close = float(bar["high"]), float(bar["close"])
    pen = penetration_atr * atr_now
    if high <= pool_level + pen:
        return False
    if close >= pool_level:
        return False
    if upper_wick / rng < min_wick_pct:
        return False
    if rng < impulse_range_atr * atr_now:
        return False
    if close >= float(bar["open"]):
        return False
    return True


def liq_setup_at_bar(
    df: pd.DataFrame,
    bar_i: int,
    *,
    symbol: str,
    timeframe: str,
    htf_df: pd.DataFrame | None = None,
    daily_df: pd.DataFrame | None = None,
    require_tema: bool = False,
    min_tema_grade: str = "A",
    min_adx: float = 0.0,
    sl_atr_pad: float = 0.25,
    eq_tol_atr: float = 0.25,
    min_touches: int = 2,
    penetration_atr: float = 0.12,
    impulse_range_atr: float = 0.85,
    min_wick_pct: float = 0.30,
    min_tp_rr: float = 0.0,
    pivot_left: int = 3,
    pivot_right: int = 3,
) -> Optional[LiqSetup]:
    if bar_i < 100 or bar_i >= len(df):
        return None
    closed = df.iloc[: bar_i + 1]
    bar = closed.iloc[-1]
    bar_ts = closed.index[-1]
    atr_s = atr_series(closed, 14)
    atr_now = float(atr_s.iloc[bar_i])
    if atr_now <= 0:
        return None

    buy_pools, sell_pools = find_liquidity_pools(
        closed,
        bar_i,
        atr_now,
        pivot_left=pivot_left,
        pivot_right=pivot_right,
        eq_tol_atr=eq_tol_atr,
        min_touches=min_touches,
    )

    side: str | None = None
    pool = None
    for p in buy_pools:
        if _sweep_buy(
            bar,
            p.level,
            atr_now,
            penetration_atr=penetration_atr,
            impulse_range_atr=impulse_range_atr,
            min_wick_pct=min_wick_pct,
        ):
            side, pool = "BUY", p
            break
    if side is None:
        for p in sell_pools:
            if _sweep_sell(
                bar,
                p.level,
                atr_now,
                penetration_atr=penetration_atr,
                impulse_range_atr=impulse_range_atr,
                min_wick_pct=min_wick_pct,
            ):
                side, pool = "SELL", p
                break
    if side is None or pool is None:
        return None

    price = float(bar["close"])
    if side == "BUY":
        sl = float(bar["low"]) - sl_atr_pad * atr_now
        tp = nearest_wick_target(closed, bar_i, side, price, sell_pools, buy_pools, atr_now)
        if tp <= price:
            tp = price + 1.5 * atr_now
    else:
        sl = float(bar["high"]) + sl_atr_pad * atr_now
        tp = nearest_wick_target(closed, bar_i, side, price, sell_pools, buy_pools, atr_now)
        if tp >= price:
            tp = price - 1.5 * atr_now

    risk = abs(price - sl)
    if risk <= 0:
        return None
    reward = abs(tp - price)
    rr = reward / risk
    if min_tp_rr > 0 and rr < min_tp_rr:
        return None

    tema: ScanResult | None = None
    if len(closed) >= 220 and (require_tema or min_adx > 0):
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

    pool_label = "equal lows" if pool.kind == "buy_side" else "equal highs"
    reason = (
        f"Liq sweep {pool_label} @ {pool.level:.4g} ({pool.touch_count} taps) · "
        f"impulse wick capture · TP wick/eq pool · manual entry only"
    )
    if grade_s:
        reason += f" · TEMA {grade_s}"

    return LiqSetup(
        symbol=symbol,
        timeframe=timeframe.lower(),
        side=side,
        pool_kind=pool.kind,
        pool_level=round(pool.level, 8),
        pool_touches=pool.touch_count,
        signal_price=price,
        stop_loss=round(sl, 8),
        take_profit=round(tp, 8),
        bar_ts=bar_ts,
        sweep_low=float(bar["low"]),
        sweep_high=float(bar["high"]),
        tema_grade=grade_s,
        tema_score=score_f,
        reason=reason,
    )


def scan_liq_setup(
    df: pd.DataFrame,
    *,
    symbol: str,
    timeframe: str,
    htf_df: pd.DataFrame | None = None,
    daily_df: pd.DataFrame | None = None,
    require_tema: bool = False,
    min_tema_grade: str = "A",
    min_adx: float = 0.0,
    sl_atr_pad: float = 0.25,
    eq_tol_atr: float = 0.25,
    min_touches: int = 2,
    penetration_atr: float = 0.12,
    impulse_range_atr: float = 0.85,
    min_wick_pct: float = 0.30,
    min_tp_rr: float = 0.0,
    pivot_left: int = 3,
    pivot_right: int = 3,
) -> Optional[LiqSetup]:
    """Last closed bar: sweep equal lows/highs, impulse candle, TP at opposing wick pool."""
    if df is None or len(df) < 120:
        return None
    from channel.features import closed_slice

    closed = closed_slice(df, drop_forming=True, timeframe=timeframe)
    if len(closed) < 100:
        return None
    return liq_setup_at_bar(
        closed,
        len(closed) - 1,
        symbol=symbol,
        timeframe=timeframe,
        htf_df=htf_df,
        daily_df=daily_df,
        require_tema=require_tema,
        min_tema_grade=min_tema_grade,
        min_adx=min_adx,
        sl_atr_pad=sl_atr_pad,
        eq_tol_atr=eq_tol_atr,
        min_touches=min_touches,
        penetration_atr=penetration_atr,
        impulse_range_atr=impulse_range_atr,
        min_wick_pct=min_wick_pct,
        min_tp_rr=min_tp_rr,
        pivot_left=pivot_left,
        pivot_right=pivot_right,
    )