"""TradFi + BTC backtest symbol baskets."""
from __future__ import annotations

BTC_SYMBOL = "BTCUSDT"

DEFAULT_TRADFI_SYMBOLS: list[str] = [
    "XAUUSDT",
    "XAGUSDT",
    "SPYUSDT",
    "QQQUSDT",
    "NVDAUSDT",
    "TSLAUSDT",
    "AMZNUSDT",
    "GOOGLUSDT",
    "USDBRLUSDT",
]

DEFAULT_BTC_TRADFI_SYMBOLS: list[str] = [BTC_SYMBOL, *DEFAULT_TRADFI_SYMBOLS]

VISION_EARLIEST: dict[str, str] = {
    "BTCUSDT": "2019-01",
    "XAUUSDT": "2025-12",
    "XAGUSDT": "2025-12",
}