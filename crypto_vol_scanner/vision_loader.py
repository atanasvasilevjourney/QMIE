"""Binance Vision OHLCV via QMIE python/backtest/data_loader (no ccxt)."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pandas as pd

_REPO_ROOT = Path(__file__).resolve().parents[1]
_QMIE_PYTHON = _REPO_ROOT / "python"
_DEFAULT_CACHE = _QMIE_PYTHON / "backtest" / "data" / "cache"


def ccxt_to_vision_symbol(symbol: str) -> str:
    """BTC/USDT:USDT → BTCUSDT."""
    s = symbol.upper().replace("/", "").split(":")[0]
    if s.endswith("USDTUSDT"):
        s = s[:-4]
    return s


def load_vision_ohlcv(
    symbol: str,
    timeframe: str,
    start: date,
    end: date,
    cache_dir: Path | None = None,
) -> pd.DataFrame:
    for p in (str(_QMIE_PYTHON), str(_REPO_ROOT)):
        if p not in sys.path:
            sys.path.insert(0, p)
    from backtest.data_loader import load_klines_merged

    vision_sym = ccxt_to_vision_symbol(symbol)
    cache = cache_dir or _DEFAULT_CACHE
    df = load_klines_merged(vision_sym, timeframe, start, end, cache_dir=cache)
    if df.empty:
        raise FileNotFoundError(
            f"No Vision data for {vision_sym} {timeframe} {start}..{end} under {cache}"
        )
    return df.sort_index()