"""
QMIE — Persistence Layer
========================
Async SQLite (via aiosqlite) for:
  - signals received (scanner alerts)
  - fills (manual journal against those alerts)
  - leftover orders / daily_pnl tables from the broker edition (unused)

Lightweight by design. Swap the URL to Postgres for prod scale.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import aiosqlite

from models import BrokerResponse, OrderIntent, TVSignal

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS signals (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    received_at     TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    strategy        TEXT NOT NULL,
    event           TEXT NOT NULL,
    symbol          TEXT NOT NULL,
    side            TEXT,
    grade           TEXT,
    score           REAL,
    signal_price    REAL,
    stop_loss       REAL,
    take_profit     REAL,
    daily_trend     TEXT,
    funding_rate    REAL,
    raw             TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_signals_symbol_time ON signals(symbol, received_at DESC);

CREATE TABLE IF NOT EXISTS fills (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    signal_id    INTEGER NOT NULL,
    fill_price   REAL NOT NULL,
    size         REAL NOT NULL,
    exit_price   REAL,
    notes        TEXT,
    realized_r   REAL,
    outcome      TEXT NOT NULL,
    pnl          REAL,
    source       TEXT NOT NULL DEFAULT 'manual',
    exit_reason  TEXT,
    FOREIGN KEY (signal_id) REFERENCES signals(id)
);
CREATE INDEX IF NOT EXISTS ix_fills_signal ON fills(signal_id);
CREATE INDEX IF NOT EXISTS ix_fills_outcome ON fills(outcome);

CREATE TABLE IF NOT EXISTS orders (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    submitted_at     TEXT NOT NULL,
    client_order_id  TEXT NOT NULL UNIQUE,
    broker           TEXT NOT NULL,
    symbol           TEXT NOT NULL,
    side             TEXT NOT NULL,
    quantity         REAL NOT NULL,
    price            REAL,
    stop_loss        REAL,
    take_profit      REAL,
    status           TEXT NOT NULL,
    broker_order_id  TEXT,
    error            TEXT,
    raw_request      TEXT,
    raw_response     TEXT
);
CREATE INDEX IF NOT EXISTS ix_orders_broker_time ON orders(broker, submitted_at DESC);

CREATE TABLE IF NOT EXISTS daily_pnl (
    date           TEXT PRIMARY KEY,
    starting_eq    REAL NOT NULL,
    realized_pnl   REAL NOT NULL DEFAULT 0,
    trade_count    INTEGER NOT NULL DEFAULT 0,
    halted         INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS levier_snapshots (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    captured_at  TEXT NOT NULL,
    payload      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_levier_snapshots_time ON levier_snapshots(captured_at DESC);

CREATE TABLE IF NOT EXISTS rule_fires (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    fired_at         TEXT NOT NULL,
    idempotency_key  TEXT NOT NULL UNIQUE,
    rule_id          TEXT NOT NULL,
    symbol           TEXT NOT NULL,
    side             TEXT NOT NULL,
    timeframe        TEXT NOT NULL,
    bar_close_ts     INTEGER NOT NULL,
    signal_price     REAL,
    stop_loss        REAL,
    take_profit      REAL,
    stage            TEXT,
    raw              TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_rule_fires_time ON rule_fires(fired_at DESC);
CREATE INDEX IF NOT EXISTS ix_rule_fires_rule ON rule_fires(rule_id, fired_at DESC);

CREATE TABLE IF NOT EXISTS rule_outcomes (
    fire_id       INTEGER PRIMARY KEY,
    rule_id       TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'OPEN',
    exit_reason   TEXT,
    exit_price    REAL,
    exit_bar_ts   INTEGER,
    resolved_at   TEXT,
    FOREIGN KEY (fire_id) REFERENCES rule_fires(id)
);
CREATE INDEX IF NOT EXISTS ix_rule_outcomes_rule ON rule_outcomes(rule_id, status);

CREATE TABLE IF NOT EXISTS rule_scan_profile (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    updated_at TEXT NOT NULL,
    payload    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS flow_snapshots (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    captured_at   TEXT NOT NULL,
    symbol        TEXT NOT NULL,
    timeframe     TEXT NOT NULL,
    bar_close_ts  INTEGER NOT NULL,
    payload       TEXT NOT NULL,
    UNIQUE(symbol, timeframe, bar_close_ts)
);
CREATE INDEX IF NOT EXISTS ix_flow_snapshots_tf ON flow_snapshots(timeframe, captured_at DESC);

CREATE TABLE IF NOT EXISTS levier_gainer_stats (
    symbol          TEXT NOT NULL,
    gainer_day      TEXT NOT NULL,
    yday_pct        REAL,
    entry_price     REAL,
    fwd_ret_pct     REAL,
    first_seen_at   TEXT NOT NULL,
    last_updated_at TEXT NOT NULL,
    PRIMARY KEY (symbol, gainer_day)
);

CREATE TABLE IF NOT EXISTS trade_log (
    signal_id    INTEGER PRIMARY KEY,
    status       TEXT NOT NULL,
    exit_reason  TEXT,
    exit_price   REAL,
    exit_bar     TEXT,
    r            REAL,
    walked_at    TEXT,
    note         TEXT,
    FOREIGN KEY (signal_id) REFERENCES signals(id)
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    def __init__(self, url: str):
        if not url.startswith("sqlite"):
            raise ValueError("Only sqlite URLs supported in this build")
        # parse path from `sqlite+aiosqlite:///./data/qmie.db`
        path = url.split(":///")[-1]
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = path

    async def init(self) -> None:
        async with aiosqlite.connect(self.path) as db:
            await db.executescript(SCHEMA)
            await self._migrate(db)
            await db.commit()

    async def _migrate(self, db: aiosqlite.Connection) -> None:
        """Add columns that CREATE TABLE IF NOT EXISTS will not alter."""
        async with db.execute("PRAGMA table_info(signals)") as cur:
            cols = {row[1] for row in await cur.fetchall()}
        if "daily_trend" not in cols:
            await db.execute("ALTER TABLE signals ADD COLUMN daily_trend TEXT")
        if "funding_rate" not in cols:
            await db.execute("ALTER TABLE signals ADD COLUMN funding_rate REAL")
        if "discord_message_id" not in cols:
            await db.execute("ALTER TABLE signals ADD COLUMN discord_message_id TEXT")
        if "discord_channel_id" not in cols:
            await db.execute("ALTER TABLE signals ADD COLUMN discord_channel_id TEXT")
        async with db.execute("PRAGMA table_info(fills)") as cur:
            fill_cols = {row[1] for row in await cur.fetchall()}
        if "pnl" not in fill_cols:
            await db.execute("ALTER TABLE fills ADD COLUMN pnl REAL")
        if "source" not in fill_cols:
            await db.execute("ALTER TABLE fills ADD COLUMN source TEXT NOT NULL DEFAULT 'manual'")
        if "exit_reason" not in fill_cols:
            await db.execute("ALTER TABLE fills ADD COLUMN exit_reason TEXT")

    async def health_check(self) -> bool:
        try:
            async with aiosqlite.connect(self.path) as db:
                async with db.execute("SELECT 1") as cur:
                    row = await cur.fetchone()
                    return row is not None
        except Exception as e:
            logger.error("DB health check failed: %s", e)
            return False

    # ─── Signals ─────────────────────────────────────────────────────────
    async def insert_signal(self, sig: TVSignal) -> int:
        now = _now()
        daily_trend = getattr(sig, "daily_trend", None)
        funding_rate = getattr(sig, "funding_rate", None)
        async with aiosqlite.connect(self.path) as db:
            cur = await db.execute(
                """
                INSERT OR IGNORE INTO signals
                (received_at, idempotency_key, strategy, event, symbol, side,
                 grade, score, signal_price, stop_loss, take_profit,
                 daily_trend, funding_rate, raw)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (now, sig.idempotency_key, sig.strategy, sig.event.value,
                 sig.symbol, sig.side.value if sig.side else None,
                 sig.grade.value if sig.grade else None, sig.score,
                 sig.signal_price, sig.stop_loss, sig.take_profit,
                 daily_trend, funding_rate,
                 json.dumps(sig.model_dump(mode="json"))),
            )
            await db.commit()
            rid = cur.lastrowid or 0
            if rid:
                return rid
            async with db.execute(
                "SELECT id FROM signals WHERE idempotency_key = ?",
                (sig.idempotency_key,),
            ) as found:
                existing = await found.fetchone()
            return int(existing[0]) if existing else 0

    async def get_signal(self, signal_id: int) -> Optional[dict[str, Any]]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM signals WHERE id = ?", (signal_id,)
            ) as cur:
                row = await cur.fetchone()
                return dict(row) if row else None

    async def update_signal_discord_delivery(
        self,
        signal_id: int,
        *,
        message_id: str,
        channel_id: str,
    ) -> None:
        if not signal_id or not message_id:
            return
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                UPDATE signals
                SET discord_message_id = ?, discord_channel_id = ?
                WHERE id = ?
                """,
                (message_id, channel_id or None, signal_id),
            )
            await db.commit()

    async def recent_signals(self, limit: int = 50) -> list[dict]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM signals ORDER BY id DESC LIMIT ?", (limit,)
            ) as cur:
                rows = await cur.fetchall()
                return [dict(r) for r in rows]

    async def entry_signals_for_log(self, limit: int = 120) -> list[dict[str, Any]]:
        """Scanner entries only. Paper EXIT rows are not a new trade."""
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                """
                SELECT s.id, s.received_at, s.strategy, s.event, s.symbol, s.side,
                       s.grade, s.signal_price, s.stop_loss, s.take_profit,
                       json_extract(s.raw, '$.timeframe') AS timeframe,
                       json_extract(s.raw, '$.bar_time') AS bar_time,
                       t.status AS log_status, t.exit_reason, t.exit_price,
                       t.exit_bar, t.r AS log_r, t.walked_at, t.note
                FROM signals s
                LEFT JOIN trade_log t ON t.signal_id = s.id
                WHERE lower(COALESCE(s.event, '')) NOT IN ('exit', 'close')
                  AND COALESCE(s.strategy, '') != 'QMIE-Paper'
                ORDER BY s.id DESC
                LIMIT ?
                """,
                (limit,),
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]

    async def upsert_trade_log(
        self,
        signal_id: int,
        *,
        status: str,
        exit_reason: str | None = None,
        exit_price: float | None = None,
        exit_bar: str | None = None,
        r: float | None = None,
        note: str | None = None,
    ) -> None:
        now = _now()
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO trade_log
                    (signal_id, status, exit_reason, exit_price, exit_bar, r, walked_at, note)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(signal_id) DO UPDATE SET
                    status = excluded.status,
                    exit_reason = excluded.exit_reason,
                    exit_price = excluded.exit_price,
                    exit_bar = excluded.exit_bar,
                    r = excluded.r,
                    walked_at = excluded.walked_at,
                    note = excluded.note
                """,
                (signal_id, status, exit_reason, exit_price, exit_bar, r, now, note),
            )
            await db.commit()

    # ─── Rule engine ledger ───────────────────────────────────────────────
    async def insert_rule_fire(
        self,
        *,
        idempotency_key: str,
        rule_id: str,
        symbol: str,
        side: str,
        timeframe: str,
        bar_close_ts: int,
        signal_price: float | None,
        stop_loss: float | None,
        take_profit: float | None,
        stage: str | None,
        raw: str,
    ) -> tuple[int, bool]:
        """Returns (id, inserted). inserted False if duplicate key."""
        now = _now()
        async with aiosqlite.connect(self.path) as db:
            cur = await db.execute(
                """
                INSERT OR IGNORE INTO rule_fires
                (fired_at, idempotency_key, rule_id, symbol, side, timeframe,
                 bar_close_ts, signal_price, stop_loss, take_profit, stage, raw)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now, idempotency_key, rule_id, symbol, side, timeframe,
                    bar_close_ts, signal_price, stop_loss, take_profit, stage, raw,
                ),
            )
            await db.commit()
            if cur.rowcount and cur.lastrowid:
                return int(cur.lastrowid), True
            return 0, False

    async def count_rule_fires(self, rule_id: str) -> int:
        async with aiosqlite.connect(self.path) as db:
            async with db.execute(
                "SELECT COUNT(*) FROM rule_fires WHERE rule_id = ?", (rule_id,),
            ) as cur:
                row = await cur.fetchone()
                return int(row[0]) if row else 0

    async def recent_rule_fires(self, limit: int = 80) -> list[dict[str, Any]]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                """
                SELECT f.*, o.status AS outcome_status, o.exit_reason, o.exit_price,
                       o.exit_bar_ts, o.resolved_at AS outcome_resolved_at
                FROM rule_fires f
                LEFT JOIN rule_outcomes o ON o.fire_id = f.id
                ORDER BY f.id DESC LIMIT ?
                """,
                (limit,),
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]

    async def count_rule_resolved_matches(self, rule_id: str) -> int:
        async with aiosqlite.connect(self.path) as db:
            async with db.execute(
                """
                SELECT COUNT(*) FROM rule_outcomes
                WHERE rule_id = ? AND status IN ('WIN', 'LOSS')
                """,
                (rule_id,),
            ) as cur:
                row = await cur.fetchone()
                return int(row[0]) if row else 0

    async def upsert_rule_outcome_open(self, *, fire_id: int, rule_id: str) -> None:
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT OR IGNORE INTO rule_outcomes (fire_id, rule_id, status)
                VALUES (?, ?, 'OPEN')
                """,
                (fire_id, rule_id),
            )
            await db.commit()

    async def resolve_rule_outcome(
        self,
        *,
        fire_id: int,
        status: str,
        exit_reason: str,
        exit_price: float,
        exit_bar_ts: int,
    ) -> None:
        now = _now()
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                UPDATE rule_outcomes
                SET status = ?, exit_reason = ?, exit_price = ?, exit_bar_ts = ?,
                    resolved_at = ?
                WHERE fire_id = ? AND status = 'OPEN'
                """,
                (status, exit_reason, exit_price, exit_bar_ts, now, fire_id),
            )
            await db.commit()

    async def open_rule_fires_for_outcomes(self, *, limit: int = 40) -> list[dict[str, Any]]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                """
                SELECT f.*
                FROM rule_fires f
                LEFT JOIN rule_outcomes o ON o.fire_id = f.id
                WHERE o.fire_id IS NULL OR o.status = 'OPEN'
                ORDER BY f.id ASC
                LIMIT ?
                """,
                (limit,),
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]

    async def get_rule_scan_profile(self) -> dict[str, Any] | None:
        async with aiosqlite.connect(self.path) as db:
            async with db.execute(
                "SELECT payload FROM rule_scan_profile WHERE id = 1",
            ) as cur:
                row = await cur.fetchone()
        if not row:
            return None
        try:
            return json.loads(row[0])
        except (TypeError, json.JSONDecodeError):
            return None

    async def save_rule_scan_profile(self, payload: dict[str, Any]) -> None:
        now = _now()
        raw = json.dumps(payload)
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT INTO rule_scan_profile (id, updated_at, payload)
                VALUES (1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET updated_at = excluded.updated_at,
                    payload = excluded.payload
                """,
                (now, raw),
            )
            await db.commit()

    async def insert_flow_snapshots(
        self,
        rows: list[dict[str, Any]],
        *,
        timeframe: str,
        bar_close_ts: int,
    ) -> int:
        now = _now()
        n = 0
        async with aiosqlite.connect(self.path) as db:
            for row in rows:
                sym = str(row.get("symbol") or "")
                if not sym:
                    continue
                cur = await db.execute(
                    """
                    INSERT OR IGNORE INTO flow_snapshots
                    (captured_at, symbol, timeframe, bar_close_ts, payload)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (now, sym, timeframe, bar_close_ts, json.dumps(row)),
                )
                if cur.rowcount:
                    n += 1
            await db.commit()
        return n

    async def latest_flow_snapshots(self, timeframe: str, limit: int = 40) -> list[dict[str, Any]]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                """
                SELECT payload, captured_at, bar_close_ts FROM flow_snapshots
                WHERE timeframe = ?
                ORDER BY bar_close_ts DESC, id DESC
                LIMIT ?
                """,
                (timeframe, limit * 4),
            ) as cur:
                raw = [dict(r) for r in await cur.fetchall()]
        seen: set[str] = set()
        out: list[dict[str, Any]] = []
        for rec in raw:
            try:
                row = json.loads(rec["payload"])
            except (TypeError, json.JSONDecodeError):
                continue
            sym = str(row.get("symbol") or "")
            if not sym or sym in seen:
                continue
            seen.add(sym)
            row["snapshot_captured_at"] = rec["captured_at"]
            row["snapshot_bar_close_ts"] = rec["bar_close_ts"]
            out.append(row)
            if len(out) >= limit:
                break
        return out

    async def rule_outcome_stats(self) -> list[dict[str, Any]]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                """
                SELECT rule_id,
                       SUM(CASE WHEN status = 'WIN' THEN 1 ELSE 0 END) AS wins,
                       SUM(CASE WHEN status = 'LOSS' THEN 1 ELSE 0 END) AS losses,
                       SUM(CASE WHEN status = 'OPEN' THEN 1 ELSE 0 END) AS opens
                FROM rule_outcomes
                GROUP BY rule_id
                ORDER BY rule_id
                """
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]

    # ─── LeveriScan persistence ───────────────────────────────────────────────
    async def insert_levier_snapshot(self, payload_json: str) -> int:
        now = _now()
        async with aiosqlite.connect(self.path) as db:
            cur = await db.execute(
                "INSERT INTO levier_snapshots (captured_at, payload) VALUES (?, ?)",
                (now, payload_json),
            )
            await db.commit()
            return int(cur.lastrowid or 0)

    async def upsert_levier_gainer(
        self,
        *,
        symbol: str,
        gainer_day: str,
        yday_pct: float,
        entry_price: float,
        fwd_ret_pct: float,
        first_seen_at: str,
        last_updated_at: str,
    ) -> None:
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT OR IGNORE INTO levier_gainer_stats
                (symbol, gainer_day, yday_pct, entry_price, fwd_ret_pct,
                 first_seen_at, last_updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    symbol, gainer_day, yday_pct, entry_price, fwd_ret_pct,
                    first_seen_at, last_updated_at,
                ),
            )
            await db.commit()

    async def update_levier_gainer_fwd(
        self, symbol: str, gainer_day: str, fwd_ret_pct: float, last_updated_at: str,
    ) -> None:
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                UPDATE levier_gainer_stats
                   SET fwd_ret_pct = ?, last_updated_at = ?
                 WHERE symbol = ? AND gainer_day = ?
                """,
                (fwd_ret_pct, last_updated_at, symbol, gainer_day),
            )
            await db.commit()

    async def list_levier_gainers(self, limit: int = 100) -> list[dict]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                """
                SELECT * FROM levier_gainer_stats
                ORDER BY gainer_day DESC, yday_pct DESC
                LIMIT ?
                """,
                (limit,),
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]

    # ─── Fills (manual journal) ──────────────────────────────────────────
    async def insert_fill(
        self,
        *,
        signal_id: int,
        fill_price: float,
        size: float,
        exit_price: Optional[float],
        notes: Optional[str],
        realized_r: Optional[float],
        outcome: str,
        pnl: Optional[float] = None,
        source: str = "manual",
        exit_reason: Optional[str] = None,
    ) -> dict[str, Any]:
        now = _now()
        async with aiosqlite.connect(self.path) as db:
            cur = await db.execute(
                """
                INSERT INTO fills
                (created_at, updated_at, signal_id, fill_price, size,
                 exit_price, notes, realized_r, outcome, pnl, source, exit_reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (now, now, signal_id, fill_price, size,
                 exit_price, notes, realized_r, outcome, pnl, source, exit_reason),
            )
            await db.commit()
            fill_id = cur.lastrowid or 0
        row = await self.get_fill(fill_id)
        return row or {"id": fill_id}

    async def get_fill(self, fill_id: int) -> Optional[dict[str, Any]]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM fills WHERE id = ?", (fill_id,)
            ) as cur:
                row = await cur.fetchone()
                return dict(row) if row else None

    async def update_fill_exit(
        self,
        fill_id: int,
        *,
        exit_price: float,
        realized_r: Optional[float],
        outcome: str,
        notes: Optional[str],
        pnl: Optional[float] = None,
        exit_reason: Optional[str] = None,
    ) -> dict[str, Any]:
        now = _now()
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                UPDATE fills
                   SET updated_at = ?, exit_price = ?, realized_r = ?,
                       outcome = ?, notes = ?, pnl = ?, exit_reason = ?
                 WHERE id = ?
                """,
                (now, exit_price, realized_r, outcome, notes, pnl, exit_reason, fill_id),
            )
            await db.commit()
        row = await self.get_fill(fill_id)
        return row or {"id": fill_id}

    async def fills_for_symbol(self, symbol: str, limit: int = 200) -> list[dict[str, Any]]:
        """Journal/paper fills for one USDT-perp, oldest first (chart marks)."""
        symbol = (symbol or "").upper()
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                """
                SELECT f.*, s.symbol, s.side, s.grade, s.strategy, s.event,
                       s.stop_loss, s.take_profit, s.signal_price,
                       json_extract(s.raw, '$.timeframe') AS timeframe,
                       json_extract(s.raw, '$.bar_time') AS bar_time
                FROM fills f
                JOIN signals s ON s.id = f.signal_id
                WHERE s.symbol = ?
                ORDER BY f.id ASC
                LIMIT ?
                """,
                (symbol, limit),
            ) as cur:
                rows = await cur.fetchall()
                return [dict(r) for r in rows]

    async def recent_fills(self, limit: int = 50) -> list[dict[str, Any]]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                """
                SELECT f.*, s.symbol, s.side, s.grade, s.strategy, s.event,
                       s.stop_loss, s.take_profit, s.signal_price,
                       json_extract(s.raw, '$.timeframe') AS timeframe,
                       json_extract(s.raw, '$.bar_time') AS bar_time
                FROM fills f
                JOIN signals s ON s.id = f.signal_id
                ORDER BY f.id DESC
                LIMIT ?
                """,
                (limit,),
            ) as cur:
                rows = await cur.fetchall()
                return [dict(r) for r in rows]

    async def fill_for_signal(self, signal_id: int) -> Optional[dict[str, Any]]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM fills WHERE signal_id = ? ORDER BY id ASC LIMIT 1",
                (signal_id,),
            ) as cur:
                row = await cur.fetchone()
                return dict(row) if row else None

    async def open_fills(self) -> list[dict[str, Any]]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                """
                SELECT f.*, s.symbol, s.side, s.grade, s.strategy, s.event,
                       s.stop_loss, s.take_profit, s.signal_price,
                       json_extract(s.raw, '$.timeframe') AS timeframe,
                       json_extract(s.raw, '$.bar_time') AS bar_time
                FROM fills f
                JOIN signals s ON s.id = f.signal_id
                WHERE f.outcome = 'OPEN'
                ORDER BY f.id ASC
                """
            ) as cur:
                rows = await cur.fetchall()
                return [dict(r) for r in rows]

    async def entry_signals_without_fill(self) -> list[dict[str, Any]]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                """
                SELECT s.*
                FROM signals s
                LEFT JOIN fills f ON f.signal_id = s.id
                WHERE f.id IS NULL
                  AND lower(s.event) = 'entry'
                  AND ifnull(s.strategy, '') != 'QMIE-Paper'
                ORDER BY s.id ASC
                """
            ) as cur:
                rows = await cur.fetchall()
                return [dict(r) for r in rows]

    async def journal_stats(self, *, grades: tuple[str, ...] | None = None) -> dict[str, Any]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            sql = """
                SELECT f.outcome, f.realized_r, f.pnl, s.grade,
                       ifnull(f.source, 'manual') AS source,
                       json_extract(s.raw, '$.timeframe') AS timeframe
                FROM fills f
                JOIN signals s ON s.id = f.signal_id
                """
            params: list[Any] = []
            if grades:
                placeholders = ",".join("?" * len(grades))
                sql += f" WHERE s.grade IN ({placeholders})"
                params.extend(grades)
            async with db.execute(sql, params) as cur:
                rows = [dict(r) for r in await cur.fetchall()]

        closed = [r for r in rows if r.get("outcome") not in (None, "OPEN")]
        wins = [r for r in closed if r.get("outcome") == "WIN"]
        win_pct = round(100.0 * len(wins) / len(closed), 1) if closed else 0.0
        r_vals = [float(r["realized_r"]) for r in closed if r.get("realized_r") is not None]
        avg_r = round(sum(r_vals) / len(r_vals), 3) if r_vals else None
        pnls = [float(r["pnl"]) for r in closed if r.get("pnl") is not None]
        sum_pnl = round(sum(pnls), 4) if pnls else None

        def _norm_tf(raw: Any) -> str:
            t = str(raw or "").strip().lower()
            return t if t else "unknown"

        paper_closed = [r for r in closed if str(r.get("source") or "manual") == "paper"]
        manual_closed = [r for r in closed if str(r.get("source") or "manual") != "paper"]
        by_source = {"paper": len(paper_closed), "manual": len(manual_closed)}
        by_timeframe: dict[str, int] = {}
        for r in closed:
            tf = _norm_tf(r.get("timeframe"))
            by_timeframe[tf] = by_timeframe.get(tf, 0) + 1
        manual_4h = sum(
            1
            for r in manual_closed
            if _norm_tf(r.get("timeframe")) in ("4h", "4hour", "240")
        )
        return {
            "fills": len(rows),
            "closed": len(closed),
            "wins": len(wins),
            "losses": len(closed) - len(wins),
            "win_pct": win_pct,
            "avg_realized_r": avg_r,
            "sum_pnl": sum_pnl,
            "grades": list(grades) if grades else "all",
            "by_source": by_source,
            "by_timeframe": by_timeframe,
            "manual_4h_closed": manual_4h,
            "pooled": True,
            "oos_edge": "4h A/A+ OOS 49.1% / E[R] +0.309 — not this mix",
        }

    # ─── Orders (unused in scanner edition; kept for schema compatibility) ─
    async def insert_order(self, intent: OrderIntent, status: str) -> None:
        now = _now()
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                INSERT OR REPLACE INTO orders
                (submitted_at, client_order_id, broker, symbol, side, quantity,
                 price, stop_loss, take_profit, status, raw_request)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (now, intent.client_order_id, intent.broker, intent.symbol,
                 intent.side.value, intent.quantity, intent.price,
                 intent.stop_loss, intent.take_profit, status,
                 json.dumps(intent.model_dump(mode="json"))),
            )
            await db.commit()

    async def update_order_response(self, resp: BrokerResponse) -> None:
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """
                UPDATE orders
                   SET status = ?, broker_order_id = ?, error = ?, raw_response = ?
                 WHERE client_order_id = ?
                """,
                (resp.status.value, resp.broker_order_id, resp.error,
                 json.dumps(resp.model_dump(mode="json")), resp.client_order_id),
            )
            await db.commit()

    # ─── Daily PnL (unused in scanner edition) ───────────────────────────
    async def get_or_create_today(self, starting_eq: float) -> dict[str, Any]:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM daily_pnl WHERE date = ?", (today,)
            ) as cur:
                row = await cur.fetchone()
                if row:
                    return dict(row)
            await db.execute(
                "INSERT INTO daily_pnl (date, starting_eq) VALUES (?, ?)",
                (today, starting_eq),
            )
            await db.commit()
            return {"date": today, "starting_eq": starting_eq,
                    "realized_pnl": 0.0, "trade_count": 0, "halted": 0}

    async def update_today(self, *, pnl_delta: float = 0.0,
                           trade_inc: int = 0, halt: bool | None = None) -> None:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        async with aiosqlite.connect(self.path) as db:
            sets, args = [], []
            if pnl_delta:
                sets.append("realized_pnl = realized_pnl + ?"); args.append(pnl_delta)
            if trade_inc:
                sets.append("trade_count = trade_count + ?"); args.append(trade_inc)
            if halt is not None:
                sets.append("halted = ?"); args.append(1 if halt else 0)
            if not sets:
                return
            args.append(today)
            await db.execute(
                f"UPDATE daily_pnl SET {', '.join(sets)} WHERE date = ?", args,
            )
            await db.commit()
