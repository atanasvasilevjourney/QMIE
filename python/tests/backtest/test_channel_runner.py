"""Channel backtest walk on synthetic OHLCV."""
from __future__ import annotations

import numpy as np
import pandas as pd

from backtest.channel_runner import run_channel_backtest, rows_to_dataframe
from channel.config import ChannelConfig, GatesConfig


def _df(n: int, close: np.ndarray) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=n, freq="4h", tz="UTC")
    c = close.astype(float)
    return pd.DataFrame(
        {
            "open": c,
            "high": c + 0.5,
            "low": c - 0.5,
            "close": c,
            "volume": np.full(n, 1e6),
        },
        index=idx,
    )


def test_channel_backtest_produces_rows_and_outcomes():
    n = 120
    base = np.full(n, 100.0)
    base[-1] = 115.0
    df = _df(n, base)
    cfg = ChannelConfig(gates=GatesConfig(max_atr_pct=20.0))
    rows = run_channel_backtest("BTCUSDT", "4h", df, cfg=cfg, modes=("breakout",))
    assert len(rows) >= 1
    frame = rows_to_dataframe(rows)
    assert "outcome" in frame.columns
    assert frame["outcome"].isin(["WIN", "LOSS", "OPEN"]).any()