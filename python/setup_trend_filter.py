"""
Execution-timeframe trend gate for setup lanes (channel, Iskrel S/D, liq).

Not used by the TEMA scanner. Closed-bar only: drop the last row only
when that candle is still forming.

Rule:
  SELL only if close < EMA(ema_len) on filter_tf
  BUY only if close > EMA(ema_len) on filter_tf
"""
from __future__ import annotations

import pandas as pd

from channel.features import closed_slice
from scanner.indicators import ema


def closed_frame(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return df
    return closed_slice(df, drop_forming=True)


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