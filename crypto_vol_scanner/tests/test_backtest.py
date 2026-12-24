"""Backtest engine smoke tests on synthetic paths."""

import numpy as np
import pandas as pd

from crypto_vol_scanner.backtest_engine import simulate_symbol, summarize_trades
from crypto_vol_scanner.config import ScannerSettings
from crypto_vol_scanner.tests.conftest import make_ohlcv


def test_backtest_runs_without_error_on_synthetic():
    cfg = ScannerSettings(donchian_period=5, rvol_period=5, adr_lookback_days=5, vol_ratio_atr_sma_period=5)
    df = make_ohlcv(200, volume=100_000.0)
    # Inject a late spike for potential signal
    df.iloc[-3:, df.columns.get_loc("volume")] *= 5
    df.iloc[-1, df.columns.get_loc("close")] += 15
    df.iloc[-1, df.columns.get_loc("high")] += 20
    daily = df.resample("1D").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    )
    trades = simulate_symbol("TEST/USDT:USDT", df, daily_ohlcv=daily, cfg=cfg)
    summary = summarize_trades(trades)
    assert summary.trades >= 0
    if trades:
        assert np.isfinite(trades[0].r_multiple)