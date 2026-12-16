"""Bar-by-bar replay of one ``RuleStrategy`` on closed OHLCV. No orders."""
from __future__ import annotations

from typing import Any

import pandas as pd

from paper import first_bar_exit
from rule_engine.models import RuleStage
from rule_engine.protocol import RuleStrategy


def _r_multiple(side: str, entry: float, stop: float | None, exit_px: float) -> float | None:
    if stop is None or entry == stop:
        return None
    risk = abs(entry - stop)
    if risk <= 0:
        return None
    if side.upper() == "BUY":
        return (exit_px - entry) / risk
    return (entry - exit_px) / risk


def walk_rule(
    df: pd.DataFrame,
    rule: RuleStrategy,
    *,
    symbol: str,
    timeframe: str,
    params: dict[str, Any] | None = None,
    min_bars: int = 80,
) -> dict[str, Any]:
    """One position at a time. Next entry only after SL/TP resolves."""
    params = params or {}
    frame = df.sort_index()
    trades: list[dict[str, Any]] = []
    i = min_bars
    n = len(frame)
    while i < n - 1:
        window = frame.iloc[: i + 1]
        sig = rule.evaluate(
            window,
            symbol=symbol,
            timeframe=timeframe,
            params=params,
            min_bars=min_bars,
        )
        if sig is None or sig.stage != RuleStage.TRIGGERED:
            i += 1
            continue
        hit = first_bar_exit(
            frame,
            side=sig.side,
            stop_loss=sig.stop_loss,
            take_profit=sig.take_profit,
            after=frame.index[i],
        )
        entry = float(sig.signal_price)
        if hit is None:
            trades.append({
                "status": "OPEN",
                "side": sig.side,
                "entry": entry,
                "bar": str(frame.index[i]),
            })
            break
        reason, px, ts = hit
        loc = frame.index.get_loc(ts)
        exit_i = int(loc) if isinstance(loc, (int, float)) else int(loc.start)
        r_mult = _r_multiple(sig.side, entry, sig.stop_loss, float(px))
        trades.append({
            "status": "WIN" if reason == "take_profit" else "LOSS",
            "side": sig.side,
            "entry": entry,
            "exit": float(px),
            "exit_reason": reason,
            "r": None if r_mult is None else round(r_mult, 3),
            "bar": str(frame.index[i]),
            "exit_bar": str(ts),
        })
        i = exit_i + 1

    wins = sum(1 for t in trades if t["status"] == "WIN")
    losses = sum(1 for t in trades if t["status"] == "LOSS")
    resolved = wins + losses
    rs = [t["r"] for t in trades if t.get("r") is not None]
    return {
        "places_orders": False,
        "rule_id": rule.rule_id,
        "symbol": symbol,
        "timeframe": timeframe,
        "trades": len(trades),
        "wins": wins,
        "losses": losses,
        "open": sum(1 for t in trades if t["status"] == "OPEN"),
        "win_rate": round(wins / resolved, 4) if resolved else None,
        "expectancy_r": round(sum(rs) / len(rs), 4) if rs else None,
        "sample": trades[:12],
        "note": "Same evaluate() as live. One trade at a time. Not TEMA W_*.",
    }
