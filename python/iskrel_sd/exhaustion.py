"""RSI + ADX trend-exhaustion confluence for S/D zone taps (closed bars only)."""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from scanner.indicators import adx as adx_series, rsi as rsi_series


@dataclass(frozen=True)
class ExhaustionConfig:
    trend_bars: int = 12
    min_trend_pct: float = 0.003
    rsi_len: int = 14
    rsi_ob: float = 65.0
    rsi_os: float = 35.0
    rsi_extreme_ob: float = 70.0
    rsi_extreme_os: float = 30.0
    adx_len: int = 14
    adx_min: float = 18.0
    adx_peak_bars: int = 8
    adx_decline_ratio: float = 0.92


@dataclass
class ExhaustionRead:
    ok: bool
    trending_into_zone: bool
    rsi_exhaustion: bool
    trend_exhaustion: bool
    rsi: float
    adx: float
    summary: str


def _trending_into_zone(closed: pd.DataFrame, side: str, *, lookback: int, min_pct: float) -> bool:
    if len(closed) < lookback + 2:
        return False
    c0 = float(closed["close"].iloc[-1])
    c1 = float(closed["close"].iloc[-1 - lookback])
    if c1 <= 0:
        return False
    drift = (c0 - c1) / c1
    side_u = side.upper()
    if side_u == "SELL":
        return drift >= min_pct
    if side_u == "BUY":
        return drift <= -min_pct
    return False


def _rsi_exhaustion(rsi: pd.Series, side: str, cfg: ExhaustionConfig) -> bool:
    if len(rsi) < 3:
        return False
    last = float(rsi.iloc[-1])
    prev = float(rsi.iloc[-2])
    recent = rsi.iloc[-5:] if len(rsi) >= 5 else rsi
    side_u = side.upper()
    if side_u == "SELL":
        if last >= cfg.rsi_ob:
            return True
        if float(recent.max()) >= cfg.rsi_extreme_ob and last < prev:
            return True
        return False
    if side_u == "BUY":
        if last <= cfg.rsi_os:
            return True
        if float(recent.min()) <= cfg.rsi_extreme_os and last > prev:
            return True
    return False


def _trend_exhaustion(adx: pd.Series, cfg: ExhaustionConfig) -> bool:
    n = cfg.adx_peak_bars + 2
    if len(adx) < n:
        return False
    window = adx.iloc[-cfg.adx_peak_bars :]
    peak = float(window.max())
    now = float(adx.iloc[-1])
    prev = float(adx.iloc[-2])
    if peak < cfg.adx_min:
        return False
    if now >= prev:
        return False
    return now <= peak * cfg.adx_decline_ratio


def assess_exhaustion(
    closed: pd.DataFrame,
    *,
    side: str,
    cfg: ExhaustionConfig | None = None,
) -> ExhaustionRead:
    """Evaluate trend-into-zone + RSI exhaustion + ADX roll-off on closed OHLCV."""
    cfg = cfg or ExhaustionConfig()
    need = max(cfg.trend_bars + 2, cfg.rsi_len + 5, cfg.adx_len * 3)
    if closed is None or len(closed) < need:
        return ExhaustionRead(
            ok=False,
            trending_into_zone=False,
            rsi_exhaustion=False,
            trend_exhaustion=False,
            rsi=float("nan"),
            adx=float("nan"),
            summary="insufficient_history",
        )

    rsi = rsi_series(closed["close"], cfg.rsi_len)
    _, _, adx = adx_series(closed, cfg.adx_len)
    rsi_last = float(rsi.iloc[-1])
    adx_last = float(adx.iloc[-1])

    trend_ok = _trending_into_zone(
        closed, side, lookback=cfg.trend_bars, min_pct=cfg.min_trend_pct
    )
    rsi_ok = _rsi_exhaustion(rsi, side, cfg)
    adx_ok = _trend_exhaustion(adx, cfg)
    ok = trend_ok and rsi_ok and adx_ok

    parts: list[str] = []
    if trend_ok:
        parts.append("trend→zone")
    if rsi_ok:
        parts.append(f"RSI={rsi_last:.0f}")
    if adx_ok:
        parts.append(f"ADX↓ {adx_last:.0f}")

    return ExhaustionRead(
        ok=ok,
        trending_into_zone=trend_ok,
        rsi_exhaustion=rsi_ok,
        trend_exhaustion=adx_ok,
        rsi=rsi_last,
        adx=adx_last,
        summary=" · ".join(parts) if parts else "no_confluence",
    )