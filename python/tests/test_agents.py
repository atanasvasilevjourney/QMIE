"""Native Smart Checklist + isolated multi-agent briefing."""
from __future__ import annotations

import json

import pytest

from improve.agents import (
    analysis_agent,
    book_agent,
    checklist_agent,
    radar_agent,
    run_briefing,
    scanner_agent,
)
from improve.checklist import atr_pct_of, evaluate_native, flatten_signal, radar_color_for


def _row(**kw) -> dict:
    raw = {
        "timeframe": kw.pop("timeframe", "4h"),
        "htf": kw.pop("htf", "aligned"),
        "adx": kw.pop("adx", 28.0),
        "atr": kw.pop("atr", 500.0),
        "atr_pct": kw.pop("atr_pct", 1.2),
        "rsi": kw.pop("rsi", 52.0),
        "strategy": kw.pop("strategy", "QMIE-Scanner"),
    }
    row = {
        "id": 1,
        "symbol": "BTCUSDT",
        "side": "BUY",
        "grade": "A",
        "score": 84.0,
        "signal_price": 50000.0,
        "daily_trend": "bullish",
        "funding_rate": 0.0001,
        "raw": json.dumps(raw),
    }
    row.update(kw)
    return row


def test_flatten_prefers_column_over_raw():
    row = _row(grade="A+")
    flat = flatten_signal(row)
    assert flat["grade"] == "A+"
    assert flat["timeframe"] == "4h"
    assert "raw" not in flat


def test_flatten_stamps_closed_bar_not_received():
    row = _row()
    row["received_at"] = "2026-09-08T12:10:57"
    row["raw"] = json.dumps({
        "timeframe": "1d",
        "strategy": "QMIE-DailyBreakout",
        "timestamp": "2026-09-02T16:00:00+00:00",
        "bar_time": 1788364800000,
        "reason": "trend_start_long",
    })
    row["signal_price"] = 1.986
    flat = flatten_signal(row)
    assert flat["closed_bar_at"].startswith("2026-09-02T16:00:00")
    assert flat["lookback_catchup"] is True
    assert flat["received_at"].startswith("2026-09-08")
    assert flat["signal_price"] == 1.986


def test_flatten_no_catchup_when_received_near_bar():
    row = _row()
    row["received_at"] = "2026-09-02T16:00:08+00:00"
    row["raw"] = json.dumps({"timestamp": "2026-09-02T16:00:00+00:00"})
    flat = flatten_signal(row)
    assert flat.get("lookback_catchup") is not True
    assert flat["closed_bar_at"].startswith("2026-09-02T16:00:00")


def test_atr_pct_from_atr_and_price():
    assert atr_pct_of({"atr": 2.0, "signal_price": 200.0}) == pytest.approx(1.0)


def test_range_confluence_is_brief_only_not_a_vote():
    radar = {"rows": [{"symbol": "BTCUSDT", "color": "GREEN"}]}
    v = evaluate_native(_row(tp_adr=1.45, adr_pct=5.9), radar=radar)
    assert v.verdict == "GO"
    rc = next(i for i in v.items if i.id == "range_confluence")
    assert rc.passed is True
    assert rc.required is False
    assert "stretched" in rc.detail.lower()


def test_go_when_all_native_gates_pass():
    radar = {"rows": [{"symbol": "BTCUSDT", "color": "GREEN"}]}
    v = evaluate_native(_row(), radar=radar)
    assert v.verdict == "GO"
    dumped = v.as_dict()
    assert dumped["places_orders"] is False
    assert dumped["signal_id"] == 1


def test_skip_when_radar_red_against_buy():
    radar = {"rows": [{"symbol": "BTCUSDT", "color": "RED"}]}
    v = evaluate_native(_row(), radar=radar)
    assert v.verdict == "SKIP"
    assert any(i.id == "radar_color" and i.required and not i.passed for i in v.items)


def test_watch_when_1h_and_adx_low():
    v = evaluate_native(_row(timeframe="1h", adx=12.0, atr_pct=1.2))
    assert v.verdict == "WATCH"
    ids = {i.id for i in v.items if not i.passed}
    assert "timeframe_edge" in ids
    assert "adx_gate" in ids


def test_skip_b_grade():
    v = evaluate_native(_row(grade="B", score=70.0))
    assert v.verdict == "SKIP"


def test_daily_trend_against_is_skip():
    v = evaluate_native(_row(daily_trend="bearish", side="BUY"))
    assert v.verdict == "SKIP"


def test_radar_color_lookup():
    radar = {"rows": [{"symbol": "ethusdt", "color": "RED"}]}
    assert radar_color_for("ETHUSDT", radar) == "RED"
    assert radar_color_for("BTCUSDT", radar) is None


def test_scanner_agent_counts_aa():
    out = scanner_agent([_row(), _row(id=2, grade="C", score=55)])
    assert out["ok"] is True
    assert out["aa_count"] == 1
    assert out["grades"]["A"] == 1
    assert out["grades"]["C"] == 1


def test_radar_agent_bias_long():
    out = radar_agent({"green": 20, "grey": 5, "red": 4, "rows": [
        {"symbol": "BTCUSDT", "color": "GREEN"},
    ], "fresh_green": [1, 2], "breakouts": [], "tight_coils": []})
    assert out["bias"] == "LONG"
    assert out["btc_color"] == "GREEN"
    assert out["buys_allowed"] is True
    assert out["breadth_pct"]["green"] > 50


def test_radar_agent_btc_red_is_display_not_a_skip():
    out = radar_agent({"green": 2, "grey": 0, "red": 8, "rows": [
        {"symbol": "BTCUSDT", "color": "RED"},
    ]})
    assert out["buys_allowed"] is False


