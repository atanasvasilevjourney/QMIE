"""Trade log: every scanner entry, then a closed-bar walk-forward.

Entry is the saved signal price. Later bars only. If stop and target
both print on one bar, the stop wins. Signals with no stop and no target
stay in the log as NO_LEVELS — no invented R. This is not an order and
not the frozen TEMA out-of-sample sample.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any, Callable

import pandas as pd

from db import Database
from journal import realized_r
from paper import first_bar_exit

logger = logging.getLogger(__name__)

_RESOLVED = frozenset({"WIN", "LOSS", "NO_LEVELS"})
_TF = {
    "1m": "1m", "3m": "3m", "5m": "5m", "15m": "15m", "30m": "30m",
    "1h": "1h", "60": "1h", "2h": "2h", "4h": "4h", "240": "4h",
    "6h": "6h", "12h": "12h", "1d": "1d", "d": "1d", "1w": "1w",
}


def _tf(raw: Any) -> str:
    key = str(raw or "1h").strip().lower()
    return _TF.get(key, "1h")


def _after(row: dict[str, Any]) -> pd.Timestamp | None:
    raw = row.get("bar_time")
    if raw not in (None, ""):
        try:
            num = float(raw)
            unit = "ms" if num > 10_000_000_000 else "s"
            return pd.Timestamp(int(num), unit=unit, tz="UTC")
        except (TypeError, ValueError):
            try:
                ts = pd.Timestamp(raw)
                if ts.tzinfo is None:
                    ts = ts.tz_localize("UTC")
                return ts
            except (TypeError, ValueError):
                pass
    received = row.get("received_at")
    if not received:
        return None
    try:
        ts = pd.Timestamp(received)
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        return ts
    except (TypeError, ValueError):
        return None


def walk_frame(
    df: pd.DataFrame | None,
    *,
    side: str | None,
    entry: float | None,
    stop: float | None,
    take: float | None,
    after: pd.Timestamp | None,
) -> dict[str, Any]:
    """One signal against a closed OHLCV frame. No orders."""
    if stop is None and take is None:
        return {"status": "NO_LEVELS", "exit_reason": None, "exit_price": None, "exit_bar": None, "r": None, "note": "no stop or target on the signal"}
    if df is None or df.empty:
        return {"status": "NO_BARS", "exit_reason": None, "exit_price": None, "exit_bar": None, "r": None, "note": "no closed bars after the signal"}
    hit = first_bar_exit(
        df,
        side=str(side or ""),
        stop_loss=float(stop) if stop is not None else None,
        take_profit=float(take) if take is not None else None,
        after=after,
    )
    if hit is None:
        return {"status": "OPEN", "exit_reason": None, "exit_price": None, "exit_bar": None, "r": None, "note": "stop and target still ahead"}
    reason, px, ts = hit
    r = None
    if entry is not None:
        r = realized_r(side, float(entry), float(px), float(stop) if stop is not None else None)
    return {
        "status": "WIN" if reason == "take_profit" else "LOSS",
        "exit_reason": reason,
        "exit_price": float(px),
        "exit_bar": str(ts),
        "r": r,
        "note": "closed-bar walk; stop before target on the same bar",
    }


def load_vision_bars(symbol: str, timeframe: str, after: pd.Timestamp | None) -> pd.DataFrame:
    """Daily/hourly archive from the signal bar through today. Empty on failure."""
    from backtest.data_loader import load_klines

    start = date.today() - timedelta(days=14)
    if after is not None and not pd.isna(after):
        start = (after - pd.Timedelta(days=2)).date()
    try:
        return load_klines(symbol, _tf(timeframe), start, date.today())
    except Exception:
        logger.warning("trade log vision load failed %s %s", symbol, timeframe, exc_info=True)
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])


def _summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    resolved = [r for r in rows if r.get("status") in ("WIN", "LOSS") and r.get("r") is not None]
    wins = sum(1 for r in resolved if r["status"] == "WIN")
    losses = len(resolved) - wins
    rs = [float(r["r"]) for r in resolved]
    by: dict[str, list[float]] = {}
    for r in resolved:
        by.setdefault(str(r.get("strategy") or ""), []).append(float(r["r"]))
    return {
        "signals": len(rows),
        "resolved": len(resolved),
        "wins": wins,
        "losses": losses,
        "open": sum(1 for r in rows if r.get("status") == "OPEN"),
        "no_levels": sum(1 for r in rows if r.get("status") == "NO_LEVELS"),
        "no_bars": sum(1 for r in rows if r.get("status") == "NO_BARS"),
        "win_rate": round(wins / len(resolved), 4) if resolved else None,
        "expectancy_r": round(sum(rs) / len(rs), 4) if rs else None,
        "by_strategy": [
            {
                "strategy": name,
                "n": len(vals),
                "expectancy_r": round(sum(vals) / len(vals), 4),
            }
            for name, vals in sorted(by.items())
        ],
    }


def _public_row(row: dict[str, Any], outcome: dict[str, Any] | None = None) -> dict[str, Any]:
    status = (outcome or {}).get("status", row.get("log_status") or "SAVED")
    return {
        "signal_id": int(row["id"]),
        "received_at": row.get("received_at"),
        "strategy": row.get("strategy"),
        "symbol": row.get("symbol"),
        "side": row.get("side"),
        "grade": row.get("grade"),
        "timeframe": _tf(row.get("timeframe")),
        "signal_price": row.get("signal_price"),
        "stop_loss": row.get("stop_loss"),
        "take_profit": row.get("take_profit"),
        "status": status,
        "exit_reason": (outcome or {}).get("exit_reason", row.get("exit_reason")),
        "exit_price": (outcome or {}).get("exit_price", row.get("exit_price")),
        "exit_bar": (outcome or {}).get("exit_bar", row.get("exit_bar")),
        "r": (outcome or {}).get("r", row.get("log_r")),
        "note": (outcome or {}).get("note", row.get("note")),
        "places_orders": False,
    }


async def trade_log_report(db: Database, *, limit: int = 120) -> dict[str, Any]:
    rows = [_public_row(r) for r in await db.entry_signals_for_log(limit)]
    return {
        "places_orders": False,
        "note": "Saved entries. Walk-forward uses later closed bars. Not frozen OOS. Not an order.",
        "summary": _summary(rows),
        "rows": rows,
    }


async def walk_trade_log(
    db: Database,
    *,
    limit: int = 120,
    load_bars: Callable[[str, str, pd.Timestamp | None], pd.DataFrame] | None = None,
) -> dict[str, Any]:
    """Resolve open saved entries. WIN and LOSS stay put."""
    loader = load_bars or load_vision_bars
    signals = await db.entry_signals_for_log(limit)
    frames: dict[tuple[str, str], pd.DataFrame] = {}
    for row in signals:
        status = row.get("log_status")
        if status in _RESOLVED:
            continue
        sym = str(row.get("symbol") or "")
        tf = _tf(row.get("timeframe"))
        after = _after(row)
        key = (sym, tf)
        if key not in frames:
            try:
                frames[key] = loader(sym, tf, after)
            except Exception:
                logger.warning("trade log bars failed %s %s", sym, tf, exc_info=True)
                frames[key] = pd.DataFrame()
        outcome = walk_frame(
            frames[key],
            side=row.get("side"),
            entry=row.get("signal_price"),
            stop=row.get("stop_loss"),
            take=row.get("take_profit"),
            after=after,
        )
        await db.upsert_trade_log(int(row["id"]), **outcome)
    return await trade_log_report(db, limit=limit)
