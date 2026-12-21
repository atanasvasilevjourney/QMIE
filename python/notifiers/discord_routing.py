"""
Per-strategy Discord webhook routing.

Discord "sections" are separate channels, each with its own webhook URL.
Set DISCORD_WEBHOOK_ROUTES to map route keys to URLs; unmapped alerts use
DISCORD_WEBHOOK_URL (or a ``default=`` entry in the routes string).
"""
from __future__ import annotations

import logging

from models import BrokerResponse, TVSignal

from .base import Notifier
from .discord import DiscordNotifier

logger = logging.getLogger(__name__)

# Keys for DISCORD_WEBHOOK_ROUTES (lowercase). Exact sig.strategy also works.
ROUTE_BUCKETS = (
    "tema",
    "daily",
    "channel",
    "bw_exh",
    "levier",
    "long_vol",
    "iskrel_sd",
    "iskrel_liq",
    "rules",
    "paper",
    "default",
)


def parse_discord_webhook_routes(raw: str) -> dict[str, str]:
    """Parse ``key=url,key2=url2`` (commas between pairs; ``=`` splits key from URL)."""
    out: dict[str, str] = {}
    text = (raw or "").strip()
    if not text:
        return out
    for part in text.split(","):
        piece = part.strip()
        if not piece or "=" not in piece:
            continue
        key, url = piece.split("=", 1)
        key, url = key.strip().lower(), url.strip()
        if key and url:
            out[key] = url
    return out


def discord_route_bucket(sig: TVSignal) -> str:
    """Map a signal to a coarse route bucket (before env overrides)."""
    strat = (sig.strategy or "").lower()
    setup = getattr(sig, "setup_type", None)

    if setup == "levier_scan" or "levierscan" in strat:
        return "levier"
    if "longvol" in strat:
        return "long_vol"
    if strat.startswith("rule-"):
        return "rules"
    if "iskrel-sd" in strat or "iskrel_sd" in strat:
        return "iskrel_sd"
    if "iskrel-liq" in strat:
        return "iskrel_liq"
    compact = strat.replace("-", "")
    if "bwbreakout" in compact or "bwexhmr" in compact or setup in ("bw_breakout", "bw_mr"):
        return "bw_exh"
    if "channel" in strat:
        return "channel"
    if setup in ("expansion", "breakout"):
        return "daily"
    if "dailyexpansion" in strat or "dailybreakout" in strat:
        return "daily"
    if "scanner" in strat:
        return "tema"
    if strat == "qmie-paper":
        return "paper"
    return "default"


class RoutedDiscordNotifier(Notifier):
    """Fan-out to different Discord channel webhooks by strategy / bucket."""

    name = "discord"

    def __init__(
        self,
        *,
        default_webhook: str,
        routes: dict[str, str],
        username: str = "QMIE",
        avatar_url: str = "",
        timeout: float = 5.0,
    ):
        self._routes = {k.lower(): v for k, v in routes.items()}
        self._default_url = self._routes.get("default") or default_webhook

        urls: set[str] = {self._default_url}
        urls.update(self._routes.values())
        self._clients: dict[str, DiscordNotifier] = {
            url: DiscordNotifier(
                webhook_url=url,
                username=username,
                avatar_url=avatar_url,
                timeout=timeout,
            )
            for url in urls
        }

    def resolve_webhook_url(self, sig: TVSignal) -> str:
        strat_l = (sig.strategy or "").lower()
        if strat_l in self._routes:
            return self._routes[strat_l]
        bucket = discord_route_bucket(sig)
        if bucket in self._routes:
            return self._routes[bucket]
        return self._default_url

    def _client_for(self, sig: TVSignal) -> DiscordNotifier:
        url = self.resolve_webhook_url(sig)
        client = self._clients.get(url)
        if client is None:
            logger.warning("Discord route URL missing client; using default")
            return self._clients[self._default_url]
        return client

    async def send_signal(
        self,
        sig: TVSignal,
        broker_resp: BrokerResponse | None = None,
    ) -> None:
        await self._client_for(sig).send_signal(sig, broker_resp)

    async def send_text(self, message: str) -> None:
        await self._clients[self._default_url].send_text(message)

    async def close(self) -> None:
        seen: set[int] = set()
        for client in self._clients.values():
            oid = id(client)
            if oid in seen:
                continue
            seen.add(oid)
            await client.close()