"""RSI saturation episodes → wick zones. Closed bars only.

A high episode starts when RSI closes at or above the saturation level,
tracks the highest high and the peak RSI, and ends when RSI closes back
inside. The zone is the upper wick of the extreme bar (mirrored for lows).
Score is frozen at the end of the episode from five formation facts:

  depth 0–2, climax volume 0–1, fast fade 0–1, episode divergence 0–1,
  wick quality 0–1. Maximum 6.

A zone breaks on a close beyond its far edge. It is held when it ages
out unbroken. Evicting the oldest zone past the cap does not count as
held or broken — that eviction is why a chart dashboard overstates the
held rate.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import pandas as pd

from scanner.indicators import atr as atr_fn
from scanner.indicators import ema as ema_fn
from scanner.indicators import rsi as rsi_fn

from bw_exh.config import BwConfig


def grade_of(score: int) -> str:
    if score >= 6:
        return "S"
    if score >= 5:
        return "A"
    if score >= 4:
        return "B"
    if score >= 3:
        return "C"
    return "D"


def _finite(value: float) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(value)


@dataclass
class Zone:
    bullish: bool
    top: float
    bottom: float
    score: int
    grade: str
    peak_rsi: float
    extreme: float
    extreme_bar: int
    birth: int
    depth: int
    volume_pt: int
    fade: int
    divergence: int
    wick: int
    touched: bool = False
    first_touch_bar: int | None = None
    active: bool = True
    resolved: str | None = None


@dataclass
class BarContext:
    index: int
    ts: pd.Timestamp
    open: float
    high: float
    low: float
    close: float
    prev_close: float
    atr: float
    ema: float
    zscore: float
    rsi: float
    don_hi: float
    don_lo: float
    prev_don_hi: float
    prev_don_lo: float


@dataclass
class ZoneBook:
    active: list[Zone] = field(default_factory=list)
    zones: list[Zone] = field(default_factory=list)
    last_touches: list[Zone] = field(default_factory=list)
    guard_rejects: int = 0
    ctx: BarContext | None = None


def _cap(zones: list[Zone], *, bullish: bool, max_zones: int) -> None:
    side = [z for z in zones if z.active and z.bullish is bullish]
    extra = len(side) - max_zones
    if extra <= 0:
        return
    side.sort(key=lambda z: (z.birth, z.extreme_bar))
    for z in side[:extra]:
        z.active = False
        z.resolved = "dropped"


def _lifecycle(
    zones: list[Zone],
    i: int,
    close: float,
    *,
    bullish: bool,
    max_age: int,
) -> list[Zone]:
    touches: list[Zone] = []
    for z in zones:
        if not z.active or z.bullish is not bullish:
            continue
        broken = close < z.bottom if bullish else close > z.top
        if broken:
            z.active = False
            z.resolved = "broken"
            continue
        if i - z.birth > max_age:
            z.active = False
            z.resolved = "held"
            continue
        if z.bottom <= close <= z.top and not z.touched:
            z.touched = True
            z.first_touch_bar = i
            touches.append(z)
    return touches


def run_zones(
    df: pd.DataFrame,
    cfg: BwConfig | None = None,
    *,
    rsi: pd.Series | None = None,
    atr_s: pd.Series | None = None,
    vol_ma: pd.Series | None = None,
) -> ZoneBook:
    """Walk confirmed bars in order. `df` must already exclude a forming bar."""
    cfg = cfg or BwConfig()
    book = ZoneBook()
    n = len(df)
    if n < 2:
        return book

    rsi_s = rsi if rsi is not None else rsi_fn(df["close"], cfg.rsi_len)
    atr_series = atr_s if atr_s is not None else atr_fn(df, cfg.atr_len)
    vol_s = vol_ma if vol_ma is not None else df["volume"].rolling(cfg.volume_len).mean()
    ema_s = ema_fn(df["close"], cfg.ema_len)
    don_hi_s = df["high"].shift(1).rolling(cfg.donchian_len, min_periods=cfg.donchian_len).max()
    don_lo_s = df["low"].shift(1).rolling(cfg.donchian_len, min_periods=cfg.donchian_len).min()
    roll = df["close"].rolling(cfg.z_len)
    z_s = (df["close"] - roll.mean()) / roll.std(ddof=0)

    rsi_a = rsi_s.to_numpy(dtype=float)
    atr_a = atr_series.to_numpy(dtype=float)
    vol_a = df["volume"].to_numpy(dtype=float)
    vol_ma_a = vol_s.to_numpy(dtype=float)
    o = df["open"].to_numpy(dtype=float)
    h = df["high"].to_numpy(dtype=float)
    l = df["low"].to_numpy(dtype=float)
    c = df["close"].to_numpy(dtype=float)

    # side 0 = high / bearish resistance, side 1 = low / bullish support
    on = [False, False]
    ext = [math.nan, math.nan]
    ext_bar = [0, 0]
    peak = [math.nan, math.nan]
    peak_bar = [0, 0]
    prev_ext = [math.nan, math.nan]
    prev_peak = [math.nan, math.nan]

    def spawn(bullish: bool, i: int) -> None:
        side = 1 if bullish else 0
        ago = i - ext_bar[side]
        if ago < 0 or ago > cfg.extreme_lookback:
            return
        atr_now = float(atr_a[i])
        if not _finite(atr_now) or atr_now <= 0:
            return
        body_top = max(float(o[ext_bar[side]]), float(c[ext_bar[side]]))
        body_bot = min(float(o[ext_bar[side]]), float(c[ext_bar[side]]))
        extreme = float(ext[side])
        if bullish:
            top, bottom = body_bot, extreme
        else:
            top, bottom = extreme, body_top
        if top < bottom:
            return
        if top - bottom < cfg.min_thick_atr * atr_now:
            if bullish:
                top = bottom + cfg.min_thick_atr * atr_now
            else:
                bottom = top - cfg.min_thick_atr * atr_now
        if top - bottom > cfg.max_zone_atr * atr_now:
            book.guard_rejects += 1
            return

        eb = ext_bar[side]
        body = abs(float(c[eb]) - float(o[eb]))
        upper = float(h[eb]) - max(float(o[eb]), float(c[eb]))
        lower = min(float(o[eb]), float(c[eb])) - float(l[eb])
        peak_rsi = float(peak[side])
        depth_ref = (100.0 - cfg.deep_level) if bullish else cfg.deep_level
        if cfg.use_depth and _finite(peak_rsi):
            p_depth = 2 if (peak_rsi <= depth_ref if bullish else peak_rsi >= depth_ref) else 1
        else:
            p_depth = 0
        v_ext = float(vol_a[eb]) if eb < len(vol_a) else math.nan
        vm = float(vol_ma_a[eb]) if eb < len(vol_ma_a) else math.nan
        p_vol = 1 if cfg.use_volume and _finite(v_ext) and _finite(vm) and v_ext > vm else 0
        p_fade = 1 if cfg.use_fade and (i - peak_bar[side]) <= cfg.fade_bars else 0
        pe, pp = prev_ext[side], prev_peak[side]
        div_ok = (
            _finite(pe)
            and _finite(pp)
            and _finite(peak_rsi)
            and (
                (extreme < pe and peak_rsi > pp)
                if bullish
                else (extreme > pe and peak_rsi < pp)
            )
        )
        p_div = 1 if cfg.use_div and div_ok else 0
        wick_ok = (lower > body * 0.45) if bullish else (upper > body * 0.45)
        p_wick = 1 if cfg.use_wick and wick_ok else 0
        score = p_depth + p_vol + p_fade + p_div + p_wick
        zone = Zone(
            bullish=bullish,
            top=float(top),
            bottom=float(bottom),
            score=score,
            grade=grade_of(score),
            peak_rsi=peak_rsi,
            extreme=extreme,
            extreme_bar=eb,
            birth=i,
            depth=p_depth,
            volume_pt=p_vol,
            fade=p_fade,
            divergence=p_div,
            wick=p_wick,
        )
        book.zones.append(zone)
        _cap(book.zones, bullish=bullish, max_zones=cfg.max_zones)

    for i in range(n):
        rsi_v = float(rsi_a[i]) if i < len(rsi_a) else math.nan
        if _finite(rsi_v) and rsi_v >= cfg.ob_level:
            if not on[0]:
                on[0] = True
                ext[0] = float(h[i])
                ext_bar[0] = i
                peak[0] = rsi_v
                peak_bar[0] = i
            else:
                if float(h[i]) > ext[0]:
                    ext[0] = float(h[i])
                    ext_bar[0] = i
                if rsi_v > peak[0]:
                    peak[0] = rsi_v
                    peak_bar[0] = i
        elif on[0]:
            on[0] = False
            spawn(False, i)
            prev_ext[0] = ext[0]
            prev_peak[0] = peak[0]

        if _finite(rsi_v) and rsi_v <= cfg.os_level:
            if not on[1]:
                on[1] = True
                ext[1] = float(l[i])
                ext_bar[1] = i
                peak[1] = rsi_v
                peak_bar[1] = i
            else:
                if float(l[i]) < ext[1]:
                    ext[1] = float(l[i])
                    ext_bar[1] = i
                if rsi_v < peak[1]:
                    peak[1] = rsi_v
                    peak_bar[1] = i
        elif on[1]:
            on[1] = False
            spawn(True, i)
            prev_ext[1] = ext[1]
            prev_peak[1] = peak[1]

        close = float(c[i])
        touches = _lifecycle(
            book.zones, i, close, bullish=False, max_age=cfg.zone_max_age,
        )
        touches += _lifecycle(
            book.zones, i, close, bullish=True, max_age=cfg.zone_max_age,
        )
        if i == n - 1:
            book.last_touches = touches

    book.active = [z for z in book.zones if z.active]
    last = n - 1

    def _at(series: pd.Series, idx: int) -> float:
        if idx < 0 or idx >= len(series):
            return math.nan
        value = float(series.iloc[idx])
        return value if _finite(value) else math.nan

    book.ctx = BarContext(
        index=last,
        ts=df.index[last],
        open=float(o[last]),
        high=float(h[last]),
        low=float(l[last]),
        close=float(c[last]),
        prev_close=float(c[last - 1]),
        atr=_at(atr_series, last),
        ema=_at(ema_s, last),
        zscore=_at(z_s, last),
        rsi=_at(rsi_s, last),
        don_hi=_at(don_hi_s, last),
        don_lo=_at(don_lo_s, last),
        prev_don_hi=_at(don_hi_s, last - 1),
        prev_don_lo=_at(don_lo_s, last - 1),
    )
    return book
