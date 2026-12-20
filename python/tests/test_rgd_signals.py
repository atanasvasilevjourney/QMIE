"""Tests for Regime-Gated Donchian (RGD) channel mode."""
from __future__ import annotations

import numpy as np
import pandas as pd

from channel.config import ChannelConfig, RgdConfig
from channel.rgd import build_rgd_frame, eval_rgd
from models import Side


def _synthetic_uptrend(n: int = 200) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=n, freq="4h", tz="UTC")
    base = np.linspace(100.0, 130.0, n)
    noise = np.random.default_rng(42).normal(0, 0.15, n)
    close = base + noise
    high = close + 0.5
    low = close - 0.5
    open_ = np.r_[close[0], close[:-1]]
    vol = np.full(n, 1000.0)
    vol[-1] = 5000.0
    close[-1] = high[-1] + 2.0
    return pd.DataFrame(
        {"open": open_, "high": high, "low": low, "close": close, "volume": vol},
        index=idx,
    )


def test_build_rgd_frame_has_entry_columns():
    df = _synthetic_uptrend()
    cfg = RgdConfig(use_tension=False, use_corr=False, use_vol=False, er_min=0.0)
    out = build_rgd_frame(df, "4h", cfg)
    assert not out.empty
    for col in ("long_brk", "short_brk", "def_l", "ent_up", "er"):
        assert col in out.columns


def test_eval_rgd_long_breakout_reason():
    df = _synthetic_uptrend()
    ch = ChannelConfig(rgd=RgdConfig(use_tension=False, use_corr=False, use_vol=False, er_min=0.0))
    frame = build_rgd_frame(df, "4h", ch.rgd)
    hits = np.where(frame["long_brk"])[0]
    if len(hits) == 0:
        # Filters may suppress on synthetic data; inject one bar.
        i = len(frame) - 1
        frame.iloc[i, frame.columns.get_loc("long_brk")] = True
    else:
        i = int(hits[-1])
    setup = eval_rgd("BTCUSDT", "4h", frame, i, ch)
    assert setup is not None
    assert setup.mode == "rgd"
    assert setup.side is Side.BUY
    assert setup.reason.startswith("rgd_")
    assert setup.stop_loss < setup.signal_price < setup.take_profit