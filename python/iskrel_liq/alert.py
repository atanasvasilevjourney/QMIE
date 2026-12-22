"""Discord/Telegram mapping for Iskrel liquidity sweeps."""
from __future__ import annotations

from models import AssetClass, EventType, Grade, Side, TVSignal

from iskrel_liq.scan import LiqSetup


def setup_to_tvsignal(setup: LiqSetup) -> TVSignal:
    side = Side.BUY if setup.side == "BUY" else Side.SELL
    grade = Grade.A_PLUS if setup.tema_grade == "A+" else Grade.A
    if setup.tema_grade in ("B", "C"):
        grade = Grade(setup.tema_grade)
    elif not setup.tema_grade:
        grade = Grade.A
    bar_ms = int(setup.bar_ts.value // 1_000_000)
    tag = "Iskrel-LiqCh" if setup.pool_kind == "channel_breakout_liq" else "Iskrel-Liq"
    return TVSignal(
        strategy=f"{tag}-{setup.timeframe}",
        event=EventType.ENTRY,
        symbol=setup.symbol,
        asset_class=AssetClass.CRYPTO,
        timeframe=setup.timeframe,
        side=side,
        signal_price=setup.signal_price,
        stop_loss=setup.stop_loss,
        take_profit=setup.take_profit,
        score=setup.tema_score or 72.0,
        grade=grade,
        trend="bullish" if side is Side.BUY else "bearish",
        timestamp=setup.bar_ts.isoformat(),
        bar_time=bar_ms,
        reason=setup.reason,
        setup_type="iskrel_liq_sweep",
        action="buy" if side is Side.BUY else "sell",
    )