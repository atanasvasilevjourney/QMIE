"""15m 200 EMA trend gate for channel + Iskrel setup lanes."""
from __future__ import annotations

import numpy as np
import pandas as pd

from setup_trend_filter import passes_setup_trend_filter


def _df(closes: list[float]) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=len(closes), freq="15min", tz="UTC")
    c = np.asarray(closes, dtype=float)
    return pd.DataFrame(
        {
            "open": c,
            "high": c + 0.1,
            "low": c - 0.1,
            "close": c,
            "volume": 1.0,
        },
        index=idx,
    )


def test_blocks_sell_above_ema200():
    # Rising series → last closed bar above slow EMA
    closes = [100.0 + i * 0.5 for i in range(250)]
    df = _df(closes)
    assert passes_setup_trend_filter(df, side="SELL", ema_len=200) is False


def test_allows_sell_below_ema200():
    closes = [100.0 - i * 0.5 for i in range(250)]
    df = _df(closes)
    assert passes_setup_trend_filter(df, side="SELL", ema_len=200) is True


def test_blocks_buy_below_ema200():
    closes = [100.0 - i * 0.5 for i in range(250)]
    df = _df(closes)
    assert passes_setup_trend_filter(df, side="BUY", ema_len=200) is False


def test_allows_buy_above_ema200():
    closes = [100.0 + i * 0.5 for i in range(250)]
    df = _df(closes)
    assert passes_setup_trend_filter(df, side="BUY", ema_len=200) is True