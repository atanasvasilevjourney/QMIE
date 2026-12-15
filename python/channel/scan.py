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
) -> Optional[ChannelSetup]:
    work = closed_slice(df, drop_forming=drop_forming)
    allowed = ("breakout", "mean_reversion", "rgd")
    norm_modes: tuple[ChannelMode, ...] = tuple(m for m in modes if m in allowed)
    if not norm_modes:
        return None
    if len(work) < cfg.min_bars_for_modes(norm_modes):
        return None
    feats = build_feature_frame(work, cfg)
    rgd_feats = None
    if "rgd" in norm_modes:
        from channel.rgd import build_rgd_frame

        tf = timeframe.lower()
        rgd_feats = build_rgd_frame(work, tf, cfg.rgd)
    i = len(feats) - 1
    if i < 1:
        return None
    return pick_setup(symbol, timeframe.lower(), feats, i, cfg, norm_modes, rgd_feats=rgd_feats)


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