def test_eth_buy_not_skipped_when_btc_red():
    """BTC-RED buys_allowed was measured and taken off — it cut winners."""
    radar = {"rows": [
        {"symbol": "ETHUSDT", "color": "GREEN"},
        {"symbol": "BTCUSDT", "color": "RED"},
    ]}
    v = evaluate_native(_row(symbol="ETHUSDT"), radar=radar)
    assert v.verdict == "GO"
    assert all(i.id not in ("btc_regime", "too_late") for i in v.items)


def test_btc_grey_is_watch_from_radar_color_not_regime():
    radar = {"rows": [{"symbol": "BTCUSDT", "color": "GREY"}]}
    v = evaluate_native(_row(), radar=radar)
    assert v.verdict == "WATCH"
    assert any(i.id == "radar_color" and (not i.required) and not i.passed for i in v.items)
    assert all(i.id != "btc_regime" for i in v.items)


def test_sell_not_gated_by_btc_red():
    radar = {"rows": [
        {"symbol": "ETHUSDT", "color": "RED"},
        {"symbol": "BTCUSDT", "color": "RED"},
    ]}
    v = evaluate_native(
        _row(symbol="ETHUSDT", side="SELL", daily_trend="bearish"),
        radar=radar,
    )
    assert v.verdict == "GO"
    assert all(i.id != "btc_regime" for i in v.items)


def test_too_late_green_chase_is_not_skip():
    radar = {"rows": [
        {"symbol": "BTCUSDT", "color": "GREEN", "is_late_stage": True, "days_in_state": 40},
    ]}
    v = evaluate_native(_row(), radar=radar)
    assert v.verdict == "GO"
    assert all(i.id != "too_late" for i in v.items)


def test_kovaview_skip_ids_absent():
    """too_late / btc_regime / cooldown stay off the live checklist."""
    radar = {"rows": [{"symbol": "BTCUSDT", "color": "GREEN"}]}
    v = evaluate_native(_row(), radar=radar)
    assert v.verdict == "GO"
    ids = {i.id for i in v.items}
    assert not {"too_late", "btc_regime", "cooldown"} & ids


def test_book_agent_clusters():
    out = book_agent({"mode": "ranked", "slots": [
        {"symbol": "BTCUSDT", "cluster": "BTC"},
        {"symbol": "ETHUSDT", "cluster": "ETH"},
    ]})
    assert out["clusters"]["BTC"] == 1
    assert "not an order" in out["note"]


def test_daily_expansion_does_not_need_aa_grade():
    v = evaluate_native(
        _row(strategy="QMIE-DailyExpansion", grade="", side="BUY", timeframe="1d"),
        radar={"rows": [{"symbol": "BTCUSDT", "color": "GREEN"}]},
    )
    alert = next(i for i in v.items if i.id == "qmie_alert")
    assert alert.passed is True
    assert "DailyExpansion" in alert.detail
    rows = [_row(id=i, symbol=f"S{i}USDT") for i in range(10)]
    out = checklist_agent(rows, {"rows": []}, limit=3)
    assert out["count"] == 3
    assert "WATCH" in out["mix"] or "GO" in out["mix"] or "SKIP" in out["mix"]


@pytest.mark.asyncio
async def test_briefing_isolates_agent_failure(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("radar down")

    monkeypatch.setattr("improve.agents.radar_agent", boom)
    out = await run_briefing(signals=[_row()], radar={"green": 1}, allocation=None)
    assert out["places_orders"] is False
    assert out["agents"]["radar"]["ok"] is False
    assert out["agents"]["scanner"]["ok"] is True
    assert out["agents"]["checklist"]["ok"] is True
    assert out["agents"]["analysis"]["ok"] is True
    assert isinstance(out["agents"]["analysis"]["openai_configured"], bool)
    assert "elapsed_ms" in out


@pytest.mark.asyncio
async def test_briefing_isolates_analysis_failure(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("analysis status down")

    monkeypatch.setattr("improve.agents.analysis_agent", boom)
    out = await run_briefing(signals=[_row()], radar=None, allocation=None)
    assert out["agents"]["analysis"]["ok"] is False
    assert out["agents"]["scanner"]["ok"] is True
    assert out["places_orders"] is False


def test_analysis_agent_is_status_only(monkeypatch):
    monkeypatch.setattr("improve.agents.openai_configured", lambda: False)
    out = analysis_agent()
    assert out["ok"] is True
    assert out["openai_configured"] is False
    assert "Template overlay" in out["headline"]
    assert "never owns levels" in out["note"]


@pytest.mark.asyncio
async def test_briefing_includes_terminal_and_flow():
    from improve.agents import AGENT_NAMES

    out = await run_briefing(
        signals=[_row()],
        radar=None,
        allocation=None,
        rule_stats=[{
            "rule_id": "trend_stack",
            "wins": 6,
            "losses": 4,
            "rule_status": "GRADUATED",
        }],
        flow_rows=[{"symbol": "BTCUSDT", "cvd_slope": 1.2}],
    )
    assert set(out["agents"]) == set(AGENT_NAMES)
    assert out["agents"]["terminal"]["ok"] is True
    assert "graduated" in out["agents"]["terminal"]["headline"]
    assert out["agents"]["flow"]["symbols"] == ["BTCUSDT"]
    assert out["places_orders"] is False
    assert all(a.get("places_orders") is False for a in out["agents"].values())


@pytest.mark.asyncio
async def test_briefing_isolates_flow_agent_failure(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("flow cache down")

    monkeypatch.setattr("improve.agents.flow_agent", boom)
    out = await run_briefing(signals=[_row()], radar=None, allocation=None)
    assert out["agents"]["flow"]["ok"] is False
    assert out["agents"]["terminal"]["ok"] is True
    assert out["agents"]["scanner"]["ok"] is True
    assert out["places_orders"] is False
