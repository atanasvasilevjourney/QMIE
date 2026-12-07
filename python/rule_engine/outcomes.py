"""Forward outcomes for rule fires — bar-close SL/TP resolution (signal-only)."""
from __future__ import annotations

import logging
from typing import Any

import pandas as pd

from db import Database
from paper import first_bar_exit
from scanner.exchange_clients import ExchangeClient

logger = logging.getLogger(__name__)

STATUS_OPEN = "OPEN"
STATUS_WIN = "WIN"
STATUS_LOSS = "LOSS"


def _bar_ts_ms(ts: pd.Timestamp) -> int:
    return int(pd.Timestamp(ts).timestamp() * 1000)


async def ensure_open_outcome(db: Database, fire_id: int, rule_id: str) -> None:
    await db.upsert_rule_outcome_open(fire_id=fire_id, rule_id=rule_id)


async def resolve_pending_outcomes(
    db: Database,
    client: ExchangeClient,
    *,
    limit: int = 24,
    kline_limit: int = 80,
) -> dict[str, int]:
    """Walk open fires forward on closed bars; SL before TP on same bar."""
    pending = await db.open_rule_fires_for_outcomes(limit=limit)
    resolved = 0
    still_open = 0
    skipped = 0
    for fire in pending:
        sl = fire.get("stop_loss")
        tp = fire.get("take_profit")
        if sl is None and tp is None:
            skipped += 1
            continue
        sym = str(fire.get("symbol") or "")
        tf = str(fire.get("timeframe") or "4h")
        side = str(fire.get("side") or "BUY")
        fire_id = int(fire["id"])
        bar_close_ms = int(fire.get("bar_close_ts") or 0)
        try:
            df = await client.fetch_klines(sym, tf, limit=kline_limit)
        except Exception as exc:
            logger.warning("outcomes klines %s %s: %s", sym, tf, exc)
            still_open += 1
            continue
        if df is None or df.empty:
            still_open += 1
            continue
        after = pd.Timestamp(bar_close_ms, unit="ms", tz="UTC")
        hit = first_bar_exit(
            df.sort_index(),
            side=side,
            stop_loss=float(sl) if sl is not None else None,
            take_profit=float(tp) if tp is not None else None,
            after=after,
        )
        if hit is None:
            still_open += 1
            continue
        reason, px, exit_ts = hit
        status = STATUS_WIN if reason == "take_profit" else STATUS_LOSS
        await db.resolve_rule_outcome(
            fire_id=fire_id,
            status=status,
            exit_reason=reason,
            exit_price=float(px),
            exit_bar_ts=_bar_ts_ms(exit_ts),
        )
        resolved += 1
    return {
        "pending": len(pending),
        "resolved": resolved,
        "open": still_open,
        "skipped_no_levels": skipped,
    }