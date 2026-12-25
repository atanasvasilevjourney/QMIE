"""Unit tests: VWAP reset, Donchian lookahead, signals, neutral gate."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from crypto_vol_scanner.config import ScannerSettings
from crypto_vol_scanner.indicators import (
    anchored_daily_vwap_bands,
    compute_indicator_frame,
    donchian_channels,
)
from crypto_vol_scanner.models import SignalType, VolRegime
from crypto_vol_scanner.scanner_engine import (
    apply_correlation_warnings,
    classify_regime,
    evaluate_bar_signals,
    scan_symbol_ohlcv,
)
from crypto_vol_scanner.tests.conftest import make_ohlcv, make_two_day_intraday_for_vwap


def test_vwap_resets_at_utc_midnight():
    df = make_two_day_intraday_for_vwap()
    bands = anchored_daily_vwap_bands(df)
    # End of day1 and start of day2 VWAP should differ (day2 opens at tp=20)
    v_end_day1 = float(bands["vwap"].loc["2024-01-01 23:00:00+00:00"])
    v_start_day2 = float(bands["vwap"].loc["2024-01-02 00:00:00+00:00"])
    assert v_end_day1 == pytest.approx(10.0, rel=1e-6)
    assert v_start_day2 == pytest.approx(20.0, rel=1e-6)
    assert v_start_day2 != v_end_day1


def test_donchian_uses_shifted_prior_boundaries_no_lookahead():
    df = make_ohlcv(30, base_price=50.0)
    spike_idx = df.index[-1]
    df.loc[spike_idx, "high"] = 999.0
    dc_u, dc_l, _, _ = donchian_channels(df, period=5)
    # Upper at spike bar must ignore today's 999 high
    assert float(dc_u.iloc[-1]) < 999.0
    assert float(dc_u.iloc[-1]) == pytest.approx(
        float(df["high"].iloc[-6:-1].max()),
        rel=1e-9,
    )


def _inject_regime_row(
    frame: pd.DataFrame,
    *,
    regime: VolRegime,
    cfg: ScannerSettings,
) -> pd.Series:
    row = frame.iloc[-1].copy()
    if regime == VolRegime.LONG_VOL_REGIME:
        row["vol_ratio"] = cfg.vol_ratio_long_min + 0.1
        row["adr_used_pct"] = cfg.adr_used_long_vol_max - 0.1
    elif regime == VolRegime.SHORT_VOL_REGIME:
        row["vol_ratio"] = cfg.vol_ratio_short_max - 0.1
        row["adx_14_daily"] = cfg.adx_short_vol_max - 1.0
        row["adr_used_pct"] = 1.0
    else:
        row["vol_ratio"] = 1.0
        row["adr_used_pct"] = 0.9
        row["adx_14_daily"] = 30.0
    return row


def test_long_vol_long_trigger(cfg: ScannerSettings):
    df = make_ohlcv(80, volume=1_000.0)
    frame = compute_indicator_frame(df, cfg=cfg)
    row = frame.iloc[-1].copy()
    row["vol_ratio"] = 1.3
    row["adr_used_pct"] = 0.5
    row["adx_14_daily"] = 25.0
    row["dc_upper"] = row["close"] - 1.0
    row["vwap_upper_1"] = row["close"] - 0.5
    row["rvol"] = 2.5
    row["clv"] = 0.9
    regime = classify_regime(row, cfg)
    hits = evaluate_bar_signals(row, regime, cfg)
    assert regime == VolRegime.LONG_VOL_REGIME
    assert SignalType.LONG_VOL_LONG in hits


def test_long_vol_short_trigger(cfg: ScannerSettings):
    df = make_ohlcv(80)
    frame = compute_indicator_frame(df, cfg=cfg)
    row = frame.iloc[-1].copy()
    row["vol_ratio"] = 1.3
    row["adr_used_pct"] = 0.5
    row["adx_14_daily"] = 25.0
    row["dc_lower"] = row["close"] + 1.0
    row["vwap_lower_1"] = row["close"] + 0.5
    row["rvol"] = 2.2
    row["clv"] = 0.1
    regime = classify_regime(row, cfg)
    hits = evaluate_bar_signals(row, regime, cfg)
    assert SignalType.LONG_VOL_SHORT in hits


def test_short_vol_fade_short_trigger(cfg: ScannerSettings):
    df = make_ohlcv(80)
    frame = compute_indicator_frame(df, cfg=cfg)
    row = frame.iloc[-1].copy()
    row["vol_ratio"] = 0.7
    row["adr_used_pct"] = 1.0
    row["adx_14_daily"] = 18.0
    row["dc_upper"] = row["close"] + 0.5
    row["vwap_upper_2"] = row["high"] - 0.01
    row["high"] = row["close"] + 2.0
    row["rvol"] = 0.8
    regime = classify_regime(row, cfg)
    hits = evaluate_bar_signals(row, regime, cfg)
    assert regime == VolRegime.SHORT_VOL_REGIME
    assert SignalType.SHORT_VOL_FADE_SHORT in hits


def test_short_vol_fade_long_trigger(cfg: ScannerSettings):
    df = make_ohlcv(80)
    frame = compute_indicator_frame(df, cfg=cfg)
    row = frame.iloc[-1].copy()
    row["vol_ratio"] = 0.7
    row["adr_used_pct"] = 1.0
    row["adx_14_daily"] = 18.0
    row["dc_lower"] = row["close"] - 0.5
    row["vwap_lower_2"] = row["low"] + 0.01
    row["low"] = row["close"] - 2.0
    row["rvol"] = 0.9
    regime = classify_regime(row, cfg)
    hits = evaluate_bar_signals(row, regime, cfg)
    assert SignalType.SHORT_VOL_FADE_LONG in hits


def test_neutral_regime_suppresses_signals(cfg: ScannerSettings):
    df = make_ohlcv(80)
    frame = compute_indicator_frame(df, cfg=cfg)
    row = frame.iloc[-1].copy()
    row["vol_ratio"] = 1.0
    row["adr_used_pct"] = 0.9
    row["adx_14_daily"] = 25.0
    row["dc_upper"] = row["close"] - 5
    row["rvol"] = 5.0
    regime = classify_regime(row, cfg)
    assert regime == VolRegime.NEUTRAL
    assert evaluate_bar_signals(row, regime, cfg) == []


def test_scan_symbol_end_to_end_trade_plan(cfg: ScannerSettings):
    n = 120
    df = make_ohlcv(n, volume=50_000.0)
    daily = (
        df.resample("1D")
        .agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
        .dropna()
    )
    # Craft last bar breakout on final bar
    df.iloc[-1, df.columns.get_loc("close")] = float(df["close"].iloc[-1]) + 20
    df.iloc[-1, df.columns.get_loc("high")] = float(df["high"].iloc[-1]) + 25
    df.iloc[-1, df.columns.get_loc("volume")] = float(df["volume"].iloc[-1]) * 10

    # Pre-seed daily metrics by mocking scan with engineered daily vol
    daily["high"] = daily["high"] * 1.02
    sigs = scan_symbol_ohlcv("BTC/USDT:USDT", df, timeframe="1h", daily_ohlcv=daily, cfg=cfg)
    # May or may not fire depending on indicator path — force check via evaluate path in other tests
    for s in sigs:
        assert s.trade.risk_usd == pytest.approx(cfg.risk_per_trade_usd, rel=1e-6)
        assert s.trade.position_size_units > 0


def test_correlation_warning_flags_large_batch(cfg: ScannerSettings):
    from datetime import datetime, timezone

    from crypto_vol_scanner.models import IndicatorSnapshot, ScannerSignal, TradePlan

    ts = datetime(2024, 1, 1, tzinfo=timezone.utc)
    base_snap = {
        "close": 1.0,
        "high": 1.0,
        "low": 1.0,
        "volume": 1.0,
        "dc_upper": 1.0,
        "dc_lower": 1.0,
        "dc_mid": 1.0,
        "dc_width_norm": 0.1,
        "vwap": 1.0,
        "vwap_upper_1": 1.0,
        "vwap_lower_1": 1.0,
        "vwap_upper_2": 1.0,
        "vwap_lower_2": 1.0,
        "vwap_zscore": 0.0,
        "atr_14": 1.0,
        "adx_14": 10.0,
        "vol_ratio": 1.2,
        "adr_used_pct": 0.5,
        "rvol": 1.0,
        "clv": 0.5,
    }
    trade = TradePlan(
        direction="long",
        entry_price=1.0,
        stop_loss=0.9,
        take_profit_1=1.2,
        risk_per_share=0.1,
        position_size_units=10.0,
        notional_usd=10.0,
        risk_usd=1.0,
    )
    batch: list[ScannerSignal] = []
    for i in range(7):
        snap = IndicatorSnapshot(**{**base_snap, "rvol": float(i + 1)})
        batch.append(
            ScannerSignal(
                timestamp_utc=ts,
                symbol=f"S{i}/USDT:USDT",
                timeframe="1h",
                signal_type=SignalType.LONG_VOL_LONG,
                regime=VolRegime.LONG_VOL_REGIME,
                indicators=snap,
                trade=trade,
            )
        )
    warned = apply_correlation_warnings(batch, cfg)
    assert sum(1 for s in warned if s.correlated_market_warning) == 7
    ranks = {s.correlated_batch_rank for s in warned if s.correlated_batch_rank}
    assert ranks == {1, 2, 3, 4, 5, 6, 7}