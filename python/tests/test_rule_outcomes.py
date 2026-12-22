"""Rule outcomes + graduation on resolved matches."""
from __future__ import annotations

import pandas as pd

from rule_engine.ledger import feed_room_state, graduation_status
from paper import first_bar_exit


def test_graduation_status_uses_resolved_matches():
    assert graduation_status(0) == "NEW"
    assert graduation_status(4) == "NEW"
    assert graduation_status(5) == "TRIAL"
    assert graduation_status(9) == "TRIAL"
    assert graduation_status(10) == "GRADUATED"


def test_feed_room_state_lanes():
    assert feed_room_state(stage="triggered", outcome_status="OPEN") == "LIVE"
    assert feed_room_state(stage="watch", outcome_status="OPEN") == "WAIT"
    assert feed_room_state(stage="triggered", outcome_status="WIN") == "CLOSED_WIN"
    assert feed_room_state(stage="triggered", outcome_status="LOSS") == "CLOSED_LOSS"


def test_first_bar_exit_long_sl():
    idx = pd.date_range("2024-06-01", periods=4, freq="4h", tz="UTC")
    df = pd.DataFrame(
        {"high": [101.0, 102.0, 99.0, 98.0], "low": [99.0, 100.0, 97.0, 96.0]},
        index=idx,
    )
    after = idx[0]
    hit = first_bar_exit(
        df,
        side="BUY",
        stop_loss=98.0,
        take_profit=105.0,
        after=after,
    )
    assert hit is not None
    reason, px, _ = hit
    assert reason == "stop_loss"
    assert px == 98.0