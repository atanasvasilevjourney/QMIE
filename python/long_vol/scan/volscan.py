"""Orchestrate vol rank + MTF setup scan (research / CLI)."""
from __future__ import annotations

from dataclasses import asdict
from datetime import date, timedelta
from typing import Any

from backtest.data_loader import load_klines

from long_vol.scan.mtf_setups import detect_setups_on_closed_bar
from long_vol.scan.vol_rank import rank_by_atr_pct

# Liquid USDT-M perps for offline Vision scans when no symbol list is passed.
DEFAULT_LIQUID_SYMBOLS = [
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "BNBUSDT",
    "XRPUSDT",
    "DOGEUSDT",
    "ADAUSDT",
    "AVAXUSDT",
    "LINKUSDT",
    "DOTUSDT",
    "MATICUSDT",
    "LTCUSDT",
    "UNIUSDT",
    "ATOMUSDT",
    "ETCUSDT",
    "FILUSDT",
    "APTUSDT",
    "ARBUSDT",
    "OPUSDT",
    "NEARUSDT",
    "INJUSDT",
    "SUIUSDT",
    "SEIUSDT",
    "TIAUSDT",
    "WIFUSDT",
    "PEPEUSDT",
    "BONKUSDT",
    "FETUSDT",
    "RENDERUSDT",
    "STXUSDT",
]

INTRADAY_TFS = ("5m", "15m", "30m", "1h", "4h")


def run_volscan(
    *,
    symbols: list[str] | None,
    top_n: int,
    days_daily: int,
    days_intraday: int,
    timeframes: tuple[str, ...] = INTRADAY_TFS,
    end: date | None = None,
) -> dict[str, Any]:
    """Load Vision cache, rank by daily ATR%, scan top names on intraday TFs."""
    end = end or (date.today() - timedelta(days=1))
    start_d = end - timedelta(days=days_daily)
    start_i = end - timedelta(days=days_intraday)
    universe = symbols or DEFAULT_LIQUID_SYMBOLS

    daily_panels: dict = {}
    for sym in universe:
        df = load_klines(sym, "1d", start_d, end)
        if len(df) >= 20:
            daily_panels[sym] = df

    ranked = rank_by_atr_pct(daily_panels, top_n=top_n)
    top_syms = [r.symbol for r in ranked]

    mtf_rows: list[dict[str, Any]] = []
    for sym in top_syms:
        row: dict[str, Any] = {"symbol": sym, "setups": {}}
        for tf in timeframes:
            df = load_klines(sym, tf, start_i, end)
            if len(df) < 120:
                continue
            hits = detect_setups_on_closed_bar(df, timeframe=tf)
            if hits:
                row["setups"][tf] = [asdict(h) for h in hits]
        if row["setups"]:
            mtf_rows.append(row)

    return {
        "end": end.isoformat(),
        "vol_rank": [asdict(r) for r in ranked],
        "mtf_watch": mtf_rows,
    }