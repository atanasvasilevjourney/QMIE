import numpy as np
import pandas as pd

from channel.config import ChannelConfig
from iskrel_liq.structure import liquidity_swing_high_target


def test_structure_targets_prior_high_without_new_low():
    n = 120
    idx = pd.date_range("2024-01-01", periods=n, freq="15min", tz="UTC")
    close = np.full(n, 42.5)
    high = close + 0.1
    low = close - 0.1
    df = pd.DataFrame(
        {"open": close, "high": high, "low": low, "close": close, "volume": 1.0},
        index=idx,
    )
    # prior swing high ~44
    hi_i = 40
    df.iloc[hi_i, df.columns.get_loc("high")] = 44.2
    df.iloc[hi_i, df.columns.get_loc("close")] = 43.8
    # higher low after high (no new LL vs low before high)
    lo_before = 35
    df.iloc[lo_before, df.columns.get_loc("low")] = 41.0
    lo_after = 55
    df.iloc[lo_after, df.columns.get_loc("low")] = 42.0
    for j in (lo_before - 1, lo_before + 1, lo_after - 1, lo_after + 1, hi_i - 1, hi_i + 1):
        df.iloc[j, df.columns.get_loc("low")] = df.iloc[j]["close"] - 0.05

    tgt = liquidity_swing_high_target(df, n - 1, entry=43.0, atr_now=0.5, lookback=96, pivot_left=2, pivot_right=2)
    assert tgt is not None
    assert tgt >= 44.0


def test_channel_liq_scan_smoke():
    from iskrel_liq.channel_breakout import scan_channel_liq_setup

    cfg = ChannelConfig()
    n = 200
    idx = pd.date_range("2024-01-01", periods=n, freq="15min", tz="UTC")
    rng = np.random.default_rng(0)
    close = 42.5 + np.cumsum(rng.normal(0, 0.02, n))
    df = pd.DataFrame(
        {
            "open": close,
            "high": close + 0.05,
            "low": close - 0.05,
            "close": close,
            "volume": 1.0,
        },
        index=idx,
    )
    df.iloc[-1, df.columns.get_loc("close")] = df["high"].iloc[-2] + 0.5
    df.iloc[-1, df.columns.get_loc("high")] = df["close"].iloc[-1] + 0.1
    extra = df.iloc[[-1]].copy()
    extra.index = [df.index[-1] + pd.Timedelta("15min")]
    df = pd.concat([df, extra])
    # may or may not fire depending on donchian; call must not raise
    scan_channel_liq_setup(
        df,
        symbol="LTCUSDT",
        timeframe="15m",
        cfg=cfg,
        require_compression=False,
    )