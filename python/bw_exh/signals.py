"""Breakout and mean-reversion setups on the last closed bar.

Breakout long: close crosses above the prior Donchian high, close is above
the EMA, and price is not already inside (or kissing) an exhaustion high.
Target the next exhaustion high when it still pays, otherwise a fixed R.

Mean-reversion short: first close inside an exhaustion high while the
close z-score is extended. Stop is the zone top. Target is the nearest
exhaustion low when that distance clears the minimum R, otherwise the
fixed multiple. The mirror is breakout short and mean-reversion long.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Literal, Optional

import pandas as pd

from models import Side

from bw_exh.config import BwConfig
from bw_exh.zones import Zone, ZoneBook, run_zones

BwMode = Literal["breakout", "mean_reversion"]


@dataclass(frozen=True)
class BwSetup:
    symbol: str
    timeframe: str
    mode: BwMode
    side: Side
    bar_ts: pd.Timestamp
    signal_price: float
    stop_loss: float
    take_profit: float
    reason: str
    features: dict[str, Any] = field(default_factory=dict)


def _finite(value: float) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(value)


def _blocks_breakout(zones: list[Zone], *, bullish_zone: bool, close: float, atr: float, pad: float) -> bool:
    """True when an exhaustion zone is already on top of the breakout."""
    band = pad * atr
    for z in zones:
        if z.bullish is not bullish_zone:
            continue
        if z.bottom - band <= close <= z.top + band:
            return True
    return False


def _mr_short(book: ZoneBook, cfg: BwConfig) -> Optional[tuple[Zone, float, float, str, float]]:
    ctx = book.ctx
    if ctx is None or not _finite(ctx.zscore) or ctx.zscore < cfg.z_entry:
        return None
    touches = [z for z in book.last_touches if not z.bullish and z.score >= cfg.min_score]
    best: Optional[tuple[Zone, float, float, str, float]] = None
    for z in touches:
        entry = ctx.close
        stop = z.top
        risk = stop - entry
        if risk <= 0:
            continue
        supports = [b for b in book.active if b.bullish and b.top < entry]
        if supports:
            nearest = max(supports, key=lambda b: b.top)
            tp = nearest.top
            kind = "exh_low"
        else:
            tp = entry - cfg.fallback_rr * risk
            kind = "rr"
        reward = entry - tp
        if reward <= 0:
            continue
        rr = reward / risk
        if rr < cfg.min_rr:
            continue
        if best is None or rr > best[4] or (rr == best[4] and z.score > best[0].score):
            best = (z, stop, tp, kind, rr)
    return best


def _mr_long(book: ZoneBook, cfg: BwConfig) -> Optional[tuple[Zone, float, float, str, float]]:
    ctx = book.ctx
    if ctx is None or not _finite(ctx.zscore) or ctx.zscore > -cfg.z_entry:
        return None
    touches = [z for z in book.last_touches if z.bullish and z.score >= cfg.min_score]
    best: Optional[tuple[Zone, float, float, str, float]] = None
    for z in touches:
        entry = ctx.close
        stop = z.bottom
        risk = entry - stop
        if risk <= 0:
            continue
        caps = [b for b in book.active if not b.bullish and b.bottom > entry]
        if caps:
            nearest = min(caps, key=lambda b: b.bottom)
            tp = nearest.bottom
            kind = "exh_high"
        else:
            tp = entry + cfg.fallback_rr * risk
            kind = "rr"
        reward = tp - entry
        if reward <= 0:
            continue
        rr = reward / risk
        if rr < cfg.min_rr:
            continue
        if best is None or rr > best[4] or (rr == best[4] and z.score > best[0].score):
            best = (z, stop, tp, kind, rr)
    return best


def _breakout_long(book: ZoneBook, cfg: BwConfig) -> Optional[tuple[float, float, str, float]]:
    ctx = book.ctx
    if ctx is None:
        return None
    needed = (ctx.close, ctx.prev_close, ctx.don_hi, ctx.prev_don_hi, ctx.ema, ctx.atr)
    if not all(_finite(v) for v in needed):
        return None
    if not (ctx.close > ctx.don_hi and ctx.prev_close <= ctx.prev_don_hi):
        return None
    if ctx.close <= ctx.ema:
        return None
    if ctx.atr <= 0:
        return None
    if _blocks_breakout(
        book.active, bullish_zone=False, close=ctx.close, atr=ctx.atr, pad=cfg.overhead_atr,
    ):
        return None
    risk = ctx.close - ctx.don_hi
    if risk <= 0 or risk > cfg.max_breakout_atr * ctx.atr:
        return None
    stop = ctx.don_hi if risk >= cfg.min_stop_atr * ctx.atr else ctx.close - cfg.min_stop_atr * ctx.atr
    risk = ctx.close - stop
    overhead = [z for z in book.active if not z.bullish and z.bottom > ctx.close]
    if overhead:
        nearest = min(overhead, key=lambda z: z.bottom)
        tp = nearest.bottom
        kind = "exh_high"
        if (tp - ctx.close) / risk < cfg.min_rr:
            tp = ctx.close + cfg.fallback_rr * risk
            kind = "rr"
    else:
        tp = ctx.close + cfg.fallback_rr * risk
        kind = "rr"
    rr = (tp - ctx.close) / risk
    if rr < cfg.min_rr or tp <= ctx.close:
        return None
    return stop, tp, kind, rr


def _breakout_short(book: ZoneBook, cfg: BwConfig) -> Optional[tuple[float, float, str, float]]:
    ctx = book.ctx
    if ctx is None:
        return None
    needed = (ctx.close, ctx.prev_close, ctx.don_lo, ctx.prev_don_lo, ctx.ema, ctx.atr)
    if not all(_finite(v) for v in needed):
        return None
    if not (ctx.close < ctx.don_lo and ctx.prev_close >= ctx.prev_don_lo):
        return None
    if ctx.close >= ctx.ema:
        return None
    if ctx.atr <= 0:
        return None
    if _blocks_breakout(
        book.active, bullish_zone=True, close=ctx.close, atr=ctx.atr, pad=cfg.overhead_atr,
    ):
        return None
    risk = ctx.don_lo - ctx.close
    if risk <= 0 or risk > cfg.max_breakout_atr * ctx.atr:
        return None
    stop = ctx.don_lo if risk >= cfg.min_stop_atr * ctx.atr else ctx.close + cfg.min_stop_atr * ctx.atr
    risk = stop - ctx.close
    under = [z for z in book.active if z.bullish and z.top < ctx.close]
    if under:
        nearest = max(under, key=lambda z: z.top)
        tp = nearest.top
        kind = "exh_low"
        if (ctx.close - tp) / risk < cfg.min_rr:
            tp = ctx.close - cfg.fallback_rr * risk
            kind = "rr"
    else:
        tp = ctx.close - cfg.fallback_rr * risk
        kind = "rr"
    rr = (ctx.close - tp) / risk
    if rr < cfg.min_rr or tp >= ctx.close:
        return None
    return stop, tp, kind, rr


def _features(book: ZoneBook, **extra: Any) -> dict[str, Any]:
    ctx = book.ctx
    assert ctx is not None
    base: dict[str, Any] = {
        "atr": ctx.atr,
        "ema": ctx.ema,
        "rsi": ctx.rsi,
        "zscore": ctx.zscore,
        "don_hi": ctx.don_hi,
        "don_lo": ctx.don_lo,
        "active_highs": sum(1 for z in book.active if not z.bullish),
        "active_lows": sum(1 for z in book.active if z.bullish),
    }
    base.update(extra)
    return base


def evaluate_setups(
    symbol: str,
    timeframe: str,
    book: ZoneBook,
    cfg: BwConfig | None = None,
) -> list[BwSetup]:
    cfg = cfg or BwConfig()
    ctx = book.ctx
    if ctx is None:
        return []
    out: list[BwSetup] = []

    mr_s = _mr_short(book, cfg)
    if mr_s is not None:
        zone, stop, tp, kind, rr = mr_s
        out.append(BwSetup(
            symbol=symbol,
            timeframe=timeframe,
            mode="mean_reversion",
            side=Side.SELL,
            bar_ts=ctx.ts,
            signal_price=ctx.close,
            stop_loss=stop,
            take_profit=tp,
            reason=(
                f"bw_mr_short {zone.grade} score={zone.score} "
                f"z={ctx.zscore:.2f} target={kind} rr={rr:.2f}"
            ),
            features=_features(
                book,
                zone_grade=zone.grade,
                zone_score=zone.score,
                zone_top=zone.top,
                zone_bottom=zone.bottom,
                peak_rsi=zone.peak_rsi,
                target=kind,
                rr=rr,
            ),
        ))

    mr_l = _mr_long(book, cfg)
    if mr_l is not None:
        zone, stop, tp, kind, rr = mr_l
        out.append(BwSetup(
            symbol=symbol,
            timeframe=timeframe,
            mode="mean_reversion",
            side=Side.BUY,
            bar_ts=ctx.ts,
            signal_price=ctx.close,
            stop_loss=stop,
            take_profit=tp,
            reason=(
                f"bw_mr_long {zone.grade} score={zone.score} "
                f"z={ctx.zscore:.2f} target={kind} rr={rr:.2f}"
            ),
            features=_features(
                book,
                zone_grade=zone.grade,
                zone_score=zone.score,
                zone_top=zone.top,
                zone_bottom=zone.bottom,
                peak_rsi=zone.peak_rsi,
                target=kind,
                rr=rr,
            ),
        ))

    bo_l = _breakout_long(book, cfg)
    if bo_l is not None:
        stop, tp, kind, rr = bo_l
        out.append(BwSetup(
            symbol=symbol,
            timeframe=timeframe,
            mode="breakout",
            side=Side.BUY,
            bar_ts=ctx.ts,
            signal_price=ctx.close,
            stop_loss=stop,
            take_profit=tp,
            reason=f"bw_breakout_long target={kind} rr={rr:.2f} z={ctx.zscore:.2f}",
            features=_features(book, target=kind, rr=rr),
        ))

    bo_s = _breakout_short(book, cfg)
    if bo_s is not None:
        stop, tp, kind, rr = bo_s
        out.append(BwSetup(
            symbol=symbol,
            timeframe=timeframe,
            mode="breakout",
            side=Side.SELL,
            bar_ts=ctx.ts,
            signal_price=ctx.close,
            stop_loss=stop,
            take_profit=tp,
            reason=f"bw_breakout_short target={kind} rr={rr:.2f} z={ctx.zscore:.2f}",
            features=_features(book, target=kind, rr=rr),
        ))
    return out


def scan_frame(
    symbol: str,
    timeframe: str,
    df: pd.DataFrame,
    cfg: BwConfig | None = None,
    *,
    rsi: pd.Series | None = None,
    atr_s: pd.Series | None = None,
    vol_ma: pd.Series | None = None,
) -> list[BwSetup]:
    cfg = cfg or BwConfig()
    book = run_zones(df, cfg, rsi=rsi, atr_s=atr_s, vol_ma=vol_ma)
    return evaluate_setups(symbol, timeframe, book, cfg)
