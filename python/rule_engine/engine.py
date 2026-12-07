from __future__ import annotations

import logging
from typing import Any

import pandas as pd

from rule_engine.config import RuleEngineConfig
from rule_engine.registry import rules_for_timeframe
from rule_engine.models import RuleSignal

logger = logging.getLogger(__name__)


def evaluate_symbol(
    df: pd.DataFrame,
    *,
    symbol: str,
    timeframe: str,
    cfg: RuleEngineConfig,
    htf_df: pd.DataFrame | None = None,
) -> list[RuleSignal]:
    """Run all enabled rules for one symbol on one closed-bar frame."""
    if df is None or len(df) < cfg.scan.min_bars:
        return []
    rules = rules_for_timeframe(timeframe, cfg.rules_enabled)
    hits: list[RuleSignal] = []
    for rule in rules:
        params = dict(cfg.params.get(rule.rule_id) or {})
        try:
            sig = rule.evaluate(
                df.sort_index(),
                symbol=symbol,
                timeframe=timeframe,
                params=params,
                min_bars=cfg.scan.min_bars,
                htf_df=htf_df,
            )
            if sig is not None:
                hits.append(sig)
        except Exception as exc:
            logger.debug("rule %s %s %s: %s", rule.rule_id, symbol, timeframe, exc)
    return hits


def scan_panels(
    panels: dict[str, pd.DataFrame],
    *,
    timeframe: str,
    cfg: RuleEngineConfig,
    htf_panels: dict[str, pd.DataFrame] | None = None,
) -> dict[str, Any]:
    """Scan many symbols (already-fetched klines)."""
    rows: list[dict[str, Any]] = []
    htf_panels = htf_panels or {}
    for sym, df in panels.items():
        for sig in evaluate_symbol(
            df,
            symbol=sym,
            timeframe=timeframe,
            cfg=cfg,
            htf_df=htf_panels.get(sym),
        ):
            rows.append(sig.as_row())
    rows.sort(key=lambda r: (r["rule_id"], r["symbol"]))
    return {
        "places_orders": False,
        "timeframe": timeframe,
        "rule_count": len(cfg.rules_enabled),
        "hit_count": len(rows),
        "rows": rows,
    }


def catalog_payload() -> list[dict[str, Any]]:
    from rule_engine.registry import list_rules

    out = []
    for rule in list_rules():
        c = rule.catalog()
        out.append(
            {
                "rule_id": rule.rule_id,
                "name": rule.name,
                "timeframes": list(rule.timeframes),
                **c,
            }
        )
    return out