from __future__ import annotations

import numpy as np
import pandas as pd

from long_vol.donchian_1h.channels import compute_donchian_1h
from long_vol.donchian_1h.backtest import run_donchian_1h_backtest


def _bars(n: int, flat: float = 100.0) -> pd.DataFrame:
    idx = pd.date_range("2024-06-01", periods=n, freq="1h", tz="UTC")
    return pd.DataFrame(
        {
            "open": flat,
            "high": flat + 1,
            "low": flat - 1,
            "close": flat,
            "volume": 1000.0,
        },
        index=idx,
    )


def test_donchian_prior_window_excludes_current_bar():
    df = _bars(30)
    ch = compute_donchian_1h(df, entry_n=5)
    # Spike last bar only — should not raise don_up on same bar without prior breaks
    df.iloc[-1, df.columns.get_loc("high")] = 200
    df.iloc[-1, df.columns.get_loc("close")] = 199
    ch2 = compute_donchian_1h(df, entry_n=5)
    assert float(ch2.df["don_up"].iloc[-1]) < 199


def test_short_break_flags_on_close_below_channel():
    df = _bars(40, flat=100.0)
    for i in range(-6, -1):
        df.iloc[i, df.columns.get_loc("high")] = 101
        df.iloc[i, df.columns.get_loc("low")] = 99
        df.iloc[i, df.columns.get_loc("close")] = 100
    df.iloc[-1, df.columns.get_loc("low")] = 90
    df.iloc[-1, df.columns.get_loc("close")] = 91
    df.iloc[-1, df.columns.get_loc("high")] = 92
    ch = compute_donchian_1h(df, entry_n=5)
    assert bool(ch.df["break_short"].iloc[-1])


def test_backtest_runs_on_synthetic():
    df = _bars(200)
    rng = np.random.default_rng(0)
    df["close"] = 100 + np.cumsum(rng.normal(0, 0.5, len(df)))
    df["high"] = df["close"] + 0.5
    df["low"] = df["close"] - 0.5
    df["open"] = df["close"].shift(1).fillna(100)
    res = run_donchian_1h_backtest({"X": df}, cooldown_bars=1)
    assert "n" in res.summary