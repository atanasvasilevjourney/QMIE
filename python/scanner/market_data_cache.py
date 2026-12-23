"""
Bar-close-aware market data cache with per-key coalescing.

Wraps an :class:`ExchangeClient` to cut redundant REST calls when multiple
scanner passes, radar, paper marks, and HTTP chart endpoints request the
same symbol/timeframe before the next bar closes. After a bar boundary
advances, refreshes with a small tail fetch and merges into the cached frame.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any

import pandas as pd

from .exchange_clients import BinanceClient, ExchangeClient

logger = logging.getLogger(__name__)

_TF_SECONDS = {
    "1m": 60,
    "3m": 180,
    "5m": 300,
    "15m": 900,
    "30m": 1800,
    "1h": 3600,
    "2h": 7200,
    "4h": 14400,
    "6h": 21600,
    "12h": 43200,
    "1d": 86400,
    "1w": 604800,
}

_TAIL_FETCH_LIMIT = 12
_FUNDING_TTL_SEC = 120.0


def _tf_seconds(tf: str) -> int:
    s = _TF_SECONDS.get(tf.lower())
    if s is None:
        raise ValueError(f"Unsupported timeframe {tf}")
    return s


def _last_close_ts(now: float, tf_sec: int) -> int:
    return int(now // tf_sec) * tf_sec


def _norm_symbol(symbol: str) -> str:
    return symbol.upper().replace(".P", "")


def as_binance_client(client: ExchangeClient) -> BinanceClient | None:
    """Return the underlying :class:`BinanceClient`, including through wrappers."""
    c: Any = client
    seen: set[int] = set()
    while c is not None and id(c) not in seen:
        seen.add(id(c))
        if isinstance(c, BinanceClient):
            return c
        c = getattr(c, "_inner", None)
    return None


def _merge_frames(existing: pd.DataFrame, tail: pd.DataFrame, limit: int) -> pd.DataFrame:
    if existing.empty:
        return tail.tail(limit).copy()
    if tail.empty:
        return existing.tail(limit).copy()
    combined = pd.concat([existing, tail])
    combined = combined[~combined.index.duplicated(keep="last")]
    combined = combined.sort_index()
    return combined.tail(limit).copy()


@dataclass
class _KlineEntry:
    df: pd.DataFrame
    bar_close_ts: int  # unix sec of last closed bar boundary represented in df
    max_limit: int  # largest ``limit`` this entry was fetched for


@dataclass
class _FundingEntry:
    data: dict
    fetched_at: float


class CachedMarketDataClient(ExchangeClient):
    """Exchange client decorator: cache + coalesce klines and short-TTL funding."""

    def __init__(self, inner: ExchangeClient):
        self._inner = inner
        self.name = inner.name
        self._kline_locks: dict[tuple[str, str], asyncio.Lock] = {}
        self._klines: dict[tuple[str, str], _KlineEntry] = {}
        self._funding: dict[str, _FundingEntry] = {}
        self._funding_lock = asyncio.Lock()
        self._stats = {
            "kline_hits": 0,
            "kline_tail": 0,
            "kline_full": 0,
            "kline_coalesced": 0,
            "funding_hits": 0,
        }

    @property
    def cache_stats(self) -> dict[str, int]:
        return dict(self._stats)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def _lock_for(self, key: tuple[str, str]) -> asyncio.Lock:
        lock = self._kline_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._kline_locks[key] = lock
        return lock

    async def fetch_klines(
        self,
        symbol: str,
        timeframe: str,
        limit: int = 300,
    ) -> pd.DataFrame:
        sym = _norm_symbol(symbol)
        tf = timeframe.lower()
        key = (sym, tf)
        lock = self._lock_for(key)
        if lock.locked():
            self._stats["kline_coalesced"] += 1
        async with lock:
            return await self._fetch_klines_locked(sym, tf, limit)

    async def _fetch_klines_locked(self, sym: str, tf: str, limit: int) -> pd.DataFrame:
        key = (sym, tf)
        limit = max(1, min(int(limit), 1500))
        now = time.time()
        try:
            tf_sec = _tf_seconds(tf)
        except ValueError:
            return await self._inner.fetch_klines(sym, tf, limit=limit)

        boundary = _last_close_ts(now, tf_sec)
        entry = self._klines.get(key)

        if (
            entry is not None
            and entry.bar_close_ts >= boundary
            and limit <= entry.max_limit
        ):
            self._stats["kline_hits"] += 1
            return entry.df.tail(limit).copy()

        if entry is not None and entry.bar_close_ts < boundary and len(entry.df) > 0:
            tail_limit = min(_TAIL_FETCH_LIMIT, limit)
            self._stats["kline_tail"] += 1
            tail = await self._inner.fetch_klines(sym, tf, limit=tail_limit)
            merged = _merge_frames(entry.df, tail, limit=max(limit, len(entry.df)))
            if len(merged) > 0:
                self._klines[key] = _KlineEntry(
                    df=merged,
                    bar_close_ts=boundary,
                    max_limit=max(entry.max_limit, limit),
                )
            return merged.tail(limit).copy()

        self._stats["kline_full"] += 1
        df = await self._inner.fetch_klines(sym, tf, limit=limit)
        if df is not None and len(df) > 0:
            self._klines[key] = _KlineEntry(
                df=df.copy(), bar_close_ts=boundary, max_limit=limit,
            )
        else:
            self._klines.pop(key, None)
        return df

    async def fetch_premium_index(self, symbol: str) -> dict:
        sym = _norm_symbol(symbol)
        now = time.time()
        async with self._funding_lock:
            hit = self._funding.get(sym)
            if hit is not None and (now - hit.fetched_at) < _FUNDING_TTL_SEC:
                self._stats["funding_hits"] += 1
                return dict(hit.data)
        data = await self._inner.fetch_premium_index(sym)
        async with self._funding_lock:
            self._funding[sym] = _FundingEntry(data=dict(data), fetched_at=time.time())
        return data

    async def fetch_top_volume_symbols(
        self,
        *,
        top_n: int,
        min_quote_volume: float,
    ) -> list[str]:
        return await self._inner.fetch_top_volume_symbols(
            top_n=top_n, min_quote_volume=min_quote_volume,
        )

    async def close(self) -> None:
        await self._inner.close()

    def invalidate_klines(self, symbol: str | None = None, timeframe: str | None = None) -> None:
        """Drop cached klines (tests / forced refresh)."""
        if symbol is None and timeframe is None:
            self._klines.clear()
            return
        sym = _norm_symbol(symbol) if symbol else None
        tf = timeframe.lower() if timeframe else None
        for k in list(self._klines):
            if (sym is None or k[0] == sym) and (tf is None or k[1] == tf):
                del self._klines[k]