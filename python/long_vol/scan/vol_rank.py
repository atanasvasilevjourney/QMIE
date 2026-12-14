"""Rank symbols by daily ATR(14) as % of price — volatility tape."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from scanner.indicators import atr


@dataclass(frozen=True)
class VolRankRow:
    symbol: str
    atr_pct: float
    atr_pct_14d_ago: float
    atr_expansion_pct: float
    close: float


def atr_pct_series(df: pd.DataFrame, length: int = 14) -> pd.Series:
    """Wilder ATR(length) / close × 100 on the given OHLCV frame."""
    a = atr(df.sort_index(), length)
    c = df["close"].reindex(a.index)
    return (a / c.replace(0, np.nan)) * 100.0


def rank_by_atr_pct(
    panels: dict[str, pd.DataFrame],
    *,
    top_n: int = 50,
    atr_length: int = 14,
    min_bars: int = 20,
) -> list[VolRankRow]:
    """
    Rank universe by latest daily ``ATR/close`` (highest = most volatile tape).

    ``atr_expansion_pct`` compares today's ATR% to the value 14 daily bars ago.
    """
    rows: list[VolRankRow] = []
    for sym, df in panels.items():
        work = df.sort_index()
        if len(work) < min_bars:
            continue
        series = atr_pct_series(work, atr_length).dropna()
        if series.empty:
            continue
        cur = float(series.iloc[-1])
        prev = float(series.iloc[-15]) if len(series) >= 15 else float("nan")
        exp = ((cur / prev) - 1.0) * 100.0 if prev and not np.isnan(prev) and prev > 0 else float("nan")
        rows.append(
            VolRankRow(
                symbol=sym,
                atr_pct=cur,
                atr_pct_14d_ago=prev,
                atr_expansion_pct=exp,
                close=float(work["close"].iloc[-1]),
            )
        )
    rows.sort(key=lambda r: r.atr_pct, reverse=True)
    return rows[:top_n]