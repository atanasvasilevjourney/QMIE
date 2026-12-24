"""Exhaustion-zone book: episode zones, MR short, Donchian breakout long."""
from __future__ import annotations

import math

import pandas as pd

from bw_exh.config import BwConfig
from bw_exh.scan import scan_symbol
from bw_exh.signals import scan_frame
from bw_exh.zones import run_zones
from models import Side


def _frame(
    n: int,
    *,
    close: float | list[float] = 100.0,
    high: float | list[float] | None = None,
    low: float | list[float] | None = None,
    open_: float | list[float] | None = None,
    volume: float | list[float] = 100.0,
) -> pd.DataFrame:
    idx = pd.date_range("2024-06-01", periods=n, freq="15min", tz="UTC")

    def col(value, fallback):
        if value is None:
            value = fallback
        if isinstance(value, list):
            return value
        return [value] * n

    c = col(close, 100.0)
    return pd.DataFrame(
        {
            "open": col(open_, c),
            "high": col(high, [v + 0.4 for v in c]),
            "low": col(low, [v - 0.4 for v in c]),
            "close": c,
            "volume": col(volume, 100.0),
        },
        index=idx,
    )


def _flat_rsi(n: int, value: float = 50.0) -> pd.Series:
    return pd.Series([value] * n)


def _unit_atr(n: int) -> pd.Series:
    return pd.Series([1.0] * n)


def _vol_ma(n: int, value: float = 100.0) -> pd.Series:
    return pd.Series([value] * n)


def _episode_frame() -> tuple[pd.DataFrame, pd.Series]:
    """Bull washout, then a high episode, then a first touch of that high."""
    n = 40
    close = [100.0] * n
    open_ = [100.0] * n
    high = [100.4] * n
    low = [99.6] * n
    volume = [100.0] * n
    # Low episode extreme on bar 3, ends bar 4.
    open_[3], close[3], high[3], low[3], volume[3] = 92.0, 91.5, 92.2, 90.0, 400.0
    # High episode extreme on bar 10, ends bar 11.
    open_[10], close[10], high[10], low[10], volume[10] = 100.0, 100.3, 103.0, 99.8, 500.0
    close[39] = 101.5
    open_[39] = 100.2
    high[39] = 101.7
    low[39] = 100.1
    rsi = [50.0] * n
    rsi[1], rsi[2], rsi[3] = 28.0, 18.0, 22.0
    rsi[8], rsi[9], rsi[10] = 75.0, 88.0, 84.0
    df = _frame(n, close=close, high=high, low=low, open_=open_, volume=volume)
    return df, pd.Series(rsi, index=df.index)


def test_high_episode_scores_wick_zone_and_first_touch():
    df, rsi = _episode_frame()
    n = len(df)
    book = run_zones(df, BwConfig(), rsi=rsi, atr_s=_unit_atr(n), vol_ma=_vol_ma(n))
    highs = [z for z in book.zones if not z.bullish]
    lows = [z for z in book.zones if z.bullish]
    assert len(highs) == 1
    assert len(lows) == 1
    zone = highs[0]
    assert zone.top == 103.0
    assert zone.bottom == 100.3
    assert zone.depth == 2
    assert zone.volume_pt == 1
    assert zone.fade == 1
    assert zone.wick == 1
    assert zone.divergence == 0
    assert zone.score == 5
    assert zone.grade == "A"
    assert zone.touched and zone.first_touch_bar == n - 1
    assert zone in book.last_touches
    assert lows[0].bottom == 90.0
    assert lows[0].top == 91.5


def test_mr_short_stops_at_zone_top_and_targets_exhaustion_low():
    df, rsi = _episode_frame()
    n = len(df)
    setups = scan_frame(
        "LTCUSDT", "15m", df, BwConfig(ema_len=5),
        rsi=rsi, atr_s=_unit_atr(n), vol_ma=_vol_ma(n),
    )
    shorts = [s for s in setups if s.mode == "mean_reversion" and s.side is Side.SELL]
    assert len(shorts) == 1
    short = shorts[0]
    assert short.signal_price == 101.5
    assert short.stop_loss == 103.0
    assert short.take_profit == 91.5
    assert "bw_mr_short" in short.reason
    assert "target=exh_low" in short.reason
    rr = (short.signal_price - short.take_profit) / (short.stop_loss - short.signal_price)
    assert rr > 1.8


