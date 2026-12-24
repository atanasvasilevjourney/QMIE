"""Breakout Turbo Monte Carlo — synthetic trades, no network."""
from __future__ import annotations

import pandas as pd

from backtest.prop_mc import (
    TURBO_5K,
    bootstrap_runs,
    historical_start_runs,
    load_tema_aplus,
    prepare_trades,
    session_anchor,
    simulate_eval,
    size_trade,
)


def _book(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df["exit_ts"] = pd.to_datetime(df["exit_ts"], utc=True)
    return prepare_trades(df)


def _trade(
    ts: str,
    exit_ts: str,
    *,
    r: float,
    outcome: str,
    symbol: str = "BTCUSDT",
    risk_pct: float = 0.015,
    mae: float | None = None,
    tf: str = "4h",
) -> dict:
    return {
        "symbol": symbol,
        "timeframe": tf,
        "timestamp": ts,
        "exit_ts": exit_ts,
        "entry": 100.0,
        "stop_loss": 100.0 * (1.0 - risk_pct),
        "realized_r": r,
        "risk_pct": risk_pct,
        "mae_r": 0.2 if outcome == "WIN" else 1.0 if mae is None else mae,
        "outcome": outcome,
        "bars_to_outcome": 2,
        "book": "test",
    }


def test_session_anchor_before_and_after_reset():
    before = session_anchor(pd.Timestamp("2025-06-01 00:10", tz="UTC"))
    after = session_anchor(pd.Timestamp("2025-06-01 00:30", tz="UTC"))
    assert str(before) == "2025-05-31 00:30:00+00:00"
    assert str(after) == "2025-06-01 00:30:00+00:00"


def test_size_trade_caps_at_breakout_leverage():
    # 0.1% stop with $50 risk wants $50,000 notional; BTC 10x on $5k = $50k exactly.
    sized = size_trade(symbol="BTCUSDT", equity=5000.0, risk_usd=80.0, risk_pct=0.001)
    assert sized["notional"] == 50000.0
    assert sized["risk_usd"] == 50.0
    alt = size_trade(symbol="ETHUSDT", equity=5000.0, risk_usd=80.0, risk_pct=0.001)
    assert alt["notional"] == 25000.0
    assert alt["risk_usd"] == 25.0


def test_pass_when_target_hit_without_breach():
    rows = []
    t0 = pd.Timestamp("2025-01-02 04:00", tz="UTC")
    for i in range(20):
        ts = t0 + pd.Timedelta(hours=4 * i)
        rows.append(
            _trade(
                str(ts),
                str(ts + pd.Timedelta(hours=4)),
                r=1.67,
                outcome="WIN",
                symbol="BTCUSDT" if i % 2 == 0 else "ETHUSDT",
            )
        )
    result = simulate_eval(_book(rows), risk_usd=25.0, max_slots=1, guard_open_risk=True)
    assert result.status == "pass"
    assert result.final_equity >= TURBO_5K.pass_equity
    assert result.fees > 0


def test_static_max_dd_fails_after_clustered_losses():
    rows = []
    t0 = pd.Timestamp("2025-01-02 04:00", tz="UTC")
    for i in range(8):
        ts = t0 + pd.Timedelta(days=i)
        rows.append(_trade(str(ts), str(ts + pd.Timedelta(hours=4)), r=-1.0, outcome="LOSS"))
    result = simulate_eval(
        _book(rows), risk_usd=25.0, max_slots=1, guard_open_risk=False
    )
    assert result.status == "fail_maxdd"
    assert result.final_equity <= TURBO_5K.max_floor + 1.0


def test_daily_loss_fails_inside_one_session():
    rows = []
    t0 = pd.Timestamp("2025-03-10 08:00", tz="UTC")
    for i in range(6):
        ts = t0 + pd.Timedelta(hours=i)
        rows.append(
            _trade(
                str(ts),
                str(ts + pd.Timedelta(minutes=30)),
                r=-1.0,
                outcome="LOSS",
                tf="1h",
            )
        )
    result = simulate_eval(
        _book(rows), risk_usd=30.0, max_slots=1, guard_open_risk=False
    )
    assert result.status in {"fail_daily", "fail_maxdd"}
    # Six $30 losses = $180 plus fees, which exceeds both the $150 daily
    # and static Turbo buffers from a $5,000 start.
    assert result.trades_taken >= 5


def test_guard_skips_when_open_risk_exceeds_room():
    t0 = pd.Timestamp("2025-04-01 04:00", tz="UTC")
    rows = [
        _trade(str(t0), str(t0 + pd.Timedelta(hours=8)), r=-1.0, outcome="LOSS", symbol="BTCUSDT"),
        _trade(
            str(t0 + pd.Timedelta(hours=1)),
            str(t0 + pd.Timedelta(hours=8)),
            r=-1.0,
            outcome="LOSS",
            symbol="ETHUSDT",
        ),
        _trade(
            str(t0 + pd.Timedelta(hours=2)),
            str(t0 + pd.Timedelta(hours=8)),
            r=-1.0,
            outcome="LOSS",
            symbol="SOLUSDT",
        ),
        _trade(
            str(t0 + pd.Timedelta(hours=3)),
            str(t0 + pd.Timedelta(hours=8)),
            r=-1.0,
            outcome="LOSS",
            symbol="BNBUSDT",
        ),
    ]
    guarded = simulate_eval(_book(rows), risk_usd=50.0, max_slots=4, guard_open_risk=True)
    raw = simulate_eval(_book(rows), risk_usd=50.0, max_slots=4, guard_open_risk=False)
    assert guarded.trades_taken < raw.trades_taken
    assert guarded.trades_skipped >= 1


def test_guard_allows_last_shot_when_flat_and_room_is_thin():
    t0 = pd.Timestamp("2025-04-01 04:00", tz="UTC")
    # Five $25 losses leave the account just above $4,850 after fees.
    # A sixth trade must still be allowed when the book is flat.
    rows = []
    for i in range(6):
        ts = t0 + pd.Timedelta(days=i)
        rows.append(_trade(str(ts), str(ts + pd.Timedelta(hours=4)), r=-1.0, outcome="LOSS"))
    result = simulate_eval(_book(rows), risk_usd=25.0, max_slots=1, guard_open_risk=True)
    assert result.status in {"fail_daily", "fail_maxdd"}
    assert result.trades_taken >= 5


def test_load_tema_aplus_keeps_matching_timeframe(tmp_path):
    idx = pd.date_range("2025-01-02", periods=4, freq="15min", tz="UTC")
    df = pd.DataFrame(
        {
            "symbol": ["BTCUSDT"] * 4,
            "timeframe": ["15m", "15m", "4h", "15m"],
            "timestamp": idx,
            "grade": ["A+", "A", "A+", "A+"],
            "outcome": ["WIN", "WIN", "LOSS", "LOSS"],
            "realized_r": [1.67, 1.67, -1.0, -1.0],
            "entry": [100.0] * 4,
            "stop_loss": [98.5] * 4,
            "adx_value": [25.0, 25.0, 25.0, 10.0],
            "atr_pct": [1.0, 1.0, 1.0, 1.0],
            "bars_to_outcome": [2, 2, 2, 2],
        }
    )
    path = tmp_path / "tema.parquet"
    df.to_parquet(path, index=False)
    book = load_tema_aplus(path, timeframe="15m", start="2025-01-01")
    assert len(book) == 1
    assert book.iloc[0]["timeframe"] == "15m"
    assert book.iloc[0]["outcome"] == "WIN"
    assert book.iloc[0]["book"] == "tema_15m_aplus"


def test_historical_and_bootstrap_return_runs():
    rows = []
    t0 = pd.Timestamp("2025-01-06 04:00", tz="UTC")
    for i in range(40):
        ts = t0 + pd.Timedelta(hours=12 * i)
        win = i % 3 != 0
        rows.append(
            _trade(
                str(ts),
                str(ts + pd.Timedelta(hours=4)),
                r=1.67 if win else -1.0,
                outcome="WIN" if win else "LOSS",
                symbol=["BTCUSDT", "ETHUSDT", "SOLUSDT"][i % 3],
            )
        )
    book = _book(rows)
    hist = historical_start_runs(book, risk_usd=20.0, step_days=7)
    boot = bootstrap_runs(book, n_sims=25, seed=1, risk_usd=20.0, max_trades=80)
    assert len(hist) >= 1
    assert len(boot) == 25
    assert all(r.status in {"pass", "fail_daily", "fail_maxdd", "incomplete"} for r in boot)
