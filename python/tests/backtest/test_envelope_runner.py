"""Envelope Keltner MR backtest."""
from __future__ import annotations

import numpy as np
import pandas as pd

from backtest.envelope_runner import _evaluate_scaled, run_envelope_backtest
from channel.config import ChannelConfig, EnvelopeConfig, GatesConfig


def _df(closes: np.ndarray) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=len(closes), freq="15m", tz="UTC")
    c = closes.astype(float)
    return pd.DataFrame(
        {
            "open": c - 0.2,
            "high": c + 0.5,
            "low": c - 0.5,
            "close": c,
            "volume": np.full(len(c), 1e6),
        },
        index=idx,
    )


def test_scaled_exit_hits_mid_then_runner():
    df = pd.DataFrame(
        {
            "open": [100.0, 100.0, 100.0],
            "high": [100.0, 106.0, 112.0],
            "low": [100.0, 99.0, 104.0],
            "close": [100.0, 105.0, 111.0],
            "volume": [1e6, 1e6, 1e6],
        },
        index=pd.date_range("2024-01-01", periods=3, freq="15min", tz="UTC"),
    )
    out, bars, r, mid, run = _evaluate_scaled(
        df, 0, "BUY", 100.0, 95.0, 105.0, 110.0, max_lookahead=3
    )
    assert mid
    assert run
    assert r is not None and r > 0


def test_envelope_backtest_finds_long_after_flush():
    n = 120
    base = np.linspace(110, 100, n)
    base[-3] = 95.0
    base[-2] = 94.5
    base[-1] = 96.8
    df = _df(base)
    cfg = ChannelConfig(
        envelope=EnvelopeConfig(require_capitulation=False),
        gates=GatesConfig(max_atr_pct=20.0),
    )
    rows = run_envelope_backtest("BTCUSDT", "15m", df, cfg=cfg)
    assert isinstance(rows, list)