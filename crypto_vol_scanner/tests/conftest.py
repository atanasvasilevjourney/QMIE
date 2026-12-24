"""Synthetic OHLCV fixtures for deterministic indicator tests."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from crypto_vol_scanner.config import ScannerSettings


@pytest.fixture
def cfg() -> ScannerSettings:
    return ScannerSettings(
        account_equity_usd=50_000.0,
        risk_per_trade_pct=0.75,
        donchian_period=5,
        rvol_period=5,
        adr_lookback_days=5,
        vol_ratio_atr_sma_period=5,
        min_quote_volume_usd=1.0,
    )


def make_ohlcv(
    n: int,
    *,
    start: str = "2024-06-01 00:00:00+00:00",
    freq: str = "1h",
    base_price: float = 100.0,
    volume: float = 1_000.0,
) -> pd.DataFrame:
    idx = pd.date_range(start=start, periods=n, freq=freq, tz="UTC")
    close = base_price + np.linspace(0, 1, n)
    df = pd.DataFrame(
        {
            "open": close - 0.2,
            "high": close + 0.5,
            "low": close - 0.5,
            "close": close,
            "volume": volume,
        },
        index=idx,
    )
    return df


def make_two_day_intraday_for_vwap() -> pd.DataFrame:
    """Two UTC days of 1h bars with known volume for VWAP reset test."""
    day1 = pd.date_range("2024-01-01 00:00", periods=24, freq="1h", tz="UTC")
    day2 = pd.date_range("2024-01-02 00:00", periods=24, freq="1h", tz="UTC")
    idx = day1.union(day2)
    # Day1: flat tp=10, vol=100 each bar; Day2 first bar jumps tp
    tp1 = 10.0
    tp2_first = 20.0
    rows = []
    for i, ts in enumerate(idx):
        if ts.date().isoformat() == "2024-01-01":
            c = tp1
            v = 100.0
        elif ts.hour == 0:
            c = tp2_first
            v = 100.0
        else:
            c = tp1
            v = 100.0
        rows.append(
            {
                "open": c,
                "high": c + 1,
                "low": c - 1,
                "close": c,
                "volume": v,
            }
        )
    return pd.DataFrame(rows, index=idx)