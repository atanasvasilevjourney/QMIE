"""S/D + liq combo merge logic."""
from __future__ import annotations

import pandas as pd

from iskrel_combo.scan import _merge_levels
from iskrel_liq.scan import LiqSetup
from iskrel_sd.scan import SDSetup
from iskrel_sd.zones import SDZone


def _sd(side: str, sl: float, tp: float, price: float = 100.0) -> SDSetup:
    z = SDZone(
        kind="demand" if side == "BUY" else "supply",
        top=101,
        bottom=99,
        pivot_ts=pd.Timestamp("2024-01-01", tz="UTC"),
        pivot_idx=1,
    )
    return SDSetup(
        symbol="X",
        timeframe="4h",
        side=side,
        zone=z,
        signal_price=price,
        stop_loss=sl,
        take_profit=tp,
        bar_ts=pd.Timestamp("2024-06-01", tz="UTC"),
        tema_grade=None,
        tema_score=None,
        reason="",
        lane="exhaustion",
    )


def _liq(side: str, sl: float, tp: float, price: float = 100.0) -> LiqSetup:
    return LiqSetup(
        symbol="X",
        timeframe="4h",
        side=side,
        pool_kind="buy_side",
        pool_level=98.5,
        pool_touches=2,
        signal_price=price,
        stop_loss=sl,
        take_profit=tp,
        bar_ts=pd.Timestamp("2024-06-01", tz="UTC"),
        sweep_low=98.0,
        sweep_high=101.0,
        tema_grade=None,
        tema_score=None,
        reason="",
    )


def test_merge_levels_buy_tighter_sl_liq_tp():
    sl, tp = _merge_levels(_sd("BUY", 97, 106), _liq("BUY", 98.5, 105))
    assert sl == 97
    assert tp == 105


def test_merge_levels_sell():
    sl, tp = _merge_levels(_sd("SELL", 103, 94), _liq("SELL", 101.5, 95))
    assert sl == 103
    assert tp == 95