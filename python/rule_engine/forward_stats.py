"""Forward-record stats from ``rule_outcomes`` (not a historical backtest)."""
from __future__ import annotations

from typing import Any

from rule_engine.ledger import graduation_status


def decorate_outcome_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        wins = int(row.get("wins") or 0)
        losses = int(row.get("losses") or 0)
        opens = int(row.get("opens") or 0)
        resolved = wins + losses
        wr = (wins / resolved) if resolved else None
        out.append({
            "rule_id": row.get("rule_id"),
            "wins": wins,
            "losses": losses,
            "open": opens,
            "resolved": resolved,
            "win_rate": round(wr, 4) if wr is not None else None,
            "rule_status": graduation_status(resolved),
            "places_orders": False,
            "note": "Forward closed-bar outcomes only. Not a Vision walk-forward.",
        })
    return out