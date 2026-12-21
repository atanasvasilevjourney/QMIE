"""Ladder exit evaluator."""
from __future__ import annotations

import pandas as pd

from backtest.envelope_ladder import LadderPlan, evaluate_ladder, ladder_prices


def test_ladder_prices_short_ordering():
    p = ladder_prices(
        "SELL",
        100.0,
        110.0,
        kc_mid=95.0,
        kc_upper=105.0,
        kc_lower=85.0,
        plan=LadderPlan(tp1_mode="1r"),
    )
    assert p is not None
    tp1, tp2, tp3 = p
    assert tp1 == 90.0
    assert tp2 == 85.0
    assert tp3 == 85.0  # 1.5R reaches lower band in this fixture


def test_tp1_then_be_stops_at_entry():
    df = pd.DataFrame(
        {
            "open": [100.0, 98.0, 99.5],
            "high": [100.0, 99.0, 100.5],
            "low": [100.0, 89.0, 99.0],
            "close": [100.0, 90.0, 100.0],
            "volume": [1e6, 1e6, 1e6],
        },
        index=pd.date_range("2024-01-01", periods=3, freq="15min", tz="UTC"),
    )
    out, bars, r, h1, h2, h3 = evaluate_ladder(
        df,
        0,
        "SELL",
        100.0,
        110.0,
        kc_mid=95.0,
        kc_upper=105.0,
        kc_lower=80.0,
        plan=LadderPlan(tp1_mode="1r"),
        max_lookahead=3,
    )
    assert h1
    assert bars == 2
    assert r is not None
    assert 0 < r < 0.35  # partial TP1 (30% @ 1R) then BE flat on rest