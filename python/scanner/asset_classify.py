"""Map scanner symbols to :class:`~models.AssetClass` for notifier styling."""
from __future__ import annotations

from models import AssetClass

from .binance_tradfi import (
    TRADFI_CATEGORY_COMMODITIES,
    TRADFI_CATEGORY_FOREX,
    TRADFI_CATEGORY_INDICES,
    TRADFI_CATEGORY_METALS,
    TRADFI_CATEGORY_STOCKS,
    _FOREX_BASES,
    _INDEX_ETF_BASES,
    _METAL_BASES,
    _TRADFI_FALLBACK_USDT,
    categorize_tradfi_row,
)

_KNOWN_STOCK_BASES: frozenset[str] = frozenset(
    s.replace("USDT", "") for s in _TRADFI_FALLBACK_USDT.get(TRADFI_CATEGORY_STOCKS, [])
)


def _base_asset(symbol: str) -> str:
    sym = symbol.upper().replace(".P", "")
    if sym.endswith("USDT"):
        return sym[:-4]
    if sym.endswith("USDC"):
        return sym[:-4]
    return sym


def infer_asset_class(
    symbol: str,
    *,
    exchange_row: dict | None = None,
) -> AssetClass:
    """Best-effort asset class for Discord colours and price precision."""
    if exchange_row is not None:
        cat = categorize_tradfi_row(exchange_row)
        if cat == TRADFI_CATEGORY_FOREX:
            return AssetClass.FOREX
        if cat == TRADFI_CATEGORY_METALS:
            return AssetClass.METAL
        if cat == TRADFI_CATEGORY_INDICES:
            return AssetClass.FUTURE
        if cat in (TRADFI_CATEGORY_STOCKS, TRADFI_CATEGORY_COMMODITIES):
            if cat == TRADFI_CATEGORY_STOCKS:
                return AssetClass.EQUITY
            return AssetClass.METAL if _base_asset(symbol) in _METAL_BASES else AssetClass.FUTURE

    base = _base_asset(symbol)
    if base in _METAL_BASES or base == "PAXG":
        return AssetClass.METAL
    if base in _FOREX_BASES:
        return AssetClass.FOREX
    if base in _INDEX_ETF_BASES:
        return AssetClass.FUTURE
    if base in _KNOWN_STOCK_BASES:
        return AssetClass.EQUITY
    return AssetClass.CRYPTO