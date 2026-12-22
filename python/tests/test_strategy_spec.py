"""Strategy YAML specs and engine."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pytest

from backtest.strategy_engine import apply_gates, run_strategy_spec
from backtest.strategy_spec import REPO_ROOT, load_strategy_spec
from tests.conftest import _df_from_close


def test_load_crypto_standard_spec():
    spec = load_strategy_spec(REPO_ROOT / "strategy" / "tema-crypto-standard.yaml")
    assert spec.name == "tema-crypto-standard"
    assert "BTCUSDT" in spec.symbols()
    assert spec.timeframes == ["1h", "4h"]
    assert spec.gates["min_adx"] == 20
    assert spec.split_for("BTCUSDT") == date(2025, 1, 1)


def test_load_tradfi_grouped_windows():
    spec = load_strategy_spec(REPO_ROOT / "strategy" / "tema-tradfi.yaml")
    assert spec.split_for("BTCUSDT") == date(2025, 1, 1)
    assert spec.split_for("XAUUSDT") == date(2026, 1, 1)
    assert spec.start_for("XAUUSDT") == date(2025, 12, 1)


def test_apply_gates_adx():
    import pandas as pd

    df = pd.DataFrame({
        "atr_pct": [0.5, 0.5, 0.1],
        "adx_value": [25, 10, 30],
    })
    out = apply_gates(df, {"min_adx": 20, "min_atr_pct": 0.4, "max_atr_pct": 4.0})
    assert len(out) == 1
    assert out.iloc[0]["adx_value"] == 25


def test_run_strategy_spec_synthetic(monkeypatch):
    spec = load_strategy_spec(REPO_ROOT / "strategy" / "tema-tradfi.yaml")
    spec.symbol_windows = [spec.symbol_windows[0]]  # BTC only
    spec.timeframes = ["4h"]

    n = 450
    close = np.linspace(100.0, 180.0, n)
    fake = _df_from_close(close, freq="4h", start="2024-06-01")

    def fake_load(sym, tf, start, end, **kw):
        return fake

    monkeypatch.setattr("backtest.strategy_engine.load_klines_merged", fake_load)
    raw, gated, counts = run_strategy_spec(spec, date(2026, 12, 1))
    assert len(counts) == 1
    assert len(raw) > 0