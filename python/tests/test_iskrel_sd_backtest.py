import pandas as pd

from iskrel_sd.backtest import SDBacktestRow, summarize_rows

_TS = pd.Timestamp("2025-06-01", tz="UTC")


def test_summarize_rows_empty():
    s = summarize_rows([])
    assert s["n"] == 0


def test_summarize_rows_pf():
    rows = [
        SDBacktestRow(
            symbol="BTCUSDT",
            timeframe="4h",
            timestamp=_TS,
            side="BUY",
            zone_kind="demand",
            tema_grade="A",
            entry=100.0,
            stop_loss=99.0,
            take_profit=102.0,
            rr_ratio=2.0,
            outcome="WIN",
            bars_to_outcome=3,
            realized_r=2.0,
        ),
        SDBacktestRow(
            symbol="BTCUSDT",
            timeframe="4h",
            timestamp=_TS,
            side="BUY",
            zone_kind="demand",
            tema_grade="A",
            entry=100.0,
            stop_loss=99.0,
            take_profit=102.0,
            rr_ratio=2.0,
            outcome="LOSS",
            bars_to_outcome=2,
            realized_r=-1.0,
        ),
    ]
    s = summarize_rows(rows)
    assert s["n"] == 2
    assert s["win_pct"] == 0.5
    assert abs(s["expectancy_r"] - 0.5) < 1e-9
    assert abs(s["pf"] - 2.0) < 1e-9