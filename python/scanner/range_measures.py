"""
QMIE — ATR (signal TF) + ADR (daily range for targets)
========================================================
ATR% on the scan timeframe is the volatility tape for the signal.
ADR on daily bars contextualises stop/target distances in "average
daily range" units — not a new score component.

Does not replace Pine ``ta.atr`` in ``signal_engine``; does not retune W_*.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd

from .indicators import atr


@dataclass(frozen=True)
class AdrTargetMetrics:
    adr_value: float
    adr_pct: float
    sl_adr: Optional[float]
    tp_adr: Optional[float]


@dataclass(frozen=True)
class AtrVolRow:
    symbol: str
    timeframe: str
    close: float
    atr_value: float
    atr_pct: float
    in_oos_band: bool


def adr_series(df: pd.DataFrame, length: int = 14) -> pd.Series:
    """SMA(high − low, length) on the chart bars (typically 1D)."""
    if length <= 0:
        raise ValueError("adr length must be > 0")
    dr = (df["high"].astype(float) - df["low"].astype(float))
    return dr.rolling(length, min_periods=length).mean()


def adr_pct_series(df: pd.DataFrame, length: int = 14) -> pd.Series:
    """ADR as % of close."""
    a = adr_series(df, length)
    c = df["close"].astype(float).reindex(a.index)
    return (a / c.replace(0, np.nan)) * 100.0


def atr_pct_on_frame(df: pd.DataFrame, *, length: int = 14) -> tuple[float, float, float]:
    """Wilder ATR(length) and ATR% on the last closed bar of ``df``."""
    work = df.sort_index()
    if len(work) < length + 1:
        raise ValueError("insufficient bars for ATR")
    a = atr(work, length)
    last_atr = float(a.iloc[-1])
    close = float(work["close"].iloc[-1])
    if not np.isfinite(last_atr) or last_atr <= 0 or close <= 0:
        raise ValueError("invalid ATR or close")
    pct = (last_atr / close) * 100.0
    return close, last_atr, pct


def target_adr_mult(
    entry: float,
    level: float,
    *,
    adr_value: float,
) -> Optional[float]:
    """Distance from entry to ``level`` in units of ADR (absolute range)."""
    if adr_value <= 0 or not np.isfinite(entry) or not np.isfinite(level):
        return None
    return abs(level - entry) / adr_value


def adr_metrics_for_target(
    *,
    entry: float,
    stop_loss: float,
    take_profit: float,
    side: str,
    daily_df: pd.DataFrame,
    adr_length: int = 14,
) -> Optional[AdrTargetMetrics]:
    """
    Daily ADR(14) vs scanner entry / SL / TP geometry.

    ``side`` is informational only (levels are already signed in prices).
    """
    work = daily_df.sort_index()
    if len(work) < adr_length:
        return None
    adr_s = adr_series(work, adr_length)
    adr_last = float(adr_s.iloc[-1])
    if not np.isfinite(adr_last) or adr_last <= 0:
        return None
    close = float(work["close"].iloc[-1])
    adr_pct = (adr_last / close) * 100.0 if close > 0 else float("nan")
    return AdrTargetMetrics(
        adr_value=adr_last,
        adr_pct=round(adr_pct, 3),
        sl_adr=target_adr_mult(entry, stop_loss, adr_value=adr_last),
        tp_adr=target_adr_mult(entry, take_profit, adr_value=adr_last),
    )


def scan_atr_volatility(
    panels: dict[str, pd.DataFrame],
    *,
    timeframe: str,
    atr_length: int = 14,
    min_bars: int = 20,
    top_n: int = 50,
) -> list[AtrVolRow]:
    """Rank universe by ATR% on the given OHLCV panels (signal timeframe)."""
    rows: list[AtrVolRow] = []
    for sym, df in panels.items():
        work = df.sort_index()
        if len(work) < min_bars:
            continue
        try:
            close, atr_v, pct = atr_pct_on_frame(work, length=atr_length)
        except ValueError:
            continue
        rows.append(
            AtrVolRow(
                symbol=sym,
                timeframe=timeframe,
                close=close,
                atr_value=atr_v,
                atr_pct=round(pct, 3),
                in_oos_band=0.4 <= pct <= 4.0,
            )
        )
    rows.sort(key=lambda r: r.atr_pct, reverse=True)
    return rows[:top_n]