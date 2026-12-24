"""Symbol scan on OHLCV for channel setups (closed last bar)."""
from __future__ import annotations

from typing import Optional

import pandas as pd

from channel.config import ChannelConfig
from channel.features import build_feature_frame, closed_slice
from channel.signals import ChannelMode, ChannelSetup, pick_setup


def scan_symbol(
    symbol: str,
    timeframe: str,
    df: pd.DataFrame,
    *,
    cfg: ChannelConfig,
    modes: tuple[str, ...],
    drop_forming: bool = True,
    now: pd.Timestamp | None = None,
) -> Optional[ChannelSetup]:
    work = closed_slice(
        df, drop_forming=drop_forming, timeframe=timeframe, now=now,
    )
    if len(work) < cfg.min_bars:
        return None
    norm_modes: tuple[ChannelMode, ...] = tuple(
        m for m in modes if m in ("breakout", "mean_reversion")
    )
    if not norm_modes:
        return None
    feats = build_feature_frame(work, cfg)
    i = len(feats) - 1
    if i < 1:
        return None
    return pick_setup(symbol, timeframe.lower(), feats, i, cfg, norm_modes)


def setup_to_row(setup: ChannelSetup, *, alert: bool) -> dict:
    f = setup.features
    return {
        "symbol": setup.symbol,
        "timeframe": setup.timeframe,
        "mode": setup.mode,
        "side": setup.side.value,
        "signal_price": setup.signal_price,
        "stop_loss": setup.stop_loss,
        "take_profit": setup.take_profit,
        "reason": setup.reason,
        "bar_time": setup.bar_ts.isoformat(),
        "alert": alert,
        "don_hi": f.get("don_hi"),
        "don_lo": f.get("don_lo"),
        "ema": f.get("ema"),
        "dist_atr": f.get("dist_atr"),
        "adx": f.get("adx"),
    }