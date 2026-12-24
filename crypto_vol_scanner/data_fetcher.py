"""Async OHLCV + ticker fetch via ccxt with concurrency and backoff."""

from __future__ import annotations

import asyncio
import logging
import ccxt.async_support as ccxt_async
import pandas as pd

from crypto_vol_scanner.config import ScannerSettings, settings as default_settings

logger = logging.getLogger(__name__)


class DataFetcher:
    def __init__(self, cfg: ScannerSettings | None = None) -> None:
        self.cfg = cfg or default_settings
        self._exchange: ccxt_async.Exchange | None = None
        self._sem = asyncio.Semaphore(self.cfg.rate_limit_concurrency)

    async def __aenter__(self) -> DataFetcher:
        await self.connect()
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.close()

    async def connect(self) -> None:
        if self._exchange is not None:
            return
        exchange_cls = getattr(ccxt_async, self.cfg.exchange_id)
        self._exchange = exchange_cls(
            {"enableRateLimit": True, "options": {"defaultType": "swap"}},
        )
        if self.cfg.sandbox:
            self._exchange.set_sandbox_mode(True)
        await self._exchange.load_markets()

    async def close(self) -> None:
        if self._exchange is not None:
            await self._exchange.close()
            self._exchange = None

    @property
    def exchange(self) -> ccxt_async.Exchange:
        if self._exchange is None:
            raise RuntimeError("DataFetcher not connected; use async with or connect()")
        return self._exchange

    async def _with_retry(self, coro_factory):
        delay = self.cfg.retry_base_seconds
        last_err: Exception | None = None
        for attempt in range(self.cfg.max_retries):
            try:
                async with self._sem:
                    return await coro_factory()
            except Exception as exc:  # ccxt raises varied types for 429
                last_err = exc
                msg = str(exc).lower()
                if "429" in msg or "rate" in msg or "too many" in msg:
                    await asyncio.sleep(delay)
                    delay = min(delay * 2, 60.0)
                    continue
                raise
        raise last_err or RuntimeError("retry exhausted")

    async def fetch_tickers(self) -> dict[str, dict]:
        await self.connect()
        return await self._with_retry(lambda: self.exchange.fetch_tickers())

    async def fetch_ohlcv(
        self,
        symbol: str,
        timeframe: str,
        limit: int | None = None,
    ) -> pd.DataFrame:
        limit = limit or self.cfg.ohlcv_limit

        async def _fetch():
            rows = await self.exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)
            return rows

        raw = await self._with_retry(_fetch)
        df = pd.DataFrame(raw, columns=["timestamp", "open", "high", "low", "close", "volume"])
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
        df = df.set_index("timestamp").astype(float)
        return df

    async def fetch_many_ohlcv(
        self,
        symbols: list[str],
        timeframe: str,
        limit: int | None = None,
    ) -> dict[str, pd.DataFrame]:
        tasks = [self.fetch_ohlcv(s, timeframe, limit) for s in symbols]

        async def _gather():
            return await asyncio.gather(*tasks, return_exceptions=True)

        results = await _gather()
        out: dict[str, pd.DataFrame] = {}
        for sym, res in zip(symbols, results, strict=True):
            if isinstance(res, Exception):
                logger.warning("ohlcv failed %s: %s", sym, res)
                continue
            out[sym] = res
        return out