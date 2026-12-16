"""Closed-bar candle patterns for rule triggers."""
from __future__ import annotations

import pandas as pd


def bullish_engulfing(df: pd.DataFrame, i: int) -> bool:
    if i < 1:
        return False
    o0, c0 = float(df["open"].iloc[i - 1]), float(df["close"].iloc[i - 1])
    o1, c1 = float(df["open"].iloc[i]), float(df["close"].iloc[i])
    prev_bear = c0 < o0
    curr_bull = c1 > o1
    return prev_bear and curr_bull and c1 >= o0 and o1 <= c0


def bearish_engulfing(df: pd.DataFrame, i: int) -> bool:
    if i < 1:
        return False
    o0, c0 = float(df["open"].iloc[i - 1]), float(df["close"].iloc[i - 1])
    o1, c1 = float(df["open"].iloc[i]), float(df["close"].iloc[i])
    prev_bull = c0 > o0
    curr_bear = c1 < o1
    return prev_bull and curr_bear and c1 <= o0 and o1 >= c0


def hammer(df: pd.DataFrame, i: int) -> bool:
    o, h, l, c = (float(df[x].iloc[i]) for x in ("open", "high", "low", "close"))
    body = abs(c - o)
    if body <= 0:
        return False
    lower = min(o, c) - l
    upper = h - max(o, c)
    return lower >= 2 * body and upper <= body * 0.5 and c >= o


def shooting_star(df: pd.DataFrame, i: int) -> bool:
    o, h, l, c = (float(df[x].iloc[i]) for x in ("open", "high", "low", "close"))
    body = abs(c - o)
    if body <= 0:
        return False
    upper = h - max(o, c)
    lower = min(o, c) - l
    return upper >= 2 * body and lower <= body * 0.5 and c <= o


def strong_close_above(df: pd.DataFrame, i: int, level: float) -> bool:
    c, o, h, l = (float(df[x].iloc[i]) for x in ("close", "open", "high", "low"))
    if c <= level or c <= o:
        return False
    rng = h - l
    if rng <= 0:
        return False
    return (c - l) / rng >= 0.55


def strong_close_below(df: pd.DataFrame, i: int, level: float) -> bool:
    c, o, h, l = (float(df[x].iloc[i]) for x in ("close", "open", "high", "low"))
    if c >= level or c >= o:
        return False
    rng = h - l
    if rng <= 0:
        return False
    return (h - c) / rng >= 0.55