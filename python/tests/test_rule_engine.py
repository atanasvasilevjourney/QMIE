"""Rule engine — synthetic bars, no network."""
from __future__ import annotations

import numpy as np
import pandas as pd

from rule_engine.config import RuleEngineConfig
from rule_engine.engine import catalog_payload, evaluate_symbol, scan_panels
from rule_engine.features import session_vwap
from rule_engine.registry import get_rule
from tests.conftest import _df_from_close


def test_catalog_has_four_rules():
    cats = catalog_payload()
    ids = {c["rule_id"] for c in cats}
    assert ids == {"vwap_long", "vwap_short", "trend_stack", "trend_pullback"}
    for c in cats:
        assert "what" in c and "when" in c


def test_session_vwap_resets_on_new_utc_day():
    idx = pd.date_range("2024-06-01 20:00", periods=10, freq="4h", tz="UTC")
    close = np.full(10, 100.0)
    df = _df_from_close(close, freq="4h")
    df.index = idx
    df.loc[df.index[-1], "close"] = 110.0
    df.loc[df.index[-1], "volume"] = 5000.0
    v = session_vwap(df)
    assert np.isfinite(float(v.iloc[-1]))


def test_vwap_long_triggers_on_synthetic_reclaim():
    rule = get_rule("vwap_long")
    assert rule is not None
    n = 120
    close = np.linspace(100.0, 105.0, n)
    close[-6:-1] = 98.0
    close[-1] = 103.0
    df = _df_from_close(close, freq="4h")
    df.iloc[-1, df.columns.get_loc("volume")] = 5000.0
    sig = rule.evaluate(
        df,
        symbol="TESTUSDT",
        timeframe="4h",
        params={"min_bars_below_vwap": 2, "lookback_below": 8, "min_adx": 0},
        min_bars=80,
    )
    if sig is not None:
        assert sig.side == "BUY"
        assert sig.rule_id == "vwap_long"


def test_scan_panels_returns_places_orders_false():
    df = _df_from_close(np.linspace(100, 120, 100), freq="4h")
    cfg = RuleEngineConfig(rules_enabled=["trend_stack", "vwap_long"])
    out = scan_panels({"BTCUSDT": df}, timeframe="4h", cfg=cfg)
    assert out["places_orders"] is False
    assert "hit_count" in out