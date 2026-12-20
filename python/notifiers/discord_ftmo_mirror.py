"""
Mirror QMIE trade alerts to an FTMO swings Discord channel when the symbol
is on FTMO's Crypto CFD list. Primary strategy routing is unchanged.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Optional

from models import BrokerResponse, EventType, TVSignal

from .base import Notifier
from .discord import DiscordNotifier
from .discord_routing import RoutedDiscordNotifier

logger = logging.getLogger(__name__)


class FtmoMirrorDiscordNotifier(Notifier):
    """Wraps the primary Discord notifier and copies eligible alerts to FTMO."""

    name = "discord"

    def __init__(
        self,
        inner: Notifier,
        *,
        ftmo_webhook: str,
        is_ftmo_symbol: Callable[[str], bool],
        username: str = "QMIE",
        avatar_url: str = "",
        timeout: float = 5.0,
        mirror_paper_exits: bool = False,
    ):
        self._inner = inner
        self._ftmo_url = ftmo_webhook
        self._is_ftmo = is_ftmo_symbol
        self._mirror_paper_exits = mirror_paper_exits
        self._ftmo_client = DiscordNotifier(
            webhook_url=ftmo_webhook,
            username=username,
            avatar_url=avatar_url,
            timeout=timeout,
        )

    def _primary_webhook_url(self, sig: TVSignal) -> Optional[str]:
        inner = self._inner
        if isinstance(inner, RoutedDiscordNotifier):
            return inner.resolve_webhook_url(sig)
        if isinstance(inner, DiscordNotifier):
            return inner.webhook_url
        return None

    def _should_mirror(self, sig: TVSignal) -> bool:
        if sig.event not in (EventType.ENTRY, EventType.EXIT, EventType.CLOSE):
            return False
        if sig.event in (EventType.EXIT, EventType.CLOSE):
            strat = (sig.strategy or "").lower()
            if strat == "qmie-paper" and not self._mirror_paper_exits:
                return False
        sym = (sig.symbol or "").upper().strip()
        if not sym or not self._is_ftmo(sym):
            return False
        primary = self._primary_webhook_url(sig)
        if primary and primary.rstrip("/") == self._ftmo_url.rstrip("/"):
            return False
        return True

    async def send_signal(
        self,
        sig: TVSignal,
        broker_resp: BrokerResponse | None = None,
    ) -> None:
        await self._inner.send_signal(sig, broker_resp)
        if not self._should_mirror(sig):
            return
        await self._ftmo_client.send_signal(sig, broker_resp)

    async def send_text(self, message: str) -> None:
        await self._inner.send_text(message)

    async def close(self) -> None:
        await self._inner.close()
        await self._ftmo_client.close()