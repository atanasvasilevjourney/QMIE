"""Iskrel supply/demand zone detection smoke tests."""
from __future__ import annotations

import numpy as np
import pandas as pd

from iskrel_sd.zones import build_zones, zone_for_bar


def _ohlcv(n: int = 200) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=n, freq="4h", tz="UTC")
    # dip then rally to form demand structure
    close = pd.Series(100 + np.sin(np.linspace(0, 8, n)) * 5 + np.linspace(0, 2, n), index=idx)
    high = close + 0.8
    low = close - 0.8
    return pd.DataFrame(
        {"open": close, "high": high, "low": low, "close": close, "volume": 1e6},
        index=idx,
    )


def test_build_zones_returns_demand_or_supply():
    df = _ohlcv(250)
    zones = build_zones(df)
    assert isinstance(zones, list)
    kinds = {z.kind for z in zones}
    assert kinds.issubset({"demand", "supply"})
    if zones:
        assert zones[0].top >= zones[0].bottom


def test_zone_for_bar_detects_demand_touch():
    df = _ohlcv(250)
    zones = build_zones(df)
    demand = [z for z in zones if z.kind == "demand"]
    if not demand:
        return
    z = demand[0]
    atr = 2.0
    hit = zone_for_bar(z.top - 0.1, z.top + 0.2, z.top + 0.05, [z], atr)
    assert hit is z