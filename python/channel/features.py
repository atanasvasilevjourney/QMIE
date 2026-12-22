"""Causal Donchian / EMA / ATR feature frame (closed-bar, Pine-compatible indicators)."""
from __future__ import annotations

import pandas as pd

from channel.config import ChannelConfig
from scanner.indicators import adx, atr, ema, true_range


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


def closed_slice(df: pd.DataFrame, *, drop_forming: bool = True) -> pd.DataFrame:
    """Drop the last row when it may be the in-progress candle (live REST)."""
    if drop_forming and len(df) >= 2:
        return df.iloc[:-1].copy()
    return df.copy()