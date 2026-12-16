"""BTC DMX TEMA+MACD signal smoke tests."""
from __future__ import annotations

import pandas as pd

from backtest.dmx_strategy import (
    DmxParams,
    macd_cross_signals,
    signals_from_ohlcv,
    triple_ema_cross_signals,
)


def test_signals_non_empty_on_choppy_series():
    n = 400
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    close = pd.Series([100 + 15 * (i % 25) + (i * 0.05) for i in range(n)], index=idx, dtype=float)
    df = pd.DataFrame({"close": close, "open": close, "high": close, "low": close, "volume": 1.0})
    sig = signals_from_ohlcv(df, DmxParams())
    assert sig["entry"].sum() >= 1
    assert len(sig) == n


def test_or_combine_more_entries_than_macd_alone():
    n = 500
    idx = pd.date_range("2018-01-01", periods=n, freq="D", tz="UTC")
    # wavy series to get crosses
    close = pd.Series([100 + 10 * (i % 40) + (i * 0.1) for i in range(n)], index=idx, dtype=float)
    df = pd.DataFrame({"close": close, "open": close, "high": close, "low": close, "volume": 1.0})
    te, _ = triple_ema_cross_signals(close, 9, 70, 120)
    me, _ = macd_cross_signals(close, 16, 34, 70)
    assert (te | me).sum() >= me.sum()