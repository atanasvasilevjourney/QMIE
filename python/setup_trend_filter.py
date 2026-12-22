"""
Execution-timeframe trend gate for setup lanes (channel, Iskrel S/D, liq).

Not used by the TEMA scanner. Closed-bar only: last row of the feed is
treated as forming and dropped when len > 1.

Rule:
  SELL only if close < EMA(ema_len) on filter_tf
  BUY only if close > EMA(ema_len) on filter_tf
"""
from __future__ import annotations

import pandas as pd

from scanner.indicators import ema


def closed_frame(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return df
    if len(df) > 1:
        return df.iloc[:-1]
    return df


def passes_setup_trend_filter(
    filter_df: pd.DataFrame,
    *,
    side: str,
    ema_len: int = 200,
) -> bool:
    closed = closed_frame(filter_df)
    if closed is None or len(closed) < ema_len:
        return False
    close_s = closed["close"]
    ema_last = float(ema(close_s, ema_len).iloc[-1])
    last_close = float(close_s.iloc[-1])
    if pd.isna(ema_last):
        return False
    side_u = (side or "").upper()
    if side_u == "SELL":
        return last_close < ema_last
    if side_u == "BUY":
        return last_close > ema_last
    return False