"""Discord per-strategy webhook routing."""
from __future__ import annotations

from models import AssetClass, EventType, Grade, Side, TVSignal
from notifiers.discord_routing import (
    RoutedDiscordNotifier,
    discord_route_bucket,
    parse_discord_webhook_routes,
)


def _sig(**kw) -> TVSignal:
    base = dict(
        strategy="QMIE-Scanner",
        event=EventType.ENTRY,
        symbol="BTCUSDT",
        asset_class=AssetClass.CRYPTO,
        timeframe="4h",
        side=Side.BUY,
        grade=Grade.A,
    )
    base.update(kw)
    return TVSignal(**base)


def test_parse_routes_splits_on_comma():
    raw = (
        "tema=https://discord.com/api/webhooks/a/1,"
        "daily=https://discord.com/api/webhooks/b/2"
    )
    m = parse_discord_webhook_routes(raw)
    assert m["tema"] == "https://discord.com/api/webhooks/a/1"
    assert m["daily"] == "https://discord.com/api/webhooks/b/2"


def test_route_bucket_tema_and_daily():
    assert discord_route_bucket(_sig()) == "tema"
    assert (
        discord_route_bucket(_sig(strategy="QMIE-DailyBreakout", timeframe="1d"))
        == "daily"
    )
    assert (
        discord_route_bucket(_sig(strategy="QMIE-ChannelBreakout-4h"))
        == "channel"
    )
    assert discord_route_bucket(_sig(strategy="QMIE-BwBreakout-15m")) == "bw_exh"
    assert discord_route_bucket(_sig(strategy="QMIE-BwExhMR-15m")) == "bw_exh"
    assert discord_route_bucket(_sig(strategy="RULE-momentum_4h")) == "rules"
    assert (
        discord_route_bucket(_sig(strategy="Iskrel-Liq-15m"))
        == "iskrel_liq"
    )
    assert (
        discord_route_bucket(_sig(strategy="Iskrel-LiqCh-15m"))
        == "iskrel_liq"
    )


def test_routed_notifier_prefers_exact_strategy():
    n = RoutedDiscordNotifier(
        default_webhook="https://example.invalid/default",
        routes={
            "tema": "https://example.invalid/tema",
            "qmie-scanner": "https://example.invalid/override",
        },
    )
    assert n.resolve_webhook_url(_sig()) == "https://example.invalid/override"
    assert (
        n.resolve_webhook_url(_sig(strategy="QMIE-DailyBreakout"))
        == "https://example.invalid/default"
    )


def test_routed_notifier_bucket_fallback():
    n = RoutedDiscordNotifier(
        default_webhook="https://example.invalid/default",
        routes={"daily": "https://example.invalid/daily"},
    )
    url = n.resolve_webhook_url(_sig(strategy="QMIE-DailyExpansion", timeframe="1d"))
    assert url == "https://example.invalid/daily"