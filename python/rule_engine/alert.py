"""Map rule hits to TVSignal for Discord/Telegram + SQLite signals audit."""
from __future__ import annotations

from models import AssetClass, EventType, Grade, Side, TVSignal
from rule_engine.models import RuleSignal


def rule_to_tvsignal(sig: RuleSignal) -> TVSignal:
    side = Side.BUY if sig.side == "BUY" else Side.SELL
    return TVSignal(
        strategy=f"RULE-{sig.rule_id}",
        event=EventType.ENTRY,
        symbol=sig.symbol,
        asset_class=AssetClass.CRYPTO,
        timeframe=sig.timeframe,
        side=side,
        signal_price=sig.signal_price,
        stop_loss=sig.stop_loss,
        take_profit=sig.take_profit,
        grade=Grade.A,
        score=80.0,
        reason=f"rule_engine:{sig.rule_id}",
        bar_time=sig.bar_close_ts,
    )