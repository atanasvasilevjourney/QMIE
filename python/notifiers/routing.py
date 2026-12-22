"""Helpers for routing TVSignals to dedicated Discord webhooks."""
from __future__ import annotations

from models import TVSignal

ISKREL_SD_SETUP_TYPES = frozenset({"iskrel_sd_ftmo", "iskrel_sd_exhaust"})


def is_iskrel_sd_signal(sig: TVSignal) -> bool:
    st = (getattr(sig, "setup_type", None) or "").lower()
    if st in ISKREL_SD_SETUP_TYPES:
        return True
    strat = (sig.strategy or "").upper()
    return strat.startswith("ISKREL-SD-") or strat.startswith("ISKREL_SD")


def is_iskrel_liq_signal(sig: TVSignal) -> bool:
    return (sig.strategy or "").startswith("Iskrel-Liq")


def discord_main_accepts(
    sig: TVSignal,
    *,
    sd_webhook_armed: bool,
    liq_webhook_armed: bool = False,
) -> bool:
    if sd_webhook_armed and is_iskrel_sd_signal(sig):
        return False
    if liq_webhook_armed and is_iskrel_liq_signal(sig):
        return False
    return True


def discord_sd_accepts(sig: TVSignal) -> bool:
    return is_iskrel_sd_signal(sig)


def discord_liq_accepts(sig: TVSignal) -> bool:
    return is_iskrel_liq_signal(sig)