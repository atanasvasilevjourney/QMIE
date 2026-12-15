"""Map channel setups to TVSignal for dispatcher + notifiers."""
from __future__ import annotations

from models import AssetClass, EventType, Grade, Side, TVSignal

from channel.signals import ChannelSetup


def setup_to_tvsignal(setup: ChannelSetup) -> TVSignal:
    tf = setup.timeframe.lower()
    if setup.mode == "rgd":
        mode_label = "RGD"
        setup_type = "channel_rgd"
    elif setup.mode == "breakout":
        mode_label = "Breakout"
        setup_type = "channel_breakout"
    else:
        mode_label = "MR"
        setup_type = "channel_mr"
    strategy = f"QMIE-Channel{mode_label}-{tf}"
    bar_ms = int(setup.bar_ts.value // 1_000_000)
    f = setup.features
    return TVSignal(
        strategy=strategy,
        event=EventType.ENTRY,
        symbol=setup.symbol,
        asset_class=AssetClass.CRYPTO,
        timeframe=tf,
        side=setup.side,
        signal_price=setup.signal_price,
        stop_loss=setup.stop_loss,
        take_profit=setup.take_profit,
        score=85.0,
        grade=Grade.A,
        trend="bullish" if setup.side is Side.BUY else "bearish",
        adx=f.get("adx"),
        atr=f.get("atr"),
        timestamp=setup.bar_ts.isoformat(),
        bar_time=bar_ms,
        reason=setup.reason,
        setup_type=setup_type,
        action="buy" if setup.side is Side.BUY else "sell",
        dist_atr=f.get("dist_atr"),
    )