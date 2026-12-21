"""Shared delivery metadata returned by notifiers (e.g. Discord message id)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DiscordDelivery:
    message_id: str
    channel_id: str