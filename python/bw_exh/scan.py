"""Closed-bar scan for the exhaustion-zone book."""
from __future__ import annotations

import pandas as pd

from bw_exh.config import BwConfig
from bw_exh.signals import BwSetup, scan_frame
from channel.features import closed_slice


def scan_symbol(
    symbol: str,
    timeframe: str,
    df: pd.DataFrame,
    *,
    cfg: BwConfig,
    drop_forming: bool = True,
) -> list[BwSetup]:
    work = closed_slice(df, drop_forming=drop_forming)
    if len(work) < cfg.min_bars:
        return []
    return scan_frame(symbol, timeframe.lower(), work, cfg)


def setup_to_row(setup: BwSetup, *, alert: bool) -> dict:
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
        "zone_grade": f.get("zone_grade"),
        "zone_score": f.get("zone_score"),
        "zscore": f.get("zscore"),
        "rr": f.get("rr"),
        "target": f.get("target"),
        "don_hi": f.get("don_hi"),
        "don_lo": f.get("don_lo"),
        "ema": f.get("ema"),
        "atr": f.get("atr"),
        "places_orders": False,
    }
