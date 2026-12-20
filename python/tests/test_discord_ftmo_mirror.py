"""FTMO mirror Discord wrapper."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from models import AssetClass, EventType, Grade, Side, TVSignal
from notifiers.base import Notifier
from notifiers.discord import DiscordNotifier
from notifiers.discord_ftmo_mirror import FtmoMirrorDiscordNotifier


class _Inner(Notifier):
    name = "discord"

    def __init__(self, webhook_url: str = "https://example.invalid/primary"):
        self.webhook_url = webhook_url
        self.signals: list[TVSignal] = []

    async def send_signal(self, sig, broker_resp=None):
        self.signals.append(sig)


def _sig(symbol: str = "BTCUSDT", **kw) -> TVSignal:
    base = dict(
        strategy="QMIE-Scanner",
        event=EventType.ENTRY,
        symbol=symbol,
        asset_class=AssetClass.CRYPTO,
        timeframe="4h",
        side=Side.BUY,
        grade=Grade.A,
    )
    base.update(kw)
    return TVSignal(**base)


@pytest.mark.asyncio
async def test_mirror_sends_twice_for_ftmo_symbol():
    inner = _Inner()
    ftmo_url = "https://example.invalid/ftmo"
    mirror = FtmoMirrorDiscordNotifier(
        inner,
        ftmo_webhook=ftmo_url,
        is_ftmo_symbol=lambda s: s == "BTCUSDT",
    )
    mock_send = AsyncMock()
    with patch.object(mirror._ftmo_client, "send_signal", mock_send):
        await mirror.send_signal(_sig())
    assert len(inner.signals) == 1
    mock_send.assert_awaited_once()


@pytest.mark.asyncio
async def test_no_mirror_when_symbol_not_on_ftmo():
    inner = _Inner()
    mirror = FtmoMirrorDiscordNotifier(
        inner,
        ftmo_webhook="https://example.invalid/ftmo",
        is_ftmo_symbol=lambda _: False,
    )
    mock_send = AsyncMock()
    with patch.object(mirror._ftmo_client, "send_signal", mock_send):
        await mirror.send_signal(_sig("PEPEUSDT"))
    mock_send.assert_not_awaited()


@pytest.mark.asyncio
async def test_no_duplicate_when_primary_is_ftmo_webhook():
    url = "https://example.invalid/same"
    inner = DiscordNotifier(webhook_url=url)
    mirror = FtmoMirrorDiscordNotifier(
        inner,
        ftmo_webhook=url,
        is_ftmo_symbol=lambda _: True,
    )
    mock_send = AsyncMock()
    with patch.object(mirror._ftmo_client, "send_signal", mock_send):
        await mirror.send_signal(_sig())
    mock_send.assert_not_awaited()