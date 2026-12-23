"""
QMIE — Symbol Universe
======================
Resolves the list of symbols to scan on each pass.

Strategy:
  * Always include the static `SCAN_SYMBOLS` env list.
  * Optionally union with top-N by 24h volume (≥ min quote volume).
  * Refreshes the auto list at most every `refresh_sec`.
"""
from __future__ import annotations

import logging
import time
from typing import Optional

from .exchange_clients import ExchangeClient
from .market_data_cache import as_binance_client

logger = logging.getLogger(__name__)


class SymbolUniverse:
    def __init__(
        self,
        client: ExchangeClient,
        *,
        static_symbols: list[str],
        auto_top_n: int = 0,
        min_quote_volume: float = 0.0,
        refresh_sec: int = 3600,
        binance_tradfi_categories: Optional[set[str]] = None,
    ):
        self.client = client
        self.static = [s.upper().replace(".P", "") for s in static_symbols]
        self.auto_top_n = auto_top_n
        self.min_quote_volume = min_quote_volume
        self.refresh_sec = refresh_sec
        self.binance_tradfi_categories = set(binance_tradfi_categories or ())

        self._cached: list[str] = []
        self._last_refresh: float = 0.0
        self._tradfi_cached: list[str] = []
        self._tradfi_last_refresh: float = 0.0

    async def _tradfi_symbols(self) -> list[str]:
        cats = self.binance_tradfi_categories
        if not cats or as_binance_client(self.client) is None:
            return []
        stale = (time.time() - self._tradfi_last_refresh) > self.refresh_sec
        if stale or not self._tradfi_cached:
            try:
                picked = await self.client.fetch_tradfi_symbols(cats)
                self._tradfi_cached = picked
                self._tradfi_last_refresh = time.time()
                logger.info(
                    "TradFi universe refreshed: %d symbols (%s)",
                    len(picked), ",".join(sorted(cats)),
                )
            except Exception as e:
                logger.warning(
                    "TradFi universe refresh failed: %s (using last cache)",
                    e,
                )
        return list(self._tradfi_cached)

    async def get(self) -> list[str]:
        """Return the unique, ordered symbol set for this scan pass."""
        tradfi = await self._tradfi_symbols()

        # Static + TradFi only
        if self.auto_top_n <= 0:
            return list(dict.fromkeys([*self.static, *tradfi]))

        if (time.time() - self._last_refresh) > self.refresh_sec or not self._cached:
            try:
                top = await self.client.fetch_top_volume_symbols(
                    top_n=self.auto_top_n,
                    min_quote_volume=self.min_quote_volume,
                )
                self._cached = top
                self._last_refresh = time.time()
                logger.info("Universe refreshed: %d auto + %d static",
                            len(top), len(self.static))
            except Exception as e:
                logger.warning("Universe auto-refresh failed: %s "
                               "(falling back to last cache)", e)

        # Static first (priority), then TradFi, then auto volume list
        merged = list(dict.fromkeys([*self.static, *tradfi, *self._cached]))
        return merged
