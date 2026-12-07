from __future__ import annotations

import json
import logging
from typing import Any

from db import Database
from rule_engine.alert import rule_to_tvsignal
from rule_engine.ledger import graduation_status, rule_idempotency_key
from rule_engine.models import RuleSignal, RuleStage
from rule_engine.outcomes import ensure_open_outcome
from scanner.dispatcher import SignalDispatcher

logger = logging.getLogger(__name__)


def row_to_signal(row: dict[str, Any]) -> RuleSignal:
    return RuleSignal(
        rule_id=str(row["rule_id"]),
        symbol=str(row["symbol"]),
        timeframe=str(row["timeframe"]),
        side=row["side"],
        stage=RuleStage(row.get("stage") or "triggered"),
        bar_close_ts=int(row["bar_close_ts"]),
        signal_price=float(row["signal_price"]),
        stop_loss=row.get("stop_loss"),
        take_profit=row.get("take_profit"),
        features=dict(row.get("features") or {}),
    )


async def ingest_screener_rows(
    db: Database,
    rows: list[dict[str, Any]],
    *,
    dispatcher: SignalDispatcher | None = None,
    notify: bool = False,
    notify_graduated_only: bool = True,
) -> dict[str, int]:
    inserted = 0
    notified = 0
    for row in rows:
        sig = row_to_signal(row)
        if sig.stage != RuleStage.TRIGGERED:
            continue
        key = rule_idempotency_key(sig)
        rid, ok = await db.insert_rule_fire(
            idempotency_key=key,
            rule_id=sig.rule_id,
            symbol=sig.symbol,
            side=sig.side,
            timeframe=sig.timeframe,
            bar_close_ts=sig.bar_close_ts,
            signal_price=sig.signal_price,
            stop_loss=sig.stop_loss,
            take_profit=sig.take_profit,
            stage=sig.stage.value,
            raw=json.dumps(row),
        )
        if not ok:
            continue
        inserted += 1
        if rid:
            await ensure_open_outcome(db, rid, sig.rule_id)
        if not notify or dispatcher is None:
            continue
        n = await db.count_rule_resolved_matches(sig.rule_id)
        status = graduation_status(n)
        if notify_graduated_only and status != "GRADUATED":
            continue
        tv = rule_to_tvsignal(sig)
        if await dispatcher.dispatch_inbound(tv):
            notified += 1
        _ = rid
    return {"inserted": inserted, "notified": notified}