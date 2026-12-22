"""Channel strategies — Donchian + ATR breakout & mean reversion."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from channel.alert import setup_to_tvsignal
from channel.config import BreakoutConfig, ChannelConfig, GatesConfig, load_channel_config
from channel.scan import scan_symbol
from channel.signals import eval_breakout, eval_mean_reversion
from channel.features import build_feature_frame
from models import Side


@pytest.fixture
def cfg() -> ChannelConfig:
    return ChannelConfig()


def _ohlcv(n: int, close: np.ndarray) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=n, freq="4h", tz="UTC")
    c = close.astype(float)
    h = c + 0.5
    lo = c - 0.5
    o = np.roll(c, 1)
    o[0] = c[0]
    return pd.DataFrame(
        {"open": o, "high": h, "low": lo, "close": c, "volume": np.full(n, 1e6)},
        index=idx,
    )


def test_config_yaml_loads():
    from pathlib import Path

    p = Path(__file__).resolve().parents[1] / "configs" / "channel_v1.yaml"
    loaded = load_channel_config(p)
    assert loaded.features.donchian_len == 20


def test_closed_slice_keeps_already_closed_last_bar():
    """Live fetch_klines already drops the forming candle.

    Blindly dropping the last row again evaluates the previous bar and
    delays 15m Discord alerts by a full cycle (MRNAUSDT 2026-12-22).
    """
    from channel.features import closed_slice

    idx = pd.date_range("2024-01-01", periods=5, freq="15min", tz="UTC")
    df = pd.DataFrame(
        {"open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0},
        index=idx,
    )
    # Last bar opened 00:00? date_range 5 bars: 00:00, 00:15, 00:30, 00:45, 01:00
    # After 01:15 that last bar is closed.
    now = pd.Timestamp("2024-01-01 01:15:05", tz="UTC")
    kept = closed_slice(df, drop_forming=True, timeframe="15m", now=now)
    assert len(kept) == 5
    assert kept.index[-1] == idx[-1]


def test_closed_slice_drops_still_forming_last_bar():
    from channel.features import closed_slice

    idx = pd.date_range("2024-01-01", periods=5, freq="15min", tz="UTC")
    df = pd.DataFrame(
        {"open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0},
        index=idx,
    )
    now = pd.Timestamp("2024-01-01 01:07:00", tz="UTC")  # 01:00 bar still open
    kept = closed_slice(df, drop_forming=True, timeframe="15m", now=now)
    assert len(kept) == 4
    assert kept.index[-1] == idx[-2]


def test_scan_uses_last_closed_bar_from_exchange_feed(cfg: ChannelConfig):
    """Scheduler passes fetch_klines output (already closed-only)."""
    n = 80
    base = np.full(n, 100.0)
    base[-1] = 115.0
    base[-2] = 100.5
    df = _ohlcv(n, base)
    now = df.index[-1] + pd.Timedelta(hours=4, seconds=5)
    setup = scan_symbol(
        "BTCUSDT",
        "4h",
        df,
        cfg=cfg,
        modes=("breakout",),
        drop_forming=True,
        now=now,
    )
    assert setup is not None
    assert setup.bar_ts == df.index[-1]
    assert setup.side is Side.BUY


def test_breakout_up_on_close_above_donchian(cfg: ChannelConfig):
    n = 80
    base = np.full(n, 100.0)
    base[-1] = 115.0
    base[-2] = 100.5
    df = _ohlcv(n, base)
    setup = scan_symbol(
        "BTCUSDT",
        "4h",
        df,
        cfg=cfg,
        modes=("breakout",),
        drop_forming=False,
    )
    assert setup is not None
    assert setup.mode == "breakout"
    assert setup.side is Side.BUY
    assert "channel_breakout_up" in setup.reason


def test_mean_reversion_long_after_stretch():
    cfg = ChannelConfig(gates=GatesConfig(max_atr_pct=12.0))
    n = 80
    base = np.full(n, 100.0)
    for i in range(55, 75):
        base[i] = 100.0 - (i - 54) * 1.2
    base[-2] = 72.0
    base[-1] = 91.5
    df = _ohlcv(n, base)
    feats = build_feature_frame(df, cfg)
    i = len(feats) - 1
    prev_dist = float(feats.iloc[i - 1]["dist_atr"])
    assert prev_dist <= -cfg.mean_reversion.stretch_atr
    setup = eval_mean_reversion("ETHUSDT", "1h", feats, i, cfg)
    assert setup is not None
    assert setup.side is Side.BUY
    assert setup.mode == "mean_reversion"


def test_breakout_prefers_over_mr_when_both(cfg: ChannelConfig):
    n = 80
    base = np.full(n, 100.0)
    base[-3] = 88.0
    base[-2] = 100.0
    base[-1] = 120.0
    df = _ohlcv(n, base)
    setup = scan_symbol(
        "SOLUSDT",
        "4h",
        df,
        cfg=cfg,
        modes=("breakout", "mean_reversion"),
        drop_forming=False,
    )
    assert setup is not None
    assert setup.mode == "breakout"


def test_tvsignal_strategy_tag():
    n = 80
    base = np.full(n, 100.0)
    base[-1] = 115.0
    df = _ohlcv(n, base)
    cfg = ChannelConfig()
    setup = scan_symbol("XRPUSDT", "15m", df, cfg=cfg, modes=("breakout",), drop_forming=False)
    assert setup is not None
    sig = setup_to_tvsignal(setup)
    assert sig.strategy == "QMIE-ChannelBreakout-15m"
    assert sig.setup_type == "channel_breakout"
    assert sig.stop_loss is not None
    assert sig.take_profit is not None


def test_cross_only_blocks_repeat_outside_bar():
    cfg = ChannelConfig(breakout=BreakoutConfig(cross_only=True, ma_filter=False))
    n = 80
    base = np.full(n, 100.0)
    base[-3] = 100.0
    base[-2] = 115.0
    base[-1] = 116.0
    df = _ohlcv(n, base)
    feats = build_feature_frame(df, cfg)
    i = len(feats) - 1
    assert eval_breakout("BTCUSDT", "4h", feats, i - 1, cfg) is not None
    assert eval_breakout("BTCUSDT", "4h", feats, i, cfg) is None


def test_ma_filter_blocks_long_below_ema(cfg: ChannelConfig):
    n = 80
    base = np.linspace(120, 80, n)
    base[-1] = 85.0
    df = _ohlcv(n, base)
    feats = build_feature_frame(df, cfg)
    assert eval_breakout("BTCUSDT", "4h", feats, len(feats) - 1, cfg) is None