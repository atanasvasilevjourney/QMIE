"""ATR volatility tape + ADR target context — examples with synthetic OHLCV."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scanner.range_measures import (
    adr_metrics_for_target,
    adr_series,
    scan_atr_volatility,
    target_adr_mult,
)


def _ohlcv_from_close(closes: list[float], spread: float = 2.0) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=len(closes), freq="4h", tz="UTC")
    c = np.asarray(closes, dtype=float)
    return pd.DataFrame(
        {
            "open": c,
            "high": c + spread,
            "low": c - spread,
            "close": c,
            "volume": 1.0,
        },
        index=idx,
    )


def _daily_from_ranges(ranges: list[float], base: float = 50_000.0) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=len(ranges), freq="1D", tz="UTC")
    rows = []
    close = base
    for rng in ranges:
        lo = close - rng / 2
        hi = close + rng / 2
        rows.append({"open": close, "high": hi, "low": lo, "close": close, "volume": 1.0})
    return pd.DataFrame(rows, index=idx)


class TestAdrExamples:
    def test_btc_style_tp_is_fraction_of_adr(self):
        """TP 2.5× ATR on 4h is often <1× daily ADR on BTC-like daily ranges."""
        daily = _daily_from_ranges([1800.0] * 20, base=100_000.0)
        adr_last = float(adr_series(daily, 14).iloc[-1])
        assert adr_last == pytest.approx(1800.0)
        entry = 100_000.0
        atr_4h = 800.0
        tp = entry + 2.5 * atr_4h
        tp_adr = target_adr_mult(entry, tp, adr_value=adr_last)
        assert tp_adr == pytest.approx(2000.0 / 1800.0, rel=0.01)

    def test_eth_style_wider_daily_range(self):
        daily = _daily_from_ranges([120.0] * 20, base=3_500.0)
        m = adr_metrics_for_target(
            entry=3_500.0,
            stop_loss=3_500.0 - 1.5 * 45.0,
            take_profit=3_500.0 + 2.5 * 45.0,
            side="BUY",
            daily_df=daily,
        )
        assert m is not None
        assert m.adr_pct == pytest.approx(120.0 / 3500.0 * 100.0, rel=0.01)
        assert m.sl_adr == pytest.approx(67.5 / 120.0, rel=0.02)
        assert m.tp_adr == pytest.approx(112.5 / 120.0, rel=0.02)

    def test_sol_like_high_atr_pct_on_signal_tf(self, bull_trend_df):
        panels = {
            "SOLUSDT": bull_trend_df,
            "BTCUSDT": bull_trend_df.assign(close=bull_trend_df["close"] * 10),
        }
        ranked = scan_atr_volatility(panels, timeframe="4h", top_n=2)
        assert len(ranked) == 2
        assert all(r.atr_pct > 0 for r in ranked)
        assert ranked[0].timeframe == "4h"


class TestComputeSignalAdrFields:
    def test_compute_signal_populates_adr_when_daily_supplied(self, bull_trend_df):
        from scanner.signal_engine import compute_signal

        daily = _daily_from_ranges([500.0] * 250, base=float(bull_trend_df["close"].iloc[-1]))
        sig = compute_signal(
            bull_trend_df,
            symbol="BTCUSDT",
            timeframe="4h",
            daily_df=daily,
        )
        assert sig is not None
        assert sig.atr_pct is not None
        assert sig.adr_pct is not None
        assert sig.tp_adr is not None
        assert sig.sl_adr is not None
        assert sig.tp_adr > sig.sl_adr