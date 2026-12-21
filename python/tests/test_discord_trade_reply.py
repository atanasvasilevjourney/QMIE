"""Discord entry capture + trade-close replies."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from db import Database
from models import AssetClass, EventType, Grade, Side, TVSignal
from notifiers.discord import DiscordNotifier
from trade_notify import discord_reply_for_closed_fill, exit_signal_from_fill


def test_trade_update_embed_title():
    n = DiscordNotifier(webhook_url="https://example.invalid/webhook")
    sig = TVSignal(
        strategy="QMIE-TradeUpdate",
        event=EventType.EXIT,
        symbol="DOTUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe="4h",
        side=Side.BUY,
        signal_price=4.10,
        reason="Stopped out",
        setup_type="trade_update",
        entry_price=4.50,
        exit_price=4.10,
        pnl=-40.0,
        realized_r=-1.0,
        outcome="LOSS",
        fill_source="manual",
    )
    embed = n._build_embed(sig, None)
    assert "STOPPED OUT" in embed["title"]
    names = [f["name"] for f in embed["fields"]]
    assert "Entry" in names
    assert "Exit" in names
    assert "PnL (book)" in names


def test_exit_signal_from_fill_labels_stop():
    entry = {
        "id": 7,
        "symbol": "DOTUSDT",
        "side": "BUY",
        "timeframe": "4h",
        "stop_loss": 4.0,
    }
    fill = {
        "id": 2,
        "signal_id": 7,
        "fill_price": 4.5,
        "exit_price": 4.0,
        "exit_reason": "stop_loss",
        "pnl": -50.0,
        "realized_r": -1.0,
        "outcome": "LOSS",
        "source": "manual",
    }
    sig = exit_signal_from_fill(entry, fill)
    assert sig.reason == "Stopped out"
    assert sig.setup_type == "trade_update"


@pytest.fixture
async def db(tmp_path: Path) -> Database:
    d = Database(f"sqlite+aiosqlite:///{tmp_path / 'discord.db'}")
    await d.init()
    return d


class TestDiscordDelivery:
    async def test_send_signal_wait_returns_delivery(self):
        n = DiscordNotifier(webhook_url="https://example.invalid/hook")

        def _fake_post(url, json=None, **kw):
            assert "wait=true" in url
            resp = MagicMock()
            resp.status = 200
            resp.json = AsyncMock(
                return_value={"id": "999", "channel_id": "111"}
            )
            resp.__aenter__ = AsyncMock(return_value=resp)
            resp.__aexit__ = AsyncMock(return_value=False)
            return resp

        session = MagicMock()
        session.post = MagicMock(side_effect=_fake_post)
        session.closed = False
        n._session = session

        sig = TVSignal(
            strategy="QMIE-Scanner",
            event=EventType.ENTRY,
            symbol="DOTUSDT",
            asset_class=AssetClass.CRYPTO,
            side=Side.BUY,
            signal_price=4.5,
            grade=Grade.A,
        )
        delivery = await n.send_signal(sig, None)
        assert delivery is not None
        assert delivery.message_id == "999"
        assert delivery.channel_id == "111"

    async def test_reply_includes_message_reference(self):
        n = DiscordNotifier(webhook_url="https://example.invalid/hook")
        captured: dict = {}

        def _fake_post(url, json=None, **kw):
            captured["body"] = json
            resp = MagicMock()
            resp.status = 204
            resp.__aenter__ = AsyncMock(return_value=resp)
            resp.__aexit__ = AsyncMock(return_value=False)
            return resp

        session = MagicMock()
        session.post = MagicMock(side_effect=_fake_post)
        session.closed = False
        n._session = session

        sig = TVSignal(
            strategy="QMIE-TradeUpdate",
            event=EventType.EXIT,
            symbol="DOTUSDT",
            asset_class=AssetClass.CRYPTO,
            side=Side.BUY,
            signal_price=4.0,
            setup_type="trade_update",
            reason="Stopped out",
        )
        await n.send_reply("888", "111", sig)
        ref = captured["body"]["message_reference"]
        assert ref["message_id"] == "888"
        assert ref["channel_id"] == "111"


class TestDiscordReplyForFill:
    async def test_replies_when_message_id_stored(self, db: Database):
        sig = TVSignal(
            strategy="QMIE-Scanner",
            event=EventType.ENTRY,
            symbol="DOTUSDT",
            side=Side.BUY,
            signal_price=4.5,
            stop_loss=4.0,
            grade=Grade.A,
            bar_time=1_700_000_000_000,
        )
        sid = await db.insert_signal(sig)
        await db.update_signal_discord_delivery(
            sid, message_id="555", channel_id="222"
        )
        fill = await db.insert_fill(
            signal_id=sid,
            fill_price=4.5,
            size=100.0,
            exit_price=4.0,
            notes="manual",
            realized_r=-1.0,
            outcome="LOSS",
            pnl=-50.0,
            source="manual",
            exit_reason="manual",
        )
        discord = DiscordNotifier(webhook_url="https://example.invalid/hook")
        discord.send_reply = AsyncMock()
        discord.send_signal = AsyncMock()

        await discord_reply_for_closed_fill(db, [discord], fill=fill)
        discord.send_reply.assert_awaited_once()
        assert discord.send_reply.await_args[0][0] == "555"