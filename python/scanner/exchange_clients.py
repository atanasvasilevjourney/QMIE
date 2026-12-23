"""
QMIE — Exchange Market Data Clients
===================================
Public REST clients for kline / ticker data. **Read-only.** No auth.

Supported:
  * Binance USDT-M Futures   (fapi.binance.com)
  * Bybit V5 Linear Perps    (api.bybit.com)
  * OKX USDT-margined swaps  (www.okx.com) — geo-block fallback, not Pine venue

All three expose the same async interface:
    async fetch_klines(symbol, timeframe, limit) -> pd.DataFrame
    async fetch_top_volume_symbols(top_n, min_quote_volume) -> list[str]
    async close()

DataFrame schema:
    columns: open, high, low, close, volume   (all float64)
    index:   pd.DatetimeIndex (UTC)
    rows:    only CLOSED candles (the live in-progress one is dropped)

The "drop in-progress candle" rule is what makes server signals
match Pine's `barstate.isconfirmed` semantics.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from abc import ABC, abstractmethod
from typing import Any

import aiohttp
import pandas as pd

logger = logging.getLogger(__name__)


# Map our short timeframe codes to each exchange's wire format
_BINANCE_TF = {"1m":"1m","3m":"3m","5m":"5m","15m":"15m","30m":"30m",
               "1h":"1h","2h":"2h","4h":"4h","6h":"6h","8h":"8h",
               "12h":"12h","1d":"1d","3d":"3d","1w":"1w"}
_BYBIT_TF   = {"1m":"1","3m":"3","5m":"5","15m":"15","30m":"30",
               "1h":"60","2h":"120","4h":"240","6h":"360","12h":"720",
               "1d":"D","1w":"W"}
_OKX_TF     = {"1m":"1m","3m":"3m","5m":"5m","15m":"15m","30m":"30m",
               "1h":"1H","2h":"2H","4h":"4H","6h":"6H","12h":"12H",
               "1d":"1D","1w":"1W"}

# Binance-era tickers → current OKX SWAP inst. Do not map 1000PEPE→PEPE
# (different contract scale). FET has no OKX SWAP in the live book.
_OKX_INST_ALIAS = {
    "MATICUSDT": "POL-USDT-SWAP",
    "RNDRUSDT": "RENDER-USDT-SWAP",
}


def _okx_inst(symbol: str) -> str:
    """BTCUSDT / BTCUSDT.P → BTC-USDT-SWAP (with rebrand aliases)."""
    raw = symbol.upper().replace(".P", "").replace("-", "")
    if raw in _OKX_INST_ALIAS:
        return _OKX_INST_ALIAS[raw]
    if raw.endswith("USDT"):
        return f"{raw[:-4]}-USDT-SWAP"
    return f"{raw}-USDT-SWAP"


def _okx_to_qmie(inst_id: str) -> str:
    """BTC-USDT-SWAP → BTCUSDT."""
    s = inst_id.upper()
    if s.endswith("-USDT-SWAP"):
        return s[: -len("-USDT-SWAP")] + "USDT"
    return s.replace("-", "")


# ═══════════════════════════════════════════════════════════════════════
class ExchangeClient(ABC):
    name: str = "abstract"

    @abstractmethod
    async def fetch_klines(self, symbol: str, timeframe: str,
                           limit: int = 300) -> pd.DataFrame: ...

    @abstractmethod
    async def fetch_top_volume_symbols(self, *, top_n: int,
                                       min_quote_volume: float) -> list[str]: ...

    @abstractmethod
    async def fetch_premium_index(self, symbol: str) -> dict:
        """Return at least ``lastFundingRate`` (float, e.g. 0.0001 = 0.01%/8h)."""

    @abstractmethod
    async def close(self) -> None: ...


# ═══════════════════════════════════════════════════════════════════════
class BinanceClient(ExchangeClient):
    name = "binance"
    BASE = "https://fapi.binance.com"
    _BAN_RE = re.compile(r"banned until (\d+)", re.IGNORECASE)

    def __init__(
        self,
        *,
        timeout: float = 10.0,
        min_request_interval_sec: float = 0.15,
        okx_fallback: bool = True,
    ):
        self.timeout = timeout
        self._min_interval = max(0.0, float(min_request_interval_sec))
        self._session: aiohttp.ClientSession | None = None
        self._pace_lock = asyncio.Lock()
        self._last_request_at: float = 0.0
        # Wall-clock seconds (from Binance "banned until" ms) when REST is allowed again.
        self._ban_until_wall: float = 0.0
        self._okx_fallback = bool(okx_fallback)
        self._fallback: OkxClient | None = (
            OkxClient(timeout=timeout) if self._okx_fallback else None
        )

    def is_rate_limited(self) -> bool:
        return time.time() < self._ban_until_wall

    def has_okx_fallback(self) -> bool:
        return self._fallback is not None

    def okx_fallback_client(self) -> OkxClient | None:
        return self._fallback

    def _register_ban(self, text: str) -> None:
        m = self._BAN_RE.search(text or "")
        if m:
            try:
                until_ms = int(m.group(1))
                self._ban_until_wall = max(self._ban_until_wall, until_ms / 1000.0)
            except ValueError:
                pass
        elif self._ban_until_wall <= time.time():
            # 418/429 without a parsed "banned until" still needs a short cooldown
            # so the scanner fail-fasts instead of hammering fapi.
            self._ban_until_wall = time.time() + 60.0

    def _okx_should_take_over(self, exc: BaseException) -> bool:
        if self._fallback is None:
            return False
        if self.is_rate_limited():
            return True
        msg = str(exc).lower()
        return (
            "http 418" in msg
            or "http 429" in msg
            or "cooling down" in msg
        )

    async def _pace(self) -> None:
        """Serialize Binance REST and respect min spacing. Fail fast on IP ban."""
        async with self._pace_lock:
            now = time.time()
            if now < self._ban_until_wall:
                wait = self._ban_until_wall - now
                logger.warning(
                    "Binance REST cooling down %.0fs (IP ban / rate limit)",
                    wait,
                )
                raise RuntimeError(
                    f"Binance REST cooling down {wait:.0f}s (IP ban / rate limit)"
                )
            if self._min_interval > 0 and self._last_request_at > 0:
                gap = self._min_interval - (time.time() - self._last_request_at)
                if gap > 0:
                    await asyncio.sleep(gap)
            self._last_request_at = time.time()

    async def _get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        label: str = "Binance REST",
    ) -> Any:
        await self._pace()
        s = await self._s()
        last_err: Exception | None = None
        for attempt in (1, 2):
            try:
                async with s.get(url, params=params) as resp:
                    text = await resp.text()
                    if resp.status in (418, 429) or (
                        resp.status >= 400 and "too many requests" in text.lower()
                    ):
                        self._register_ban(text)
                        raise RuntimeError(
                            f"{label} HTTP {resp.status}: {text[:200]}")
                    if resp.status >= 500:
                        last_err = RuntimeError(f"{label} HTTP {resp.status}")
                        await asyncio.sleep(0.25 * attempt)
                        continue
                    if resp.status >= 400:
                        raise RuntimeError(f"{label} HTTP {resp.status}: {text[:200]}")
                    return json.loads(text) if text else {}
            except (aiohttp.ClientConnectionError, asyncio.TimeoutError) as e:
                last_err = e
                await asyncio.sleep(0.25 * attempt)
                continue
        raise last_err if last_err else RuntimeError(f"{label}: unknown failure")

    async def _s(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self.timeout))
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
        if self._fallback is not None:
            await self._fallback.close()

    async def fetch_klines(self, symbol: str, timeframe: str,
                           limit: int = 300) -> pd.DataFrame:
        try:
            return await self._fetch_binance_klines(symbol, timeframe, limit)
        except Exception as e:
            if self._okx_should_take_over(e):
                logger.warning(
                    "Binance klines %s/%s unavailable (%s); using OKX fallback",
                    symbol, timeframe, e,
                )
                assert self._fallback is not None
                return await self._fallback.fetch_klines(symbol, timeframe, limit)
            raise

    async def _fetch_binance_klines(self, symbol: str, timeframe: str,
                                    limit: int = 300) -> pd.DataFrame:
        tf = _BINANCE_TF.get(timeframe.lower())
        if tf is None:
            raise ValueError(f"Binance: unsupported timeframe {timeframe}")
        # Strip a trailing .P (TradingView perpetual marker) if present.
        sym = symbol.upper().replace(".P", "")
        url = f"{self.BASE}/fapi/v1/klines"
        params = {"symbol": sym, "interval": tf, "limit": min(limit, 1500)}
        data = await self._get_json(
            url,
            params=params,
            label=f"Binance klines {sym}/{tf}",
        )

        # Schema: [openTime, open, high, low, close, volume, closeTime, ...]
        if not data:
            return pd.DataFrame()
        df = pd.DataFrame(data, columns=[
            "openTime","open","high","low","close","volume","closeTime",
            "quoteVolume","trades","takerBuyBase","takerBuyQuote","_ignore",
        ])
        df["openTime"] = pd.to_datetime(df["openTime"], unit="ms", utc=True)
        df.set_index("openTime", inplace=True)
        for c in ("open","high","low","close","volume"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
        df = df[["open","high","low","close","volume"]].dropna()

        # Drop the in-progress candle. Binance returns the live one as the
        # last row when its closeTime is in the future.
        if len(df) > 0:
            df = df.iloc[:-1]
        return df

    async def fetch_exchange_info(self) -> list[dict[str, Any]]:
        """Return raw ``symbols`` array from ``/fapi/v1/exchangeInfo``."""
        url = f"{self.BASE}/fapi/v1/exchangeInfo"
        payload = await self._get_json(url, label="Binance exchangeInfo")
        rows = payload.get("symbols")
        if not isinstance(rows, list):
            return []
        return [r for r in rows if isinstance(r, dict)]

    async def fetch_tradfi_symbols(self, categories: set[str]) -> list[str]:
        from .binance_tradfi import fallback_tradfi_symbols, select_tradfi_symbols

        if not categories:
            return []
        try:
            rows = await self.fetch_exchange_info()
            if rows:
                return select_tradfi_symbols(rows, categories)
        except Exception as e:
            logger.warning("Binance TradFi discovery failed: %s", e)
        return fallback_tradfi_symbols(categories)

    async def fetch_top_volume_symbols(self, *, top_n: int,
                                       min_quote_volume: float) -> list[str]:
        try:
            return await self._fetch_binance_top_volume(
                top_n=top_n, min_quote_volume=min_quote_volume,
            )
        except Exception as e:
            if self._okx_should_take_over(e):
                logger.warning(
                    "Binance ticker/24hr unavailable (%s); using OKX fallback",
                    e,
                )
                assert self._fallback is not None
                return await self._fallback.fetch_top_volume_symbols(
                    top_n=top_n, min_quote_volume=min_quote_volume,
                )
            raise

    async def _fetch_binance_top_volume(self, *, top_n: int,
                                        min_quote_volume: float) -> list[str]:
        if top_n <= 0:
            return []
        url = f"{self.BASE}/fapi/v1/ticker/24hr"
        data = await self._get_json(url, label="Binance ticker/24hr")
        if not isinstance(data, list):
            return []

        # USDT-margined perps only
        rows = []
        for d in data:
            sym = d.get("symbol", "")
            if not sym.endswith("USDT"):
                continue
            qv = float(d.get("quoteVolume", 0))
            if qv < min_quote_volume:
                continue
            rows.append((sym, qv))
        rows.sort(key=lambda r: -r[1])
        return [r[0] for r in rows[:top_n]]

    async def fetch_premium_index(self, symbol: str) -> dict:
        """Fetch current mark price + funding rate via /fapi/v1/premiumIndex."""
        try:
            return await self._fetch_binance_premium_index(symbol)
        except Exception as e:
            if self._okx_should_take_over(e):
                logger.warning(
                    "Binance premiumIndex %s unavailable (%s); using OKX fallback",
                    symbol, e,
                )
                assert self._fallback is not None
                return await self._fallback.fetch_premium_index(symbol)
            raise

    async def _fetch_binance_premium_index(self, symbol: str) -> dict:
        url = f"{self.BASE}/fapi/v1/premiumIndex"
        params = {"symbol": symbol.upper().replace(".P", "")}
        data = await self._get_json(
            url, params=params, label="Binance premiumIndex",
        )
        return data if isinstance(data, dict) else {}


# ═══════════════════════════════════════════════════════════════════════
class BybitClient(ExchangeClient):
    name = "bybit"
    BASE = "https://api.bybit.com"

    def __init__(self, *, timeout: float = 10.0):
        self.timeout = timeout
        self._session: aiohttp.ClientSession | None = None

    async def _s(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self.timeout))
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    async def fetch_klines(self, symbol: str, timeframe: str,
                           limit: int = 300) -> pd.DataFrame:
        tf = _BYBIT_TF.get(timeframe.lower())
        if tf is None:
            raise ValueError(f"Bybit: unsupported timeframe {timeframe}")
        sym = symbol.upper().replace(".P", "")
        url = f"{self.BASE}/v5/market/kline"
        params = {"category": "linear", "symbol": sym,
                  "interval": tf, "limit": min(limit, 1000)}

        s = await self._s()
        async with s.get(url, params=params) as resp:
            if resp.status >= 400:
                text = await resp.text()
                raise RuntimeError(f"Bybit klines {sym}/{tf} HTTP {resp.status}: {text[:200]}")
            payload = await resp.json()

        if payload.get("retCode") != 0:
            raise RuntimeError(f"Bybit error {payload.get('retCode')}: {payload.get('retMsg')}")

        # list comes back NEWEST-first; columns: [start, open, high, low, close, volume, turnover]
        rows = payload.get("result", {}).get("list", [])
        if not rows:
            return pd.DataFrame()
        rows = list(reversed(rows))
        df = pd.DataFrame(rows, columns=["start","open","high","low","close","volume","turnover"])
        df["start"] = pd.to_datetime(pd.to_numeric(df["start"]), unit="ms", utc=True)
        df.set_index("start", inplace=True)
        for c in ("open","high","low","close","volume"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
        df = df[["open","high","low","close","volume"]].dropna()
        if len(df) > 0:
            df = df.iloc[:-1]
        return df

    async def fetch_top_volume_symbols(self, *, top_n: int,
                                       min_quote_volume: float) -> list[str]:
        if top_n <= 0:
            return []
        url = f"{self.BASE}/v5/market/tickers"
        params = {"category": "linear"}
        s = await self._s()
        async with s.get(url, params=params) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"Bybit tickers HTTP {resp.status}")
            payload = await resp.json()
        if payload.get("retCode") != 0:
            return []
        rows = []
        for d in payload.get("result", {}).get("list", []):
            sym = d.get("symbol", "")
            if not sym.endswith("USDT"):
                continue
            qv = float(d.get("turnover24h", 0))
            if qv < min_quote_volume:
                continue
            rows.append((sym, qv))
        rows.sort(key=lambda r: -r[1])
        return [r[0] for r in rows[:top_n]]

    async def fetch_premium_index(self, symbol: str) -> dict:
        """Map Bybit linear ticker ``fundingRate`` onto Binance-shaped keys."""
        sym = symbol.upper().replace(".P", "")
        url = f"{self.BASE}/v5/market/tickers"
        params = {"category": "linear", "symbol": sym}
        s = await self._s()
        async with s.get(url, params=params) as resp:
            if resp.status >= 400:
                text = await resp.text()
                raise RuntimeError(
                    f"Bybit premiumIndex {sym} HTTP {resp.status}: {text[:200]}")
            payload = await resp.json()
        if payload.get("retCode") != 0:
            raise RuntimeError(
                f"Bybit error {payload.get('retCode')}: {payload.get('retMsg')}")
        rows = payload.get("result", {}).get("list", []) or []
        if not rows:
            return {"lastFundingRate": 0.0}
        row = rows[0]
        try:
            rate = float(row.get("fundingRate") or 0)
        except (TypeError, ValueError):
            rate = 0.0
        return {"lastFundingRate": rate, "symbol": row.get("symbol", sym)}


# ═══════════════════════════════════════════════════════════════════════
class OkxClient(ExchangeClient):
    """OKX USDT-margined perpetual swaps. Public REST, no auth.

    Use when Binance fapi (451) and Bybit (403) are geo-blocked.
    Candles are OKX SWAP, not Binance USDT-M — confirm on the visualizer;
    bar prints can differ from ``BINANCE:SYMBOL.P``.
    """

    name = "okx"
    BASE = "https://www.okx.com"

    def __init__(self, *, timeout: float = 10.0):
        self.timeout = timeout
        self._session: aiohttp.ClientSession | None = None

    async def _s(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self.timeout))
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    async def fetch_klines(self, symbol: str, timeframe: str,
                           limit: int = 300) -> pd.DataFrame:
        tf = _OKX_TF.get(timeframe.lower())
        if tf is None:
            raise ValueError(f"OKX: unsupported timeframe {timeframe}")
        inst = _okx_inst(symbol)
        url = f"{self.BASE}/api/v5/market/candles"
        params = {"instId": inst, "bar": tf, "limit": str(min(limit, 300))}
        s = await self._s()
        async with s.get(url, params=params) as resp:
            if resp.status >= 400:
                text = await resp.text()
                raise RuntimeError(
                    f"OKX klines {inst}/{tf} HTTP {resp.status}: {text[:200]}")
            payload = await resp.json()
        if str(payload.get("code")) != "0":
            raise RuntimeError(
                f"OKX error {payload.get('code')}: {payload.get('msg')}")
        rows = payload.get("data") or []
        if not rows:
            return pd.DataFrame()
        # Newest-first: [ts, o, h, l, c, vol, volCcy, volCcyQuote, confirm]
        closed = [r for r in rows if len(r) < 9 or str(r[8]) == "1"]
        if not closed:
            closed = rows[1:] if len(rows) > 1 else []
        closed = list(reversed(closed))
        if not closed:
            return pd.DataFrame()
        padded = [list(r) + [""] * (9 - len(r)) for r in closed]
        df = pd.DataFrame(padded, columns=[
            "ts", "open", "high", "low", "close", "volume",
            "volCcy", "volCcyQuote", "confirm",
        ])
        df["ts"] = pd.to_datetime(pd.to_numeric(df["ts"]), unit="ms", utc=True)
        df.set_index("ts", inplace=True)
        for c in ("open", "high", "low", "close", "volume"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
        return df[["open", "high", "low", "close", "volume"]].dropna()

    async def fetch_top_volume_symbols(self, *, top_n: int,
                                       min_quote_volume: float) -> list[str]:
        if top_n <= 0:
            return []
        url = f"{self.BASE}/api/v5/market/tickers"
        params = {"instType": "SWAP"}
        s = await self._s()
        async with s.get(url, params=params) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"OKX tickers HTTP {resp.status}")
            payload = await resp.json()
        if str(payload.get("code")) != "0":
            return []
        ranked: list[tuple[str, float]] = []
        for d in payload.get("data") or []:
            inst = str(d.get("instId") or "")
            if not inst.endswith("-USDT-SWAP"):
                continue
            try:
                last = float(d.get("last") or 0)
                vol_base = float(d.get("volCcy24h") or 0)
            except (TypeError, ValueError):
                continue
            qv = vol_base * last
            if qv < min_quote_volume:
                continue
            ranked.append((_okx_to_qmie(inst), qv))
        ranked.sort(key=lambda r: -r[1])
        return [sym for sym, _ in ranked[:top_n]]

    async def fetch_premium_index(self, symbol: str) -> dict:
        inst = _okx_inst(symbol)
        url = f"{self.BASE}/api/v5/public/funding-rate"
        params = {"instId": inst}
        s = await self._s()
        async with s.get(url, params=params) as resp:
            if resp.status >= 400:
                text = await resp.text()
                raise RuntimeError(
                    f"OKX funding {inst} HTTP {resp.status}: {text[:200]}")
            payload = await resp.json()
        if str(payload.get("code")) != "0":
            raise RuntimeError(
                f"OKX error {payload.get('code')}: {payload.get('msg')}")
        rows = payload.get("data") or []
        if not rows:
            return {"lastFundingRate": 0.0}
        row = rows[0]
        try:
            rate = float(row.get("fundingRate") or 0)
        except (TypeError, ValueError):
            rate = 0.0
        return {"lastFundingRate": rate, "symbol": _okx_to_qmie(inst)}


# ═══════════════════════════════════════════════════════════════════════
def get_client(
    source: str,
    *,
    timeout: float = 10.0,
    binance_min_request_interval_sec: float = 0.15,
) -> ExchangeClient:
    s = source.lower().strip()
    if s == "binance":
        return BinanceClient(
            timeout=timeout,
            min_request_interval_sec=binance_min_request_interval_sec,
        )
    if s == "bybit":
        return BybitClient(timeout=timeout)
    if s == "okx":
        return OkxClient(timeout=timeout)
    raise ValueError(f"Unknown data source: {source}")
