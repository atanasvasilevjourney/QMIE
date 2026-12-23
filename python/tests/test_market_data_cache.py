"""Tests for bar-close kline cache and funding TTL."""
from __future__ import annotations

from unittest.mock import AsyncMock

import pandas as pd
import pytest

from scanner.exchange_clients import ExchangeClient
from scanner.market_data_cache import CachedMarketDataClient, as_binance_client


def _make_df(n: int = 5, start_ts: int = 1_704_067_200_000) -> pd.DataFrame:
    idx = pd.to_datetime(
        [start_ts + i * 3_600_000 for i in range(n)], unit="ms", utc=True,
    )
    return pd.DataFrame(
        {
            "open": [100.0] * n,
            "high": [101.0] * n,
            "low": [99.0] * n,
            "close": [100.5 + i for i in range(n)],
            "volume": [10.0] * n,
        },
        index=idx,
    )


class _StubClient(ExchangeClient):
    name = "stub"

    def __init__(self) -> None:
        self.kline_calls: list[tuple[str, str, int]] = []
        self.funding_calls: list[str] = []

    async def fetch_klines(self, symbol: str, timeframe: str, limit: int = 300):
        self.kline_calls.append((symbol.upper(), timeframe.lower(), limit))
        return _make_df(min(limit, 10))

    async def fetch_top_volume_symbols(self, *, top_n: int, min_quote_volume: float):
        return []

    async def fetch_premium_index(self, symbol: str) -> dict:
        sym = symbol.upper()
        self.funding_calls.append(sym)
        return {"lastFundingRate": 0.0001, "symbol": sym}

    async def close(self) -> None:
        pass


@pytest.mark.asyncio
async def test_kline_cache_hit_same_bar():
    inner = _StubClient()
    wrapped = CachedMarketDataClient(inner)
    df1 = await wrapped.fetch_klines("BTCUSDT", "1h", limit=300)
    df2 = await wrapped.fetch_klines("BTCUSDT", "1h", limit=300)
    assert len(df1) == len(df2)
    assert len(inner.kline_calls) == 1
    assert wrapped.cache_stats["kline_hits"] == 1


@pytest.mark.asyncio
async def test_kline_coalesce_concurrent():
    inner = _StubClient()

    async def slow_fetch(symbol, timeframe, limit=300):
        inner.kline_calls.append((symbol.upper(), timeframe.lower(), limit))
        import asyncio

        await asyncio.sleep(0.05)
        return _make_df(10)

    inner.fetch_klines = slow_fetch  # type: ignore[method-assign]
    wrapped = CachedMarketDataClient(inner)
    import asyncio

    await asyncio.gather(
        wrapped.fetch_klines("ETHUSDT", "4h", 200),
        wrapped.fetch_klines("ETHUSDT", "4h", 200),
    )
    assert len(inner.kline_calls) == 1


@pytest.mark.asyncio
async def test_funding_cache_ttl():
    inner = _StubClient()
    wrapped = CachedMarketDataClient(inner)
    await wrapped.fetch_premium_index("BTCUSDT")
    await wrapped.fetch_premium_index("BTCUSDT")
    assert len(inner.funding_calls) == 1
    assert wrapped.cache_stats["funding_hits"] == 1


def test_as_binance_client_unwraps_cache():
    from scanner.exchange_clients import BinanceClient

    inner = BinanceClient(min_request_interval_sec=0, okx_fallback=False)
    wrapped = CachedMarketDataClient(inner)
    assert as_binance_client(wrapped) is inner