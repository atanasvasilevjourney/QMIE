"""Map exhaustion-zone setups to dispatcher signals. Never an order."""
from __future__ import annotations

from models import AssetClass, EventType, Side, TVSignal

from bw_exh.signals import BwSetup


def setup_to_tvsignal(setup: BwSetup) -> TVSignal:
    tf = setup.timeframe.lower()
    if setup.mode == "breakout":
        strategy = f"QMIE-BwBreakout-{tf}"
        setup_type = "bw_breakout"
    else:
        strategy = f"QMIE-BwExhMR-{tf}"
        setup_type = "bw_mr"
    bar_ms = int(setup.bar_ts.value // 1_000_000)
    f = setup.features
    score = f.get("zone_score")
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
        score=float(score) if score is not None else None,
        grade=None,
        trend="bullish" if setup.side is Side.BUY else "bearish",
        atr=f.get("atr"),
        timestamp=setup.bar_ts.isoformat(),
        bar_time=bar_ms,
        reason=setup.reason,
        setup_type=setup_type,
        action="buy" if setup.side is Side.BUY else "sell",
    )
