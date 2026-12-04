"""Higher-timeframe trend bias (EMA + structure)."""
from __future__ import annotations

import pandas as pd

from scanner.indicators import ema


def htf_long_bias(df: pd.DataFrame, *, ema_len: int = 200) -> bool:
    """Long: above EMA200 with higher highs / higher lows vs prior window."""
    if len(df) < ema_len + 45:
        return False
    i = len(df) - 1
    e200 = ema(df["close"], ema_len)
    close = float(df["close"].iloc[i])
    if close <= float(e200.iloc[i]):
        return False
    ll_prev = float(df["low"].iloc[i - 40 : i - 20].min())
    ll_recent = float(df["low"].iloc[i - 20 : i].min())
    hh_prev = float(df["high"].iloc[i - 40 : i - 20].max())
    hh_recent = float(df["high"].iloc[i - 20 : i].max())
    return ll_recent > ll_prev and hh_recent > hh_prev


def htf_short_bias(df: pd.DataFrame, *, ema_len: int = 200) -> bool:
    if len(df) < ema_len + 45:
        return False
    i = len(df) - 1
    e200 = ema(df["close"], ema_len)
    close = float(df["close"].iloc[i])
    if close >= float(e200.iloc[i]):
        return False
    lh_prev = float(df["high"].iloc[i - 40 : i - 20].max())
    lh_recent = float(df["high"].iloc[i - 20 : i].max())
    ll_prev = float(df["low"].iloc[i - 40 : i - 20].min())
    ll_recent = float(df["low"].iloc[i - 20 : i].min())
    return lh_recent < lh_prev and ll_recent < ll_prev