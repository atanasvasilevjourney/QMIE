"""Multi-timeframe EMA200 alignment filter for Iskrel liquidity alerts."""
from __future__ import annotations

import numpy as np
import pandas as pd

from channel.features import closed_slice
from scanner.indicators import ema


def close_vs_ema200(df: pd.DataFrame, *, ema_len: int = 200) -> tuple[float, float] | None:
    """Last closed bar close and EMA on causal OHLCV."""
    work = closed_slice(df, drop_forming=True)
    if len(work) < ema_len + 2:
        return None
    e = ema(work["close"], ema_len)
    ev = float(e.iloc[-1])
    cv = float(work["close"].iloc[-1])
    if not np.isfinite(ev) or not np.isfinite(cv):
        return None
    return cv, ev


def ema200_side_ok(df: pd.DataFrame, side: str, *, ema_len: int = 200) -> bool:
    """Long: close above EMA200; short: close below."""
    row = close_vs_ema200(df, ema_len=ema_len)
    if row is None:
        return False
    close, ema_val = row
    side_u = side.upper()
    if side_u == "BUY":
        return close > ema_val
    if side_u == "SELL":
        return close < ema_val
    return False


def mtf_ema200_aligned(
    side: str,
    frames_by_tf: dict[str, pd.DataFrame],
    check_tfs: list[str],
    *,
    ema_len: int = 200,
) -> bool:
    """Every listed TF must agree with trade direction vs its EMA200."""
    for tf in check_tfs:
        key = tf.lower()
        df = frames_by_tf.get(key)
        if df is None:
            df = frames_by_tf.get(tf)
        if df is None or len(df) < ema_len + 2:
            return False
        if not ema200_side_ok(df, side, ema_len=ema_len):
            return False
    return True


def mtf_ema_label(check_tfs: list[str], ema_len: int = 200) -> str:
    tfs = ",".join(t.strip().lower() for t in check_tfs if t.strip())
    return f"MTF EMA{ema_len} ({tfs})"