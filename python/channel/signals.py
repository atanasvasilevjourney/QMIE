"""Breakout and mean-reversion rules on a feature frame (last closed bar only)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Optional

import pandas as pd

from channel.config import ChannelConfig
from models import Side

ChannelMode = Literal["breakout", "mean_reversion", "envelope"]


@dataclass(frozen=True)
class ChannelSetup:
    symbol: str
    timeframe: str
    mode: ChannelMode
    side: Side
    bar_ts: pd.Timestamp
    signal_price: float
    stop_loss: float
    take_profit: float
    reason: str
    features: dict[str, Any] = field(default_factory=dict)


def _gates_ok(row: pd.Series, prev: pd.Series, cfg: ChannelConfig) -> bool:
    g = cfg.gates
    atr_pct = float(row.get("atr_pct") or 0)
    if atr_pct < g.min_atr_pct or atr_pct > g.max_atr_pct:
        return False
    if g.min_adx > 0 and float(row.get("adx") or 0) < g.min_adx:
        return False
    if any(pd.isna(row.get(k)) for k in ("don_hi", "don_lo", "ema", "atr")):
        return False
    if any(pd.isna(prev.get(k)) for k in ("dist_atr",)):
        return False
    return True


def _stops(
    side: Side,
    close: float,
    atr_v: float,
    don_hi: float,
    don_lo: float,
    cfg: ChannelConfig,
) -> tuple[float, float]:
    r = cfg.risk
    if side is Side.BUY:
        stop = min(don_lo, close - r.stop_atr_mult * atr_v)
        tp = close + r.tp_atr_mult * atr_v
    else:
        stop = max(don_hi, close + r.stop_atr_mult * atr_v)
        tp = close - r.tp_atr_mult * atr_v
    return float(stop), float(tp)


def eval_breakout(
    symbol: str,
    timeframe: str,
    feats: pd.DataFrame,
    i: int,
    cfg: ChannelConfig,
) -> Optional[ChannelSetup]:
    if i < 1:
        return None
    row, prev = feats.iloc[i], feats.iloc[i - 1]
    if not _gates_ok(row, prev, cfg):
        return None

    b = cfg.breakout
    close = float(row["close"])
    don_hi = float(row["don_hi"])
    don_lo = float(row["don_lo"])
    ema_v = float(row["ema"])
    atr_v = float(row["atr"])

    prev_close = float(prev["close"])
    prev_don_hi = float(prev["don_hi"])
    prev_don_lo = float(prev["don_lo"])

    side: Optional[Side] = None
    if close > don_hi:
        if b.cross_only and prev_close > prev_don_hi:
            return None
        if b.ma_filter and close <= ema_v:
            return None
        if b.require_compression:
            w = float(row.get("width_atr_prev") or 999)
            if w > b.max_width_atr:
                return None
        side = Side.BUY
        reason = "channel_breakout_up"
    elif close < don_lo:
        if b.cross_only and prev_close < prev_don_lo:
            return None
        if b.ma_filter and close >= ema_v:
            return None
        if b.require_compression:
            w = float(row.get("width_atr_prev") or 999)
            if w > b.max_width_atr:
                return None
        side = Side.SELL
        reason = "channel_breakout_down"
    else:
        return None

    stop, tp = _stops(side, close, atr_v, don_hi, don_lo, cfg)
    ts = feats.index[i]
    return ChannelSetup(
        symbol=symbol,
        timeframe=timeframe,
        mode="breakout",
        side=side,
        bar_ts=ts,
        signal_price=close,
        stop_loss=stop,
        take_profit=tp,
        reason=reason,
        features={
            "don_hi": don_hi,
            "don_lo": don_lo,
            "ema": ema_v,
            "atr": atr_v,
            "dist_atr": float(row["dist_atr"]),
            "width_atr": float(row.get("width_atr") or 0),
            "adx": float(row.get("adx") or 0),
        },
    )


def eval_mean_reversion(
    symbol: str,
    timeframe: str,
    feats: pd.DataFrame,
    i: int,
    cfg: ChannelConfig,
) -> Optional[ChannelSetup]:
    if i < 1:
        return None
    row, prev = feats.iloc[i], feats.iloc[i - 1]
    if not _gates_ok(row, prev, cfg):
        return None

    stretch = cfg.mean_reversion.stretch_atr
    prev_dist = float(prev["dist_atr"])
    dist = float(row["dist_atr"])
    close = float(row["close"])
    ema_v = float(row["ema"])
    atr_v = float(row["atr"])
    don_hi = float(row["don_hi"])
    don_lo = float(row["don_lo"])

    side: Optional[Side] = None
    reason = ""
    if prev_dist <= -stretch and dist > prev_dist and close > ema_v - 0.25 * atr_v:
        side = Side.BUY
        reason = "channel_mr_long"
    elif prev_dist >= stretch and dist < prev_dist and close < ema_v + 0.25 * atr_v:
        side = Side.SELL
        reason = "channel_mr_short"
    else:
        return None

    stop, tp = _stops(side, close, atr_v, don_hi, don_lo, cfg)
    ts = feats.index[i]
    return ChannelSetup(
        symbol=symbol,
        timeframe=timeframe,
        mode="mean_reversion",
        side=side,
        bar_ts=ts,
        signal_price=close,
        stop_loss=stop,
        take_profit=tp,
        reason=reason,
        features={
            "don_hi": don_hi,
            "don_lo": don_lo,
            "ema": ema_v,
            "atr": atr_v,
            "dist_atr": dist,
            "prev_dist_atr": prev_dist,
            "adx": float(row.get("adx") or 0),
        },
    )


def eval_envelope_reversion(
    symbol: str,
    timeframe: str,
    feats: pd.DataFrame,
    i: int,
    cfg: ChannelConfig,
) -> Optional[ChannelSetup]:
    """Keltner lower-band tap + reclaim (long) / upper-band tap + reject (short)."""
    if i < 1:
        return None
    row, prev = feats.iloc[i], feats.iloc[i - 1]
    if not _gates_ok(row, prev, cfg):
        return None

    env = cfg.envelope
    tol = env.touch_tol_atr * float(row.get("atr") or 0)
    atr_v = float(row["atr"])
    close = float(row["close"])
    open_ = float(row["open"])
    low = float(row["low"])
    high = float(row["high"])

    kc_mid = float(row["kc_mid"])
    kc_upper = float(row["kc_upper"])
    kc_lower = float(row["kc_lower"])
    prev_low = float(prev["low"])
    prev_high = float(prev["high"])
    prev_kc_lower = float(prev["kc_lower"])
    prev_kc_upper = float(prev["kc_upper"])
    prev_don_lo = float(prev["don_lo"])
    prev_don_hi = float(prev["don_hi"])

    touched_lower = prev_low <= prev_kc_lower + max(tol, 1e-12)
    touched_upper = prev_high >= prev_kc_upper - max(tol, 1e-12)

    side: Optional[Side] = None
    reason = ""
    prev_mid = float(prev["kc_mid"])
    prev_close = float(prev["close"])
    if touched_lower and close > kc_lower:
        if env.require_green and close <= open_:
            return None
        if env.require_capitulation and not (prev_low <= prev_don_lo):
            return None
        if env.require_prev_below_mid and prev_close >= prev_mid:
            return None
        if close >= kc_mid:
            return None
        side = Side.BUY
        reason = "envelope_mr_long"
    elif touched_upper and close < kc_upper:
        if env.require_green and close >= open_:
            return None
        if env.require_capitulation and not (prev_high >= prev_don_hi):
            return None
        if env.require_prev_below_mid and prev_close <= prev_mid:
            return None
        if close <= kc_mid:
            return None
        side = Side.SELL
        reason = "envelope_mr_short"
    else:
        return None

    if side is Side.BUY:
        sw = min(low, prev_low, kc_lower)
        stop = sw - env.sl_pad_atr * atr_v
        tp = kc_upper
    else:
        sw = max(high, prev_high, kc_upper)
        stop = sw + env.sl_pad_atr * atr_v
        tp = kc_lower

    ts = feats.index[i]
    return ChannelSetup(
        symbol=symbol,
        timeframe=timeframe,
        mode="envelope",
        side=side,
        bar_ts=ts,
        signal_price=close,
        stop_loss=float(stop),
        take_profit=float(tp),
        reason=reason,
        features={
            "kc_mid": kc_mid,
            "kc_upper": kc_upper,
            "kc_lower": kc_lower,
            "don_hi": float(row["don_hi"]),
            "don_lo": float(row["don_lo"]),
            "atr": atr_v,
            "adx": float(row.get("adx") or 0),
        },
    )


def pick_setup(
    symbol: str,
    timeframe: str,
    feats: pd.DataFrame,
    i: int,
    cfg: ChannelConfig,
    modes: tuple[ChannelMode, ...],
) -> Optional[ChannelSetup]:
    candidates: list[ChannelSetup] = []
    if "breakout" in modes:
        s = eval_breakout(symbol, timeframe, feats, i, cfg)
        if s:
            candidates.append(s)
    if "mean_reversion" in modes:
        s = eval_mean_reversion(symbol, timeframe, feats, i, cfg)
        if s:
            candidates.append(s)
    if "envelope" in modes:
        s = eval_envelope_reversion(symbol, timeframe, feats, i, cfg)
        if s:
            candidates.append(s)
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    # Prefer breakout when both fire on the same bar.
    for c in candidates:
        if c.mode == "breakout":
            return c
    return candidates[0]