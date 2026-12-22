"""OHLCV resampling shared by scanner paths (no backtest / requests deps)."""
from __future__ import annotations

import pandas as pd


def resample_ohlcv(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    """
    Resample OHLCV DataFrame to a lower frequency.
    rule: pandas offset alias e.g. '4h', '1D'
    """
    return df.resample(rule, label="left", closed="left").agg({
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "volume": "sum",
    }).dropna()