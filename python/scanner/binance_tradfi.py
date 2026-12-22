"""
Binance USDⓈ-M TradFi perpetuals (tokenized stocks, indices/ETFs, metals, FX).

Symbols are discovered from ``/fapi/v1/exchangeInfo`` (``contractType`` =
``TRADIFI_PERPETUAL``). QMIE only merges USDT-quoted contracts so the
existing kline client and Pine ``BINANCE:SYMBOL.P`` links stay consistent.
"""
from __future__ import annotations

import logging
from typing import Any, Iterable

logger = logging.getLogger(__name__)

TRADFI_CATEGORY_STOCKS = "stocks"
TRADFI_CATEGORY_INDICES = "indices"
TRADFI_CATEGORY_METALS = "metals"
TRADFI_CATEGORY_FOREX = "forex"
TRADFI_CATEGORY_COMMODITIES = "commodities"
TRADFI_CATEGORY_ALL = "all"

TRADFI_CATEGORIES: frozenset[str] = frozenset({
    TRADFI_CATEGORY_STOCKS,
    TRADFI_CATEGORY_INDICES,
    TRADFI_CATEGORY_METALS,
    TRADFI_CATEGORY_FOREX,
    TRADFI_CATEGORY_COMMODITIES,
    TRADFI_CATEGORY_ALL,
})

# ETF / index proxies listed as EQUITY on Binance (base asset without USDT).
_INDEX_ETF_BASES: frozenset[str] = frozenset({
    "SPY", "QQQ", "EWJ", "EWY", "KORU", "IWM", "DIA", "VTI", "IVV", "VGT",
    "XLF", "XLE", "ARKK", "CSOPSKHYNIX2L", "CSOPSAMSUNG2L",
})

_METAL_BASES: frozenset[str] = frozenset({"XAU", "XAG", "XPT", "XPD"})

# USDT-margined FX perps use the pair code as base (e.g. USDBRLUSDT).
_FOREX_BASES: frozenset[str] = frozenset({
    "EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD",
    "USDBRL", "EURGBP", "EURJPY", "GBPJPY", "AUDJPY", "EURAUD", "EURCHF",
})

# Used when exchangeInfo is unreachable (geo-block, outage).
_TRADFI_FALLBACK_USDT: dict[str, list[str]] = {
    TRADFI_CATEGORY_METALS: ["XAUUSDT", "XAGUSDT", "XPTUSDT", "XPDUSDT"],
    TRADFI_CATEGORY_INDICES: ["SPYUSDT", "QQQUSDT", "EWJUSDT", "EWYUSDT", "KORUUSDT"],
    TRADFI_CATEGORY_STOCKS: [
        "NVDAUSDT", "TSLAUSDT", "AAPLUSDT", "MSFTUSDT", "AMZNUSDT", "METAUSDT",
        "GOOGLUSDT", "MSTRUSDT", "COINUSDT", "HOODUSDT", "MUUSDT", "PLTRUSDT",
    ],
    TRADFI_CATEGORY_FOREX: ["USDBRLUSDT"],
    TRADFI_CATEGORY_COMMODITIES: ["COPPERUSDT", "CLUSDT"],
}


def parse_tradfi_categories(raw: str) -> set[str]:
    """Parse ``SCAN_BINANCE_TRADFI_CATEGORIES`` (comma-separated, case-insensitive)."""
    out: set[str] = set()
    for part in (raw or "").split(","):
        c = part.strip().lower()
        if not c:
            continue
        if c not in TRADFI_CATEGORIES:
            logger.warning("Unknown TradFi category %r — ignored", c)
            continue
        out.add(c)
    return out


def _is_tradfi_row(row: dict[str, Any]) -> bool:
    ct = str(row.get("contractType") or "")
    if ct != "TRADIFI_PERPETUAL":
        return False
    if str(row.get("status") or "").upper() != "TRADING":
        return False
    if str(row.get("quoteAsset") or "").upper() != "USDT":
        return False
    return True


def categorize_tradfi_row(row: dict[str, Any]) -> str | None:
    """Return a TradFi category for one exchangeInfo symbol row, or None."""
    if not _is_tradfi_row(row):
        return None
    base = str(row.get("baseAsset") or "").upper()
    ut = str(row.get("underlyingType") or "").upper()
    sub = row.get("underlyingSubType") or []
    if isinstance(sub, list):
        is_tradfi = "TradFi" in sub or ut in (
            "EQUITY", "COMMODITY", "FOREX", "HK_EQUITY", "INDEX",
        )
    else:
        is_tradfi = True
    if not is_tradfi and ut == "COIN":
        return None

    if ut == "FOREX" or base in _FOREX_BASES:
        return TRADFI_CATEGORY_FOREX
    if base in _METAL_BASES or (ut == "COMMODITY" and base in _METAL_BASES):
        return TRADFI_CATEGORY_METALS
    if ut == "COMMODITY":
        return TRADFI_CATEGORY_COMMODITIES
    if base in _INDEX_ETF_BASES or ut == "INDEX":
        return TRADFI_CATEGORY_INDICES
    if ut in ("EQUITY", "HK_EQUITY", "PREMARKET"):
        return TRADFI_CATEGORY_STOCKS
    return TRADFI_CATEGORY_COMMODITIES


def select_tradfi_symbols(
    exchange_rows: Iterable[dict[str, Any]],
    categories: set[str],
) -> list[str]:
    """Filter exchangeInfo rows to ordered unique USDT TradFi symbols."""
    if not categories:
        return []
    want_all = TRADFI_CATEGORY_ALL in categories
    active = categories if want_all else categories - {TRADFI_CATEGORY_ALL}
    if want_all:
        active = {
            TRADFI_CATEGORY_STOCKS,
            TRADFI_CATEGORY_INDICES,
            TRADFI_CATEGORY_METALS,
            TRADFI_CATEGORY_FOREX,
            TRADFI_CATEGORY_COMMODITIES,
        }

    picked: list[str] = []
    for row in exchange_rows:
        cat = categorize_tradfi_row(row)
        if cat is None or cat not in active:
            continue
        sym = str(row.get("symbol") or "").upper()
        if sym:
            picked.append(sym)
    return list(dict.fromkeys(picked))


def fallback_tradfi_symbols(categories: set[str]) -> list[str]:
    if not categories:
        return []
    if TRADFI_CATEGORY_ALL in categories:
        active = set(_TRADFI_FALLBACK_USDT)
    else:
        active = categories - {TRADFI_CATEGORY_ALL}
    out: list[str] = []
    for cat in active:
        out.extend(_TRADFI_FALLBACK_USDT.get(cat, []))
    return list(dict.fromkeys(out))