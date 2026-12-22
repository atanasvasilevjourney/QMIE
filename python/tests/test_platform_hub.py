from platform_hub import build_hub_payload


def test_hub_places_orders_false_and_lanes():
    out = build_hub_payload(
        stats={"channel_passes": 2, "alerts_dispatched": 10},
        data_source="okx",
        paper_enabled=True,
        channel_enabled=True,
        channel_rows=[{"symbol": "BTCUSDT"}],
        long_vol_enabled=False,
        long_vol_rows=[],
        rule_engine_enabled=True,
        rule_feed_preview=[{"rule_id": "vwap_long", "symbol": "ETHUSDT"}],
        signal_preview=[],
        radar_summary={"green": 5, "grey": 20, "red": 5, "status": "ready"},
        rules_enabled_count=4,
    )
    assert out["places_orders"] is False
    assert out["quantity"] == 0
    assert len(out["lanes"]) >= 5
    channel = next(l for l in out["lanes"] if l["id"] == "channel")
    assert channel["count"] == 1
    assert channel["desk_tab"] == "screens"
    terminal = next(l for l in out["lanes"] if l["id"] == "terminal")
    assert terminal["rules_live"] == 4