def test_mr_short_does_not_refire_after_first_touch():
    df, rsi = _episode_frame()
    n = len(df)
    # One more bar still inside the zone. Touch already happened on the prior bar.
    extra = df.iloc[[-1]].copy()
    extra.index = [df.index[-1] + pd.Timedelta(minutes=15)]
    extra.iloc[0, extra.columns.get_loc("close")] = 101.2
    grown = pd.concat([df, extra])
    rsi2 = pd.concat([rsi, pd.Series([55.0], index=extra.index)])
    atr = pd.concat([_unit_atr(n), pd.Series([1.0], index=extra.index)])
    vol = pd.concat([_vol_ma(n), pd.Series([100.0], index=extra.index)])
    setups = scan_frame(
        "LTCUSDT", "15m", grown, BwConfig(ema_len=5), rsi=rsi2, atr_s=atr, vol_ma=vol,
    )
    assert [s for s in setups if s.mode == "mean_reversion"] == []


def test_oversized_wick_is_rejected():
    n = 12
    close = [100.0] * n
    high = [100.4] * n
    low = [99.6] * n
    open_ = [100.0] * n
    high[5] = 110.0
    rsi = [50.0] * n
    rsi[4], rsi[5] = 85.0, 82.0
    df = _frame(n, close=close, high=high, low=low, open_=open_)
    book = run_zones(
        df, BwConfig(), rsi=pd.Series(rsi), atr_s=_unit_atr(n), vol_ma=_vol_ma(n),
    )
    assert book.guard_rejects == 1
    assert book.zones == []


def test_thin_wick_is_padded_to_min_atr():
    n = 12
    close = [100.0] * n
    high = [100.05] * n
    low = [99.95] * n
    open_ = [100.0] * n
    open_[5], close[5], high[5], low[5] = 100.0, 100.02, 100.08, 99.98
    rsi = [50.0] * n
    rsi[4], rsi[5] = 86.0, 81.0
    df = _frame(n, close=close, high=high, low=low, open_=open_)
    book = run_zones(
        df, BwConfig(), rsi=pd.Series(rsi), atr_s=_unit_atr(n), vol_ma=_vol_ma(n),
    )
    assert len(book.zones) == 1
    zone = book.zones[0]
    assert math.isclose(zone.top - zone.bottom, 0.25)


def test_close_beyond_top_breaks_zone():
    df, rsi = _episode_frame()
    n = len(df)
    df = df.copy()
    df.iloc[-1, df.columns.get_loc("close")] = 104.0
    book = run_zones(df, BwConfig(), rsi=rsi, atr_s=_unit_atr(n), vol_ma=_vol_ma(n))
    zone = next(z for z in book.zones if not z.bullish)
    assert zone.resolved == "broken"
    assert zone not in book.active
    assert book.last_touches == []


def test_second_high_episode_scores_divergence():
    n = 30
    close = [100.0] * n
    high = [100.4] * n
    low = [99.6] * n
    open_ = [100.0] * n
    volume = [100.0] * n
    # First episode, milder high, hotter RSI.
    high[5], volume[5] = 101.0, 50.0
    open_[5], close[5] = 100.2, 100.4
    # Second episode, higher high, cooler RSI peak, climax volume, wick.
    high[12], volume[12] = 103.0, 400.0
    open_[12], close[12] = 100.0, 100.2
    rsi = [50.0] * n
    rsi[4], rsi[5] = 92.0, 90.0
    rsi[10], rsi[11], rsi[12], rsi[13] = 76.0, 84.0, 80.0, 55.0
    df = _frame(n, close=close, high=high, low=low, open_=open_, volume=volume)
    book = run_zones(
        df, BwConfig(), rsi=pd.Series(rsi), atr_s=_unit_atr(n), vol_ma=_vol_ma(n),
    )
    highs = [z for z in book.zones if not z.bullish]
    assert len(highs) == 2
    assert highs[1].divergence == 1
    assert highs[1].extreme == 103.0
    assert highs[1].score >= highs[0].score


