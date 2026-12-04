"""Forward fire ledger + tickdeck-style rule status."""
from __future__ import annotations

import json
from typing import Any

from rule_engine.models import RuleSignal


def rule_idempotency_key(sig: RuleSignal) -> str:
    return f"rule|{sig.rule_id}|{sig.symbol}|{sig.timeframe}|{sig.bar_close_ts}"


def graduation_status(live_fire_count: int) -> str:
    """Approximate tickdeck badges until outcome matches exist."""
    if live_fire_count < 5:
        return "NEW"
    if live_fire_count < 10:
        return "TRIAL"
    return "GRADUATED"


def fire_row(sig: RuleSignal) -> dict[str, Any]:
    row = sig.as_row()
    row["idempotency_key"] = rule_idempotency_key(sig)
    return row


def serialize_fire(sig: RuleSignal) -> tuple[dict[str, Any], str]:
    key = rule_idempotency_key(sig)
    payload = sig.as_row()
    return (
        {
            "idempotency_key": key,
            "rule_id": sig.rule_id,
            "symbol": sig.symbol,
            "side": sig.side,
            "timeframe": sig.timeframe,
            "bar_close_ts": sig.bar_close_ts,
            "signal_price": sig.signal_price,
            "stop_loss": sig.stop_loss,
            "take_profit": sig.take_profit,
            "stage": sig.stage.value,
            "raw": json.dumps(payload),
        },
        key,
    )