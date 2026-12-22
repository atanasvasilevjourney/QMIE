"""Orderflow + liquidation band helpers (no network)."""
from __future__ import annotations

import pandas as pd

from scanner.flow_orderflow import (
    bucket_liquidations,
    cvd_series,
    estimate_liquidation_bands,
    _series_from_delta,
)


def test_cvd_series_cumulative():
    d = pd.Series([10.0, -5.0, 3.0])
    out = cvd_series(d)
    assert list(out) == [10.0, 5.0, 8.0]


def test_series_from_delta_aligns_timestamps():
    idx = pd.date_range("2024-01-01", periods=3, freq="4h", tz="UTC")
    df = pd.DataFrame({"close": [100.0, 101.0, 99.0]}, index=idx)
    delta = pd.Series([1.0, 2.0, -1.0], index=idx)
    rows = _series_from_delta(df, delta)
    assert len(rows) == 3
    assert rows[-1]["cvd"] == 2.0
    assert rows[-1]["delta"] == -1.0


def test_bucket_liquidations_sell_side_long_liq():
    mark = 100.0
    events = [{"price": 99.0, "notional_usd": 1000.0, "side": "SELL"}]
    bands = bucket_liquidations(events, mark, bin_pct=1.0)
    assert bands
    assert bands[0]["long_liq_usd"] == 1000.0


def test_estimate_liquidation_bands_below_above_mark():
    bands = estimate_liquidation_bands(100.0, 1_000_000.0, leverages=(10,))
    assert len(bands) == 2
    prices = sorted(float(b["price_mid"]) for b in bands)
    assert prices[0] < 100.0
    assert prices[1] > 100.0