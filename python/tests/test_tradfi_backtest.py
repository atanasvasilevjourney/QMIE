"""TradFi + BTC backtest harness (synthetic + loader merge)."""
from __future__ import annotations

from datetime import date
from unittest.mock import patch

import numpy as np
import pandas as pd

from backtest.runner import run_backtest, results_to_dataframe
from backtest.summary_table import grade_summary_rows
from backtest.tradfi_basket import BTC_SYMBOL, DEFAULT_TRADFI_SYMBOLS
from tests.conftest import _df_from_close


def test_runner_produces_signals_on_trend():
    n = 450
    close = np.linspace(100.0, 160.0, n) + np.sin(np.linspace(0, 8, n)) * 2
    df = _df_from_close(close, freq="4h", start="2024-06-01")
    results = run_backtest("XAUUSDT", "4h", df, htf_rule="1D")
    frame = results_to_dataframe(results)
    assert len(frame) > 0
    assert frame["symbol"].iloc[0] == "XAUUSDT"


def test_grade_summary_empty_closed():
    assert grade_summary_rows(pd.DataFrame()) == []


def test_btc_symbol_in_default_basket():
    from backtest.tradfi_basket import DEFAULT_BTC_TRADFI_SYMBOLS

    assert BTC_SYMBOL == "BTCUSDT"
    assert DEFAULT_BTC_TRADFI_SYMBOLS[0] == "BTCUSDT"
    assert "XAUUSDT" in DEFAULT_BTC_TRADFI_SYMBOLS
    assert BTC_SYMBOL not in DEFAULT_TRADFI_SYMBOLS


def test_load_klines_merged_prefers_vision_when_long():
    from backtest import data_loader

    vision = _df_from_close(np.linspace(100, 200, 400), freq="1h")
    short = _df_from_close(np.linspace(100, 110, 50), freq="1h", start="2025-12-01")
    with patch.object(data_loader, "load_klines", return_value=vision):
        with patch("backtest.fapi_klines.load_klines_fapi", return_value=short):
            out = data_loader.load_klines_merged(
                "BTCUSDT", "1h", date(2024, 1, 1), date(2024, 6, 1), min_bars=350
            )
    assert len(out) == len(vision)