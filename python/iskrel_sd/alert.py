"""Map Iskrel S/D setups to TVSignal for Discord/Telegram."""
from __future__ import annotations

from models import AssetClass, EventType, Grade, Side, TVSignal

from iskrel_sd.scan import SDSetup


def setup_to_tvsignal(setup: SDSetup) -> TVSignal:
    side = Side.BUY if setup.side == "BUY" else Side.SELL
    grade = Grade.A_PLUS if setup.tema_grade == "A+" else Grade.A
    if setup.tema_grade in ("B", "C"):
        grade = Grade(setup.tema_grade)
    elif setup.lane == "exhaustion":
        grade = Grade.A
    bar_ms = int(setup.bar_ts.value // 1_000_000)
    tf = setup.timeframe
    if setup.lane == "exhaustion":
        strategy = f"Iskrel-SD-Exhaust-{tf}"
        setup_type = "iskrel_sd_exhaust"
        score = setup.tema_score or 80.0
    else:
        strategy = f"Iskrel-SD-FTMO-{tf}"
        setup_type = "iskrel_sd_ftmo"
        score = setup.tema_score or 75.0
    return TVSignal(
        strategy=strategy,
        event=EventType.ENTRY,
        symbol=setup.symbol,
        asset_class=AssetClass.CRYPTO,
        timeframe=setup.timeframe,
        side=side,
        signal_price=setup.signal_price,
        stop_loss=setup.stop_loss,
        take_profit=setup.take_profit,
        score=score,
        grade=grade,
        trend="bullish" if side is Side.BUY else "bearish",
        timestamp=setup.bar_ts.isoformat(),
        bar_time=bar_ms,
        reason=setup.reason,
        setup_type=setup_type,
        action="buy" if side is Side.BUY else "sell",
        adx=setup.adx_value,
        rsi=setup.rsi_value,
    )