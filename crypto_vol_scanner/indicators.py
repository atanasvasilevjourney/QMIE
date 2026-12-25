"""Vectorized indicators without lookahead (Donchian shift, anchored UTC VWAP)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from crypto_vol_scanner.config import ScannerSettings, settings as default_settings


def rma(series: pd.Series, length: int) -> pd.Series:
    """Wilder RMA with SMA seed at bar length-1."""
    if length <= 0:
        raise ValueError("rma length must be > 0")
    arr = series.to_numpy(dtype=float)
    n = len(arr)
    out = np.full(n, np.nan)
    if n < length:
        return pd.Series(out, index=series.index, name=series.name)

    alpha = 1.0 / length
    one_minus = 1.0 - alpha
    seed = arr[:length]
    if np.any(np.isnan(seed)):
        return series.ewm(alpha=alpha, adjust=False, min_periods=length).mean()
    out[length - 1] = float(seed.mean())
    for i in range(length, n):
        v = arr[i]
        out[i] = out[i - 1] if np.isnan(v) else alpha * v + one_minus * out[i - 1]
    return pd.Series(out, index=series.index, name=series.name)


def true_range(df: pd.DataFrame) -> pd.Series:
    h, l, c = df["high"], df["low"], df["close"]
    pc = c.shift(1)
    return pd.concat([(h - l).abs(), (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)


def atr(df: pd.DataFrame, length: int = 14) -> pd.Series:
    return rma(true_range(df), length)


def adx(df: pd.DataFrame, length: int = 14) -> tuple[pd.Series, pd.Series, pd.Series]:
    high, low = df["high"], df["low"]
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = pd.Series(
        np.where((up_move > down_move) & (up_move > 0), up_move, 0.0),
        index=df.index,
    )
    minus_dm = pd.Series(
        np.where((down_move > up_move) & (down_move > 0), down_move, 0.0),
        index=df.index,
    )
    atr_ = rma(true_range(df), length)
    plus_di = 100.0 * rma(plus_dm, length) / atr_.replace(0, np.nan)
    minus_di = 100.0 * rma(minus_dm, length) / atr_.replace(0, np.nan)
    dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    adx_val = rma(dx.fillna(0.0), length)
    return plus_di.fillna(0.0), minus_di.fillna(0.0), adx_val.fillna(0.0)


def donchian_channels(
    df: pd.DataFrame,
    period: int,
) -> tuple[pd.Series, pd.Series, pd.Series, pd.Series]:
    """Prior-bar boundaries: no peek at current high/low."""
    raw_upper = df["high"].rolling(period, min_periods=period).max()
    raw_lower = df["low"].rolling(period, min_periods=period).min()
    dc_upper = raw_upper.shift(1)
    dc_lower = raw_lower.shift(1)
    dc_mid = (dc_upper + dc_lower) / 2.0
    width = (dc_upper - dc_lower).abs()
    dc_width_norm = width / dc_mid.replace(0, np.nan)
    return dc_upper, dc_lower, dc_mid, dc_width_norm


def _utc_day_key(index: pd.DatetimeIndex) -> pd.Series:
    if index.tz is None:
        idx = index.tz_localize("UTC")
    else:
        idx = index.tz_convert("UTC")
    return pd.Series(idx.normalize(), index=index)


def anchored_daily_vwap_bands(df: pd.DataFrame) -> pd.DataFrame:
    """VWAP + volume-weighted std bands reset at 00:00 UTC."""
    tp = (df["high"] + df["low"] + df["close"]) / 3.0
    vol = df["volume"].astype(float)
    day = _utc_day_key(df.index)

    pv = tp * vol
    pv2 = (tp**2) * vol

    cum_pv = pv.groupby(day).cumsum()
    cum_pv2 = pv2.groupby(day).cumsum()
    cum_vol = vol.groupby(day).cumsum()

    vwap = cum_pv / cum_vol.replace(0, np.nan)
    variance = (cum_pv2 / cum_vol.replace(0, np.nan)) - vwap**2
    variance = variance.clip(lower=0.0)
    vwap_std = np.sqrt(variance)

    out = pd.DataFrame(index=df.index)
    out["vwap"] = vwap
    out["vwap_std"] = vwap_std
    out["vwap_upper_1"] = vwap + vwap_std
    out["vwap_lower_1"] = vwap - vwap_std
    out["vwap_upper_2"] = vwap + 2.0 * vwap_std
    out["vwap_lower_2"] = vwap - 2.0 * vwap_std
    out["vwap_zscore"] = (df["close"] - vwap) / vwap_std.replace(0, np.nan)
    return out


def close_location_value(df: pd.DataFrame) -> pd.Series:
    hl = (df["high"] - df["low"]).replace(0, np.nan)
    clv = (df["close"] - df["low"]) / hl
    return clv.fillna(0.5).clip(0.0, 1.0)


def relative_volume(df: pd.DataFrame, period: int) -> pd.Series:
    vol_sma = df["volume"].rolling(period, min_periods=period).mean()
    return df["volume"] / vol_sma.replace(0, np.nan)


def daily_vol_ratio(daily_df: pd.DataFrame, atr_len: int, sma_len: int) -> pd.Series:
    """ATR(14) / SMA(ATR(14), 30) on daily bars."""
    daily_atr = atr(daily_df, atr_len)
    atr_sma = daily_atr.rolling(sma_len, min_periods=sma_len).mean()
    return daily_atr / atr_sma.replace(0, np.nan)


def adr_used_pct(
    intraday_df: pd.DataFrame,
    daily_df: pd.DataFrame,
    adr_lookback: int,
) -> pd.Series:
    """Intraday UTC session range / 20-day SMA of completed daily ranges."""
    daily_range = (daily_df["high"] - daily_df["low"]).astype(float)
    adr_sma = daily_range.rolling(adr_lookback, min_periods=adr_lookback).mean()

    day = _utc_day_key(intraday_df.index)
    session_high = intraday_df["high"].groupby(day).cummax()
    session_low = intraday_df["low"].groupby(day).cummin()
    session_range = session_high - session_low

    daily_idx = daily_df.index
    if daily_idx.tz is None:
        daily_idx = daily_idx.tz_localize("UTC")
    else:
        daily_idx = daily_idx.tz_convert("UTC")
    adr_frame = pd.DataFrame({"adr_sma": adr_sma.values}, index=daily_idx)
    day_frame = pd.DataFrame({"day": day}, index=intraday_df.index)
    merged = pd.merge_asof(
        day_frame.sort_values("day"),
        adr_frame.sort_index(),
        left_on="day",
        right_index=True,
        direction="backward",
    )
    adr_aligned = merged["adr_sma"].reindex(intraday_df.index)
    return session_range / adr_aligned.replace(0, np.nan)


def merge_daily_metrics(
    intraday_df: pd.DataFrame,
    daily_df: pd.DataFrame,
    cfg: ScannerSettings,
) -> pd.DataFrame:
    """Forward daily vol_ratio and adx onto intraday index (as-of last closed daily)."""
    vol_ratio_d = daily_vol_ratio(daily_df, cfg.atr_period, cfg.vol_ratio_atr_sma_period)
    _, _, adx_d = adx(daily_df, cfg.adx_period)
    daily_metrics = pd.DataFrame(
        {"vol_ratio": vol_ratio_d, "adx_14_daily": adx_d},
        index=daily_df.index,
    )
    if intraday_df.index.tz is None:
        intra_idx = intraday_df.index.tz_localize("UTC")
    else:
        intra_idx = intraday_df.index.tz_convert("UTC")
    if daily_metrics.index.tz is None:
        daily_metrics.index = daily_metrics.index.tz_localize("UTC")
    else:
        daily_metrics.index = daily_metrics.index.tz_convert("UTC")

    merged = pd.merge_asof(
        pd.DataFrame(index=intra_idx),
        daily_metrics.sort_index(),
        left_index=True,
        right_index=True,
        direction="backward",
    )
    merged.index = intraday_df.index
    return merged


def compute_indicator_frame(
    ohlcv: pd.DataFrame,
    daily_ohlcv: pd.DataFrame | None = None,
    cfg: ScannerSettings | None = None,
) -> pd.DataFrame:
    """
    Attach all scanner indicators to OHLCV (scan timeframe).
    daily_ohlcv supplies vol_ratio / daily ADX; if omitted, resample from ohlcv.
    """
    cfg = cfg or default_settings
    df = ohlcv.copy()
    required = {"open", "high", "low", "close", "volume"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"ohlcv missing columns: {missing}")
    if not isinstance(df.index, pd.DatetimeIndex):
        raise TypeError("ohlcv index must be DatetimeIndex")

    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC")
    else:
        df.index = df.index.tz_convert("UTC")

    daily = daily_ohlcv
    if daily is None:
        daily = (
            df.resample("1D", label="left", closed="left")
            .agg(
                {
                    "open": "first",
                    "high": "max",
                    "low": "min",
                    "close": "last",
                    "volume": "sum",
                }
            )
            .dropna(how="all")
        )
    elif daily.index.tz is None:
        daily.index = daily.index.tz_localize("UTC")
    else:
        daily.index = daily.index.tz_convert("UTC")

    dc_u, dc_l, dc_m, dc_w = donchian_channels(df, cfg.donchian_period)
    vwap_b = anchored_daily_vwap_bands(df)
    atr14 = atr(df, cfg.atr_period)
    _, _, adx14 = adx(df, cfg.adx_period)

    df["dc_upper"] = dc_u
    df["dc_lower"] = dc_l
    df["dc_mid"] = dc_m
    df["dc_width_norm"] = dc_w
    for col in vwap_b.columns:
        df[col] = vwap_b[col]
    df["atr_14"] = atr14
    df["adx_14"] = adx14
    df["rvol"] = relative_volume(df, cfg.rvol_period)
    df["clv"] = close_location_value(df)
    df["adr_used_pct"] = adr_used_pct(df, daily, cfg.adr_lookback_days)

    daily_merge = merge_daily_metrics(df, daily, cfg)
    df["vol_ratio"] = daily_merge["vol_ratio"]
    # Regime gate uses daily ADX for short-vol classification
    df["adx_14_daily"] = daily_merge["adx_14_daily"]
    return df