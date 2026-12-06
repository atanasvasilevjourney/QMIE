"""Vol rank + MTF setup detection (synthetic)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from long_vol.scan.mtf_setups import detect_setups_on_closed_bar
from long_vol.scan.vol_rank import rank_by_atr_pct


def _ohlcv(n: int, *, drift: float = 0.0, noise: float = 1.0) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=n, freq="15min", tz="UTC")
    close = 100 + np.cumsum(np.full(n, drift) + np.random.default_rng(0).normal(0, noise, n))
    high = close + noise * 0.5
    low = close - noise * 0.5
    vol = np.full(n, 1000.0)
    return pd.DataFrame(
        {"open": close, "high": high, "low": low, "close": close, "volume": vol},
        index=idx,
    )


def test_donchian_breakout_long_on_spike():
    df = _ohlcv(200, noise=0.2)
    # Force last bar breakout above flat channel
    df.iloc[-30:-1, df.columns.get_loc("high")] = 100.5
    df.iloc[-30:-1, df.columns.get_loc("low")] = 99.5
    df.iloc[-30:-1, df.columns.get_loc("close")] = 100.0
    df.iloc[-1, df.columns.get_loc("high")] = 105
    df.iloc[-1, df.columns.get_loc("close")] = 104
    df.iloc[-1, df.columns.get_loc("low")] = 103
    hits = detect_setups_on_closed_bar(df, timeframe="15m", donchian_n=20, vwap_bars=48)
    names = {h.setup for h in hits}
    assert "donchian_breakout_long" in names


def test_rank_by_atr_pct_orders_symbols():
    idx = pd.date_range("2024-01-01", periods=60, freq="1D", tz="UTC")
    base = pd.DataFrame(
        {
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.0,
            "volume": 1e6,
        },
        index=idx,
    )
    wild = base.copy()
    wild["high"] = 110.0
    wild["low"] = 90.0
    wild["close"] = 100.0
    ranked = rank_by_atr_pct({"QUIET": base, "WILD": wild}, top_n=2)
    assert ranked[0].symbol == "WILD"
    assert ranked[0].atr_pct > ranked[1].atr_pct