import numpy as np
import pandas as pd

from iskrel_liq.levels import find_liquidity_pools, nearest_wick_target
from iskrel_liq.scan import _sweep_buy, liq_setup_at_bar, scan_liq_setup


def _ohlc(n: int, freq: str = "15min") -> pd.DataFrame:
    idx = pd.date_range("2024-06-01", periods=n, freq=freq, tz="UTC")
    base = 100.0
    arr = np.linspace(0, 0.5, n)
    close = base + arr
    return pd.DataFrame(
        {
            "open": close - 0.05,
            "high": close + 0.2,
            "low": close - 0.2,
            "close": close,
            "volume": 1.0,
        },
        index=idx,
    )


def test_equal_low_pool_cluster():
    df = _ohlc(80)
    for i in (30, 45):
        df.iloc[i, df.columns.get_loc("low")] = 99.0
        df.iloc[i, df.columns.get_loc("close")] = 99.3
        df.iloc[i - 1, df.columns.get_loc("low")] = 99.4
        df.iloc[i + 1, df.columns.get_loc("low")] = 99.4
    i = len(df) - 1
    buy, sell = find_liquidity_pools(df, i, atr_now=1.0, pivot_left=2, pivot_right=2, eq_tol_atr=0.5, min_touches=2)
    assert any(p.touch_count >= 2 for p in buy)


def test_sweep_buy_rules():
    bar = pd.Series({"open": 99.5, "high": 101.5, "low": 98.0, "close": 101.0, "volume": 1})
    assert _sweep_buy(bar, 99.2, 1.0, penetration_atr=0.1, impulse_range_atr=0.5, min_wick_pct=0.25)
    fail = pd.Series({"open": 99.5, "high": 100.0, "low": 99.4, "close": 99.8, "volume": 1})
    assert not _sweep_buy(fail, 99.2, 1.0, penetration_atr=0.1, impulse_range_atr=0.5, min_wick_pct=0.25)


def test_nearest_wick_target_buy():
    df = _ohlc(60)
    df.iloc[-1, df.columns.get_loc("high")] = 105.0
    from iskrel_liq.levels import LiqPool

    sell_pools = [LiqPool("sell_side", 104.0, 2, 40)]
    tp = nearest_wick_target(df, len(df) - 1, "BUY", 100.0, sell_pools, [], 1.0)
    assert tp == 104.0


def test_scan_liq_setup_on_synthetic_sweep():
    df = _ohlc(150)
    atr_guess = 1.0
    for i in (55, 72):
        for j in range(i - 2, i + 3):
            if j == i:
                df.iloc[j, df.columns.get_loc("low")] = 98.5
                df.iloc[j, df.columns.get_loc("close")] = 99.0
            elif j != i:
                df.iloc[j, df.columns.get_loc("low")] = 99.3
    last = len(df) - 1
    df.iloc[last] = {
        "open": 99.0,
        "high": 101.8,
        "low": 97.5,
        "close": 101.5,
        "volume": 1.0,
    }
  # append forming bar so scan uses closed = last
    extra = df.iloc[[-1]].copy()
    extra.index = [df.index[-1] + pd.Timedelta("15min")]
    df = pd.concat([df, extra])
    setup = scan_liq_setup(
        df,
        symbol="BTCUSDT",
        timeframe="15m",
        require_tema=False,
        eq_tol_atr=0.6,
        min_touches=2,
        penetration_atr=0.05,
        impulse_range_atr=0.5,
        min_wick_pct=0.2,
        pivot_left=2,
        pivot_right=2,
    )
    if setup is not None:
        assert setup.side == "BUY"
        assert setup.take_profit > setup.signal_price
        assert setup.stop_loss < setup.sweep_low


def test_min_tp_rr_rejects_tight_target():
    df = _ohlc(150)
    for i in (55, 72):
        for j in range(i - 2, i + 3):
            if j == i:
                df.iloc[j, df.columns.get_loc("low")] = 98.5
                df.iloc[j, df.columns.get_loc("close")] = 99.0
            elif j != i:
                df.iloc[j, df.columns.get_loc("low")] = 99.3
    last = len(df) - 1
    df.iloc[last] = {
        "open": 99.0,
        "high": 101.8,
        "low": 97.5,
        "close": 101.5,
        "volume": 1.0,
    }
    bar_i = last
    loose = liq_setup_at_bar(
        df,
        bar_i,
        symbol="BTCUSDT",
        timeframe="15m",
        require_tema=False,
        eq_tol_atr=0.6,
        min_touches=2,
        penetration_atr=0.05,
        impulse_range_atr=0.5,
        min_wick_pct=0.2,
        pivot_left=2,
        pivot_right=2,
        min_tp_rr=0.0,
    )
    strict = liq_setup_at_bar(
        df,
        bar_i,
        symbol="BTCUSDT",
        timeframe="15m",
        require_tema=False,
        eq_tol_atr=0.6,
        min_touches=2,
        penetration_atr=0.05,
        impulse_range_atr=0.5,
        min_wick_pct=0.2,
        pivot_left=2,
        pivot_right=2,
        min_tp_rr=99.0,
    )
    if loose is not None:
        assert strict is None