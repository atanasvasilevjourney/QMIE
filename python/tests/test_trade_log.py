"""Trade log saves each entry and walks later bars. Stop prints before target."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from db import Database
from models import EventType, Grade, Side, TVSignal
from trade_log import walk_frame, walk_trade_log


def _sig(**kw) -> TVSignal:
    defaults = dict(
        strategy="QMIE-Scanner",
        event=EventType.ENTRY,
        symbol="BTCUSDT",
        side=Side.BUY,
        timeframe="1h",
        signal_price=100.0,
        stop_loss=95.0,
        take_profit=110.0,
        score=80.0,
        grade=Grade.A,
        bar_time=int(pd.Timestamp("2024-06-01 00:00:00", tz="UTC").timestamp() * 1000),
    )
    defaults.update(kw)
    return TVSignal(**defaults)


def _bars(highs, lows, start="2024-06-01") -> pd.DataFrame:
    idx = pd.date_range(start, periods=len(highs), freq="1h", tz="UTC")
    close = [(h + lo) / 2 for h, lo in zip(highs, lows)]
    return pd.DataFrame(
        {"open": close, "high": highs, "low": lows, "close": close, "volume": [1.0] * len(highs)},
        index=idx,
    )


@pytest.fixture
async def db(tmp_path: Path) -> Database:
    d = Database(f"sqlite+aiosqlite:///{tmp_path / 't.db'}")
    await d.init()
    return d


def test_walk_frame_target_after_signal_bar():
    df = _bars([101, 112], [99, 98])
    out = walk_frame(
        df, side="BUY", entry=100.0, stop=95.0, take=110.0, after=df.index[0],
    )
    assert out["status"] == "WIN"
    assert out["r"] == pytest.approx(2.0)
    assert out["exit_bar"] == str(df.index[1])


def test_walk_frame_same_bar_stop_wins():
    df = _bars([101, 120], [99, 90])
    out = walk_frame(
        df, side="BUY", entry=100.0, stop=95.0, take=110.0, after=df.index[0],
    )
    assert out["status"] == "LOSS"
    assert out["exit_reason"] == "stop_loss"
    assert out["r"] == pytest.approx(-1.0)


def test_walk_frame_without_levels_has_no_r():
    out = walk_frame(_bars([101], [99]), side="BUY", entry=100.0, stop=None, take=None, after=None)
    assert out["status"] == "NO_LEVELS"
    assert out["r"] is None


@pytest.mark.asyncio
async def test_walk_persists_each_entry_and_skips_paper_exits(db: Database):
    buy = await db.insert_signal(_sig())
    bare = await db.insert_signal(_sig(
        symbol="ETHUSDT",
        stop_loss=None,
        take_profit=None,
    ))
    # TVSignal may generate its own key; insert a paper exit that must not appear.
    paper = _sig(strategy="QMIE-Paper", event=EventType.EXIT, symbol="BTCUSDT")
    await db.insert_signal(paper)

    def loader(symbol, timeframe, after):
        assert timeframe == "1h"
        if symbol == "ETHUSDT":
            return _bars([101, 102], [99, 98])
        return _bars([101, 112], [99, 96])

    report = await walk_trade_log(db, load_bars=loader)
    ids = {row["signal_id"] for row in report["rows"]}
    assert buy in ids
    assert bare in ids
    assert report["summary"]["signals"] == 2
    by_id = {row["signal_id"]: row for row in report["rows"]}
    assert by_id[buy]["status"] == "WIN"
    assert by_id[bare]["status"] == "NO_LEVELS"
    assert report["summary"]["expectancy_r"] == pytest.approx(2.0)
    assert report["places_orders"] is False

    again = await walk_trade_log(db, load_bars=lambda *_a, **_k: _bars([101, 90], [99, 80]))
    assert {row["signal_id"]: row["status"] for row in again["rows"]}[buy] == "WIN"