def test_breakout_long_crosses_donchian_above_ema():
    n = 230
    close = [80.0 + i * 0.05 for i in range(n)]
    high = [v + 0.15 for v in close]
    low = [v - 0.15 for v in close]
    open_ = close[:]
    # Previous bar stays inside its Donchian high; last bar closes through it.
    high[-2] = close[-2] + 0.15
    close[-1] = high[-2] + 0.45
    high[-1] = close[-1] + 0.05
    low[-1] = close[-2]
    df = _frame(n, close=close, high=high, low=low, open_=open_)
    rsi = _flat_rsi(n, 55.0)
    setups = scan_frame("LTCUSDT", "15m", df, BwConfig(), rsi=rsi)
    longs = [s for s in setups if s.mode == "breakout" and s.side is Side.BUY]
    assert len(longs) == 1
    assert longs[0].signal_price == close[-1]
    assert longs[0].stop_loss < longs[0].signal_price < longs[0].take_profit
    assert "bw_breakout_long" in longs[0].reason


def test_breakout_long_blocked_inside_exhaustion_high():
    df, rsi = _episode_frame()
    n = len(df)
    # Force a Donchian cross on the touch bar while price sits in the wick zone.
    # Prior window highs are 100.4 except the extreme 103, so widen history
    # enough that the prior Donchian high is the calm 100.4 and last close is above it
    # but still inside [100.3, 103].
    df = df.copy()
    df.iloc[-2, df.columns.get_loc("high")] = 100.4
    df.iloc[-1, df.columns.get_loc("close")] = 101.5
    setups = scan_frame(
        "LTCUSDT", "15m", df, BwConfig(ema_len=5, donchian_len=5),
        rsi=rsi, atr_s=_unit_atr(n), vol_ma=_vol_ma(n),
    )
    assert [s for s in setups if s.mode == "breakout"] == []
    assert any(s.mode == "mean_reversion" and s.side is Side.SELL for s in setups)


def test_scan_symbol_drops_the_forming_bar():
    df, rsi = _episode_frame()
    n = len(df)
    cfg = BwConfig(ema_len=5)
    armed = scan_frame(
        "LTCUSDT", "15m", df, cfg, rsi=rsi, atr_s=_unit_atr(n), vol_ma=_vol_ma(n),
    )
    assert any(s.mode == "mean_reversion" for s in armed)
    # The touch is the last closed bar. A still-forming row after it must not
    # become the signal bar, and dropping that forming row keeps the touch.
    forming = df.iloc[[-1]].copy()
    forming.index = [df.index[-1] + pd.Timedelta(minutes=15)]
    forming.iloc[0, forming.columns.get_loc("close")] = 90.0
    grown = pd.concat([df, forming])
    found = scan_symbol("LTCUSDT", "15m", grown, cfg=cfg)
    # Real RSI on this hand-built path is not the injected episode, so the
    # assertion is the closed-bar cut: the dumped forming close is absent.
    assert all(s.signal_price != 90.0 for s in found)


def test_zone_grade_is_not_a_tema_leader():
    from screens import build_screens

    rows = build_screens(
        signals=[{
            "id": 9,
            "strategy": "QMIE-BwBreakout-15m",
            "event": "entry",
            "symbol": "LTCUSDT",
            "side": "BUY",
            "grade": "A",
            "score": 5,
            "signal_price": 44.0,
            "timeframe": "15m",
            "raw": '{"setup_type":"bw_breakout","reason":"bw_breakout_long"}',
        }],
        view="all",
    )
    symbols = [r["symbol"] for r in rows["rows"]]
    assert "LTCUSDT" not in symbols
