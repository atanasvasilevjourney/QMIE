"""
Discord replies on the original entry alert when a trade closes.

Paper auto-fills and manual journal fills both link to a persisted entry
signal_id. When PAPER_NOTIFY_EXITS is true we reply in-thread (or post a
follow-up if the entry predates message-id capture).
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from db import Database
from models import AssetClass, EventType, Side, TVSignal
from notifiers.base import Notifier
from notifiers.discord import DiscordNotifier

logger = logging.getLogger(__name__)


def _reason_label(exit_reason: Optional[str]) -> str:
    if not exit_reason:
        return "Closed"
    er = exit_reason.lower()
    if er in ("stop_loss", "paper_stop_loss") or "stop" in er:
        return "Stopped out"
    if er in ("take_profit", "paper_take_profit") or "take" in er:
        return "Target hit"
    if er == "manual":
        return "Manual close"
    return str(exit_reason).replace("_", " ").title()


def exit_signal_from_fill(
    entry_sig: dict[str, Any],
    fill: dict[str, Any],
) -> TVSignal:
    side_raw = entry_sig.get("side")
    try:
        side = Side(str(side_raw).upper()) if side_raw else None
    except ValueError:
        side = None
    exit_px = float(fill["exit_price"])
    reason = _reason_label(fill.get("exit_reason"))
    source = (fill.get("source") or "manual").lower()
    return TVSignal(
        strategy="QMIE-TradeUpdate",
        event=EventType.EXIT,
        symbol=str(entry_sig.get("symbol") or ""),
        asset_class=AssetClass.CRYPTO,
        timeframe=entry_sig.get("timeframe"),
        side=side,
        signal_price=exit_px,
        stop_loss=entry_sig.get("stop_loss"),
        take_profit=entry_sig.get("take_profit"),
        score=entry_sig.get("score"),
        reason=reason,
        setup_type="trade_update",
        entry_price=float(fill.get("fill_price") or 0),
        exit_price=exit_px,
        pnl=fill.get("pnl"),
        realized_r=fill.get("realized_r"),
        outcome=fill.get("outcome"),
        fill_source=source,
        entry_signal_id=entry_sig.get("id"),
        fill_id=fill.get("id"),
    )


async def discord_reply_for_closed_fill(
    db: Database,
    notifiers: list[Notifier],
    *,
    fill: dict[str, Any],
) -> None:
    """Reply on the Discord entry alert when we have (or can fall back without) ids."""
    if (fill.get("outcome") or "OPEN") == "OPEN":
        return
    if fill.get("exit_price") is None:
        return
    signal_id = int(fill["signal_id"])
    entry_sig = await db.get_signal(signal_id)
    if entry_sig is None:
        return
    if str(entry_sig.get("event") or "").lower() in ("exit", "close"):
        return

    discord = next(
        (n for n in notifiers if isinstance(n, DiscordNotifier) and n.enabled),
        None,
    )
    if discord is None:
        return

    exit_sig = exit_signal_from_fill(entry_sig, fill)
    msg_id = entry_sig.get("discord_message_id")
    ch_id = entry_sig.get("discord_channel_id")
    try:
        if msg_id:
            await discord.send_reply(str(msg_id), str(ch_id) if ch_id else None, exit_sig)
        else:
            await discord.send_signal(exit_sig, None)
    except Exception:
        logger.exception("Discord trade reply failed (non-fatal)")