from __future__ import annotations

import asyncio
import logging
from typing import Any

from rule_engine.config import RuleEngineConfig
from rule_engine.engine import scan_panels
from scanner.exchange_clients import ExchangeClient

logger = logging.getLogger(__name__)


async def fetch_panels(
    client: ExchangeClient,
    symbols: list[str],
    *,
    timeframe: str,
    limit: int,
    concurrency: int = 8,
) -> dict[str, Any]:
    sem = asyncio.Semaphore(concurrency)
    panels: dict[str, Any] = {}

    async def one(sym: str) -> None:
        async with sem:
            try:
                df = await client.fetch_klines(sym, timeframe, limit=limit)
                if df is not None and len(df) > 0:
                    panels[sym] = df
            except Exception as exc:
                logger.debug("rule_engine klines %s: %s", sym, exc)

    await asyncio.gather(*(one(s) for s in symbols))
    return panels


async def build_rule_screener(
    client: ExchangeClient,
    symbols: list[str],
    *,
    timeframe: str,
    cfg: RuleEngineConfig,
    max_symbols: int | None = None,
) -> dict[str, Any]:
    cap = max_symbols or cfg.universe.max_symbols_per_pass
    uniq = list(dict.fromkeys(symbols))[:cap]
    panels = await fetch_panels(
        client,
        uniq,
        timeframe=timeframe,
        limit=cfg.scan.kline_limit,
    )
    body = scan_panels(panels, timeframe=timeframe, cfg=cfg)
    body["data_source"] = client.name
    body["symbols_scanned"] = len(panels)
    body["symbols_requested"] = len(uniq)
    return body