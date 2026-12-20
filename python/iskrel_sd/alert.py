"""Map Iskrel S/D setups to TVSignal for Discord/Telegram."""
from __future__ import annotations

from models import AssetClass, EventType, Grade, Side, TVSignal

from iskrel_sd.scan import SDSetup


def setup_to_tvsignal(setup: SDSetup) -> TVSignal:
    side = Side.BUY if setup.side == "BUY" else Side.SELL
    grade = Grade.A_PLUS if setup.tema_grade == "A+" else Grade.A
    if setup.tema_grade in ("B", "C"):
        grade = Grade(setup.tema_grade)
    bar_ms = int(setup.bar_ts.value // 1_000_000)
    return TVSignal(
        strategy=f"Iskrel-SD-FTMO-{setup.timeframe}",
        event=EventType.ENTRY,
        symbol=setup.symbol,
        asset_class=AssetClass.CRYPTO,
        timeframe=setup.timeframe,
        side=side,
        signal_price=setup.signal_price,
        stop_loss=setup.stop_loss,
        take_profit=setup.take_profit,
        score=setup.tema_score or 75.0,
        grade=grade,
        trend="bullish" if side is Side.BUY else "bearish",
        timestamp=setup.bar_ts.isoformat(),
        bar_time=bar_ms,
        reason=setup.reason,
        setup_type="iskrel_sd_ftmo",
        action="buy" if side is Side.BUY else "sell",
    )