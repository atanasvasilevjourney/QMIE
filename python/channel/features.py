"""Causal Donchian / EMA / ATR feature frame (closed-bar, Pine-compatible indicators)."""
from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from channel.config import ChannelConfig
from scanner.indicators import adx, atr, ema, true_range

_TF_SECONDS = {
    "1m": 60, "3m": 180, "5m": 300, "15m": 900, "15min": 900,
    "30m": 1800, "1h": 3600, "2h": 7200, "4h": 14400,
    "6h": 21600, "12h": 43200, "1d": 86400, "1w": 604800,
}


def _as_utc(ts) -> pd.Timestamp:
    t = pd.Timestamp(ts)
    if t.tzinfo is None:
        return t.tz_localize("UTC")
    return t.tz_convert("UTC")


def _bar_seconds(df: pd.DataFrame, timeframe: str | None) -> int | None:
    if timeframe:
        sec = _TF_SECONDS.get(str(timeframe).strip().lower())
        if sec:
            return sec
    if isinstance(df.index, pd.DatetimeIndex) and len(df.index) >= 2:
        delta = df.index[-1] - df.index[-2]
        sec = int(delta.total_seconds())
        if sec > 0:
            return sec
    return None


def last_bar_is_forming(
    df: pd.DataFrame,
    *,
    timeframe: str | None = None,
    now: pd.Timestamp | datetime | None = None,
) -> bool:
    """True when the last row is still the in-progress candle."""
    if df is None or len(df) == 0 or not isinstance(df.index, pd.DatetimeIndex):
        return True
    sec = _bar_seconds(df, timeframe)
    if not sec:
        return True
    last_open = _as_utc(df.index[-1])
    now_ts = _as_utc(now if now is not None else datetime.now(timezone.utc))
    return bool(last_open + pd.Timedelta(seconds=sec) > now_ts)


def build_feature_frame(df: pd.DataFrame, cfg: ChannelConfig) -> pd.DataFrame:
    """OHLCV indexed by bar open time (UTC). All columns aligned to same index."""
    h = df.copy()
    n = cfg.features.donchian_len
    el = cfg.features.ema_len
    al = cfg.features.atr_len

    atr_s = atr(h, al)
    ema_s = ema(h["close"], el)
    _, _, adx_s = adx(h, cfg.features.adx_len)

    don_hi = h["high"].shift(1).rolling(n, min_periods=n).max()
    don_lo = h["low"].shift(1).rolling(n, min_periods=n).min()
    don_mid = (don_hi + don_lo) / 2.0
    width_atr = (don_hi - don_lo) / atr_s.replace(0, pd.NA)
    width_atr_prev = width_atr.shift(1)
    atr_pct = (atr_s / h["close"].replace(0, pd.NA)) * 100.0
    dist_atr = (h["close"] - ema_s) / atr_s.replace(0, pd.NA)

    ek = cfg.envelope.smooth
    kc_mid = ema(h["close"], ek)
    kc_tr = ema(true_range(h), ek)
    kc_upper = kc_mid + cfg.envelope.width * kc_tr
    kc_lower = kc_mid - cfg.envelope.width * kc_tr

    out = pd.DataFrame(
        {
            "open": h["open"],
            "high": h["high"],
            "low": h["low"],
            "close": h["close"],
            "don_hi": don_hi,
            "don_lo": don_lo,
            "don_mid": don_mid,
            "ema": ema_s,
            "atr": atr_s,
            "atr_pct": atr_pct,
            "adx": adx_s,
            "width_atr": width_atr,
            "width_atr_prev": width_atr_prev,
            "dist_atr": dist_atr,
            "kc_mid": kc_mid,
            "kc_upper": kc_upper,
            "kc_lower": kc_lower,
            "kc_tr": kc_tr,
        },
        index=h.index,
    )
    return out


def closed_slice(
    df: pd.DataFrame,
    *,
    drop_forming: bool = True,
    timeframe: str | None = None,
    now: pd.Timestamp | datetime | None = None,
) -> pd.DataFrame:
    """Keep closed bars only.

    Exchange clients already drop the live candle. Drop the last row only
    when that row is still forming, so a closed-only feed is scored on the
    bar that just finished.
    """
    if df is None:
        return df
    if not drop_forming or len(df) < 2:
        return df.copy()
    if last_bar_is_forming(df, timeframe=timeframe, now=now):
        return df.iloc[:-1].copy()
    return df.copy()