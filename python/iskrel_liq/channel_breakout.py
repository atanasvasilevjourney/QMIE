"""Channel breakout + structure liquidity target (e.g. LTC M15 range → prior high)."""
from __future__ import annotations

from typing import Optional

import pandas as pd

from channel.config import ChannelConfig
from channel.features import build_feature_frame, closed_slice
from channel.signals import eval_breakout
from iskrel_liq.scan import LiqSetup
from iskrel_liq.structure import liquidity_swing_high_target, liquidity_swing_low_target
from scanner.indicators import atr as atr_series


def scan_channel_liq_setup(
    df: pd.DataFrame,
    *,
    symbol: str,
    timeframe: str,
    cfg: ChannelConfig,
    min_tp_rr: float = 1.0,
    structure_lookback: int = 96,
    require_compression: bool = True,
    max_width_atr: float = 2.5,
) -> Optional[LiqSetup]:
    work = closed_slice(df, drop_forming=True, timeframe=timeframe)
    cfg_use = cfg.model_copy(deep=True)
    if require_compression:
        cfg_use.breakout.require_compression = True
        cfg_use.breakout.max_width_atr = max_width_atr
    if len(work) < cfg_use.min_bars:
        return None
    feats = build_feature_frame(work, cfg_use)
    i = len(feats) - 1
    if i < 1:
        return None
    ch = eval_breakout(symbol, timeframe.lower(), feats, i, cfg_use)
    if ch is None or ch.mode != "breakout":
        return None

    atr_s = atr_series(work, 14)
    atr_now = float(atr_s.iloc[i])
    if atr_now <= 0:
        return None

    side = "BUY" if ch.side.value == "buy" else "SELL"
    price = float(ch.signal_price)
    if side == "BUY":
        liq_tp = liquidity_swing_high_target(
            work, i, price, atr_now, lookback=structure_lookback
        )
    else:
        liq_tp = liquidity_swing_low_target(work, i, price, atr_now, lookback=structure_lookback)

    if liq_tp is None:
        return None
    sl = float(ch.stop_loss)
    risk = abs(price - sl)
    if risk <= 0:
        return None
    reward = abs(liq_tp - price)
    rr = reward / risk
    if rr < min_tp_rr:
        return None
    if side == "BUY" and liq_tp <= price:
        return None
    if side == "SELL" and liq_tp >= price:
        return None

    reason = (
        f"Channel breakout · structure HL/LH intact · liquidity target @ {liq_tp:.4g} · "
        f"manual entry only"
    )
    return LiqSetup(
        symbol=symbol,
        timeframe=timeframe.lower(),
        side=side,
        pool_kind="channel_breakout_liq",
        pool_level=round(liq_tp, 8),
        pool_touches=1,
        signal_price=price,
        stop_loss=sl,
        take_profit=round(liq_tp, 8),
        bar_ts=ch.bar_ts,
        sweep_low=float(work.iloc[i]["low"]),
        sweep_high=float(work.iloc[i]["high"]),
        tema_grade=None,
        tema_score=None,
        reason=reason,
    )