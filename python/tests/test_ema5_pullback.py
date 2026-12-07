"""EMA5 trend pullback helpers and patterns."""
from __future__ import annotations

import numpy as np
import pandas as pd

from rule_engine.htf_bias import htf_long_bias
from rule_engine.patterns import bullish_engulfing, hammer
from rule_engine.registry import get_rule
from tests.conftest import _df_from_close


def test_bullish_engulfing_detected():
    o = np.array([100.0, 99.0, 98.0])
    c = np.array([99.5, 98.0, 101.5])
    df = pd.DataFrame(
        {"open": o, "high": np.maximum(o, c) + 0.5, "low": np.minimum(o, c) - 0.5,
         "close": c, "volume": [1e3, 1e3, 2e3]},
        index=pd.date_range("2024-01-01", periods=3, freq="5min", tz="UTC"),
    )
    assert bullish_engulfing(df, 2)


def test_hammer_detected():
    df = pd.DataFrame(
        {
            "open": [99.8],
            "high": [100.05],
            "low": [97.0],
            "close": [100.0],
            "volume": [1000.0],
        },
        index=pd.date_range("2024-01-01", periods=1, freq="5min", tz="UTC"),
    )
    assert hammer(df, 0)


def test_htf_long_bias_on_uptrend():
    close = np.linspace(100.0, 150.0, 260)
    df = _df_from_close(close, freq="1h")
    assert htf_long_bias(df, ema_len=50) is True


def test_ema5_rule_rejects_without_htf():
    rule = get_rule("ema5_trend_pullback")
    assert rule is not None
    df = _df_from_close(np.linspace(100, 110, 150), freq="5min")
    sig = rule.evaluate(
        df, symbol="BTCUSDT", timeframe="5m", params={"allowed_symbols": ["BTCUSDT"]},
        min_bars=80, htf_df=None,
    )
    assert sig is None