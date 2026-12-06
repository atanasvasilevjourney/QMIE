"""1H Donchian channels — prior-window (no peek), Pine/radar parity style."""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from scanner.indicators import atr


@dataclass(frozen=True)
class Donchian1hFrame:
    df: pd.DataFrame


def compute_donchian_1h(
    df1h: pd.DataFrame,
    *,
    entry_n: int = 20,
    exit_n: int = 10,
    atr_len: int = 14,
) -> Donchian1hFrame:
    h = df1h.sort_index()
    don_up = h["high"].rolling(entry_n, min_periods=entry_n).max().shift(1)
    don_dn = h["low"].rolling(entry_n, min_periods=entry_n).min().shift(1)
    don_mid = (don_up + don_dn) / 2.0
    exit_up = h["high"].rolling(exit_n, min_periods=exit_n).max().shift(1)
    exit_dn = h["low"].rolling(exit_n, min_periods=exit_n).min().shift(1)
    atr1 = atr(h, atr_len)

    out = pd.DataFrame(
        {
            "open": h["open"],
            "high": h["high"],
            "low": h["low"],
            "close": h["close"],
            "volume": h["volume"],
            "don_up": don_up,
            "don_dn": don_dn,
            "don_mid": don_mid,
            "exit_up": exit_up,
            "exit_dn": exit_dn,
            "atr": atr1,
        },
        index=h.index,
    )
    out["break_long"] = out["close"] > out["don_up"]
    out["break_short"] = out["close"] < out["don_dn"]
    return Donchian1hFrame(df=out)