"""
Sync FTMO Crypto CFD symbols from https://ftmo.com/en/symbols/ (wp-json API).

QMIE alerts use USDT perp ids (BTCUSDT); FTMO uses spot CFD codes (BTCUSD).
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Callable, Optional

import aiohttp

logger = logging.getLogger(__name__)

_FTMO_CODE_ALIASES: dict[str, str] = {
    "AAVUSD": "AAVE",
    "ALGUSD": "ALGO",
    "AVAUSD": "AVAX",
    "BARUSD": "HBAR",
    "GALUSD": "GALA",
    "LNKUSD": "LINK",
    "MANUSD": "MANA",
    "NERUSD": "NEAR",
    "SANUSD": "SAND",
    "VECUSD": "VET",
}

_FALLBACK_PATH = Path(__file__).resolve().parent / "crypto_usdt_fallback.json"


def ftmo_code_to_qmie_symbol(code: str) -> str:
    c = (code or "").upper().strip()
    if not c:
        return ""
    base = _FTMO_CODE_ALIASES.get(c)
    if base is None:
        if not c.endswith("USD"):
            return ""
        base = c[:-3]
    return f"{base}USDT"


def parse_ftmo_symbols_payload(data: dict[str, Any]) -> set[str]:
    symbols = data.get("data", {}).get("symbols") or []
    out: set[str] = set()
    for row in symbols:
        if row.get("assetClass") != "Crypto CFD":
            continue
        sym = ftmo_code_to_qmie_symbol(str(row.get("code") or ""))
        if sym:
            out.add(sym)
    return out


def load_fallback_usdt_symbols() -> set[str]:
    try:
        raw = json.loads(_FALLBACK_PATH.read_text(encoding="utf-8"))
    except OSError as e:
        logger.warning("FTMO fallback symbols missing: %s", e)
        return set()
    return {
        str(row["qmie_symbol"]).upper()
        for row in raw
        if isinstance(row, dict) and row.get("qmie_symbol")
    }


class FtmoSymbolRegistry:
    """In-memory FTMO crypto list with periodic refresh from FTMO public API."""

    def __init__(
        self,
        *,
        api_url: str = "https://ftmo.com/wp-json/ftmo/symbols",
        ttl_sec: int = 86_400,
        timeout_sec: float = 15.0,
    ):
        self.api_url = api_url
        self.ttl_sec = max(300, int(ttl_sec))
        self.timeout_sec = timeout_sec
        self._usdt: set[str] = load_fallback_usdt_symbols()
        self._last_fetch: float = 0.0
        self._session: aiohttp.ClientSession | None = None

    def contains(self, symbol: str) -> bool:
        sym = (symbol or "").upper().strip()
        return bool(sym) and sym in self._usdt

    def symbols(self) -> frozenset[str]:
        return frozenset(self._usdt)

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self.timeout_sec),
            )
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    async def refresh(self, *, force: bool = False) -> int:
        now = time.time()
        if not force and self._last_fetch and (now - self._last_fetch) < self.ttl_sec:
            return len(self._usdt)
        try:
            session = await self._get_session()
            async with session.get(self.api_url) as resp:
                if resp.status >= 400:
                    text = await resp.text()
                    raise RuntimeError(f"HTTP {resp.status}: {text[:200]}")
                data = await resp.json()
            parsed = parse_ftmo_symbols_payload(data)
            if parsed:
                self._usdt = parsed
                self._last_fetch = now
                logger.info("FTMO crypto symbol list refreshed (%d USDT ids)", len(parsed))
            else:
                logger.warning("FTMO API returned no crypto symbols; keeping cache")
        except Exception as e:
            logger.warning("FTMO symbol refresh failed (%s); using %d cached/fallback",
                           e, len(self._usdt))
            if not self._usdt:
                self._usdt = load_fallback_usdt_symbols()
        return len(self._usdt)


def symbol_checker(registry: Optional[FtmoSymbolRegistry]) -> Callable[[str], bool]:
    if registry is None:
        return lambda _sym: False
    return registry.contains