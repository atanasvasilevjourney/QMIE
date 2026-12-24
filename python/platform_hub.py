"""Iskrel Crypto mission-control payload — read-only aggregate for the desk hub."""
from __future__ import annotations

from typing import Any, Optional


def _lane(
    lane_id: str,
    title: str,
    subtitle: str,
    *,
    enabled: bool,
    count: int = 0,
    desk_tab: str,
    api_path: Optional[str] = None,
    extra: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": lane_id,
        "title": title,
        "subtitle": subtitle,
        "enabled": enabled,
        "count": count,
        "desk_tab": desk_tab,
        "places_orders": False,
    }
    if api_path:
        row["api_path"] = api_path
    if extra:
        row.update(extra)
    return row


def build_hub_payload(
    *,
    stats: dict[str, Any],
    data_source: Optional[str],
    paper_enabled: bool,
    channel_enabled: bool,
    channel_rows: list[dict[str, Any]],
    long_vol_enabled: bool,
    long_vol_rows: list[dict[str, Any]],
    rule_engine_enabled: bool,
    rule_feed_preview: list[dict[str, Any]],
    signal_preview: list[dict[str, Any]],
    radar_summary: Optional[dict[str, Any]],
    rules_enabled_count: int,
    bw_enabled: bool = False,
    bw_rows: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Single JSON blob for the Command tab. Never orders."""
    return {
        "places_orders": False,
        "quantity": 0,
        "brand": {
            "name": "Iskrel Crypto",
            "tagline": "Signal engine + forward ledger + terminal screener",
            "engine": "QMIE",
        },
        "data_source": data_source,
        "paper_enabled": paper_enabled,
        "scanner": stats,
        "radar": radar_summary,
        "lanes": [
            _lane(
                "terminal",
                "Rule terminal",
                "Tickdeck-style catalogue · live feed · EMA chart",
                enabled=rule_engine_enabled,
                count=len(rule_feed_preview),
                desk_tab="rules",
                api_path="/rules/screener",
                extra={"rules_live": rules_enabled_count},
            ),
            _lane(
                "tema",
                "TEMA swing",
                "Pine-parity A/A+ perps · 4h book",
                enabled=True,
                count=stats.get("alerts_dispatched") or 0,
                desk_tab="ops",
                api_path="/signals",
            ),
            _lane(
                "channel",
                "Vol channel",
                "Donchian + ATR breakout / MR",
                enabled=channel_enabled,
                count=len(channel_rows),
                desk_tab="screens",
                api_path="/channel/candidates",
                extra={"channel_passes": stats.get("channel_passes")},
            ),
            _lane(
                "long_vol",
                "Long-vol MTF",
                "15m VWAP + Donchian gates",
                enabled=long_vol_enabled,
                count=len(long_vol_rows),
                desk_tab="ops",
                api_path="/longvol/candidates",
            ),
            _lane(
                "flow",
                "Derivatives flow",
                "OI · CVD · funding screeners",
                enabled=True,
                count=stats.get("flow_snapshot_passes") or 0,
                desk_tab="flow",
                api_path="/flow/screener",
            ),
            _lane(
                "bw_exh",
                "Exhaustion book",
                "Donchian breakout and RSI-episode fade",
                enabled=bw_enabled,
                count=len(bw_rows or []),
                desk_tab="ops",
                api_path="/bw/candidates",
            ),
            _lane(
                "screens",
                "Combo screens",
                "Union of leaders · flip · channel · book",
                enabled=True,
                count=len(signal_preview),
                desk_tab="screens",
                api_path="/screens",
            ),
        ],
        "rule_feed_preview": rule_feed_preview,
        "signal_preview": signal_preview,
        "docs": {
            "master_platform": "docs/iskrel-master-platform.md",
            "terminal": "docs/qmie-terminal-app-development-plan.md",
            "hl_research": "docs/tickdeck-hl-research-plan.md",
        },
    }