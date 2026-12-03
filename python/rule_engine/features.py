"""Shared indicator features for rule strategies (scanner.indicators parity)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from scanner.indicators import adx, atr, ema


def session_vwap(df: pd.DataFrame) -> pd.Series:
    """UTC calendar-day anchored VWAP (typical price × volume cumulative)."""
    tp = (df["high"] + df["low"] + df["close"]) / 3.0
    pv = tp * df["volume"]
    day = df.index.floor("D")
    cum_pv = pv.groupby(day).cumsum()
    cum_vol = df["volume"].groupby(day).cumsum()
    return cum_pv / cum_vol.replace(0, np.nan)


def volume_median(df: pd.DataFrame, lookback: int) -> float:
    tail = df["volume"].tail(lookback)
    if len(tail) < lookback:
        return float("nan")
    return float(tail.median())


def closed_bar_index(df: pd.DataFrame) -> int:
    """Index of the latest closed bar (last row after exchange client trim)."""
    return len(df) - 1


def bar_close_ms(df: pd.DataFrame, i: int) -> int:
    ts = df.index[i]
    return int(ts.timestamp() * 1000)


def donchian_high(df: pd.DataFrame, length: int, i: int) -> float:
    start = max(0, i - length)
    return float(df["high"].iloc[start:i].max())