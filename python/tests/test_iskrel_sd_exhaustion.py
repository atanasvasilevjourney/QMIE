"""Iskrel S/D exhaustion confluence + Discord routing."""
from __future__ import annotations

import numpy as np
import pandas as pd

from iskrel_sd.alert import setup_to_tvsignal
from iskrel_sd.exhaustion import ExhaustionConfig, assess_exhaustion
from iskrel_sd.scan import SDSetup, scan_sd_setup
from iskrel_sd.zones import SDZone
from models import AssetClass, EventType, Side
from notifiers.routing import discord_main_accepts, discord_sd_accepts


def _trending_up_df(n: int = 260, freq: str = "4h") -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=n, freq=freq, tz="UTC")
    base = np.full(n, 100.0)
    base[-40:] = np.linspace(100, 135, 40)
    close = pd.Series(base + np.sin(np.linspace(0, 20, n)) * 0.3, index=idx)
    high = close + 1.2
    low = close - 0.4
    return pd.DataFrame(
        {"open": close.shift(1).fillna(close), "high": high, "low": low, "close": close, "volume": 1e6},
        index=idx,
    )


def test_assess_exhaustion_supply_uptrend_high_rsi():
    df = _trending_up_df()
    closed = df.iloc[:-1]
    read = assess_exhaustion(
        closed,
        side="SELL",
        cfg=ExhaustionConfig(min_trend_pct=0.001, rsi_ob=55.0, adx_min=10.0),
    )
    assert read.trending_into_zone
    assert read.rsi_exhaustion
    assert read.rsi > 50


def test_discord_sd_routing():
    from models import Grade, TVSignal

    sd = TVSignal(
        strategy="Iskrel-SD-Exhaust-4h",
        event=EventType.ENTRY,
        symbol="SOLUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe="4h",
        side=Side.SELL,
        setup_type="iskrel_sd_exhaust",
        grade=Grade.A,
    )
    tema = TVSignal(
        strategy="QMIE-Scanner",
        event=EventType.ENTRY,
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe="4h",
        side=Side.BUY,
        grade=Grade.A,
        setup_type="tema_scan",
    )
    assert discord_sd_accepts(sd)
    assert not discord_sd_accepts(tema)
    assert discord_main_accepts(tema, sd_webhook_armed=True)
    assert not discord_main_accepts(sd, sd_webhook_armed=True)
    assert discord_main_accepts(sd, sd_webhook_armed=False)


def test_setup_to_tvsignal_exhaust_strategy_name():
    z = SDZone(
        kind="supply",
        top=110.0,
        bottom=108.0,
        pivot_ts=pd.Timestamp("2024-06-01", tz="UTC"),
        pivot_idx=10,
    )
    setup = SDSetup(
        symbol="DOTUSDT",
        timeframe="15m",
        side="SELL",
        zone=z,
        signal_price=109.0,
        stop_loss=111.0,
        take_profit=105.0,
        bar_ts=pd.Timestamp("2024-06-01T12:00:00", tz="UTC"),
        tema_grade=None,
        tema_score=None,
        reason="test",
        lane="exhaustion",
        rsi_value=72.0,
        adx_value=24.0,
        exhaustion_summary="trend→zone · RSI=72 · ADX↓ 24",
    )
    sig = setup_to_tvsignal(setup)
    assert sig.strategy == "Iskrel-SD-Exhaust-15m"
    assert sig.setup_type == "iskrel_sd_exhaust"