"""CLI: run backtest on CSV/Parquet OHLCV or fetch via ccxt."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from datetime import date
from pathlib import Path

import pandas as pd

from crypto_vol_scanner.backtest_engine import (
    LONG_VOL_BREAKOUT_SIGNALS,
    load_ohlcv_csv,
    simulate_symbol,
    summarize_trades,
)
from crypto_vol_scanner.config import ScannerSettings
from crypto_vol_scanner.vision_loader import load_vision_ohlcv

logger = logging.getLogger(__name__)


async def _fetch(symbol: str, timeframe: str, limit: int) -> pd.DataFrame:
    from crypto_vol_scanner.data_fetcher import DataFetcher

    async with DataFetcher() as fetcher:
        return await fetcher.fetch_ohlcv(symbol, timeframe, limit=limit)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    p = argparse.ArgumentParser(description="crypto_vol_scanner backtest")
    p.add_argument("--symbol", default="BTC/USDT:USDT")
    p.add_argument("--timeframe", default="1h")
    p.add_argument("--limit", type=int, default=500)
    p.add_argument("--csv", type=Path, help="OHLCV CSV with timestamp/open/high/low/close/volume")
    p.add_argument("--parquet", type=Path, help="Parquet with OHLCV columns")
    p.add_argument(
        "--vision",
        action="store_true",
        help="load OHLCV from Binance Vision (QMIE backtest cache under python/backtest/data/cache)",
    )
    p.add_argument("--start", default="2024-01-01", help="Vision start date YYYY-MM-DD")
    p.add_argument("--end", default="2025-01-01", help="Vision end date YYYY-MM-DD")
    p.add_argument("--out", type=Path, help="write JSON results to this path")
    p.add_argument("--json", action="store_true", help="print trades as JSON")
    p.add_argument(
        "--breakout-only",
        action="store_true",
        help="only LONG_VOL_LONG / LONG_VOL_SHORT (volatility expansion breakout lane)",
    )
    p.add_argument(
        "--symbols",
        nargs="+",
        help="run multiple ccxt-style symbols (Vision); repeats --symbol if omitted",
    )
    args = p.parse_args(argv)

    cfg = ScannerSettings(scan_timeframe=args.timeframe)
    signal_filter = LONG_VOL_BREAKOUT_SIGNALS if args.breakout_only else None
    symbols = args.symbols or [args.symbol]

    all_trades = []
    per_symbol: dict[str, dict] = {}
    start_d = date.fromisoformat(args.start)
    end_d = date.fromisoformat(args.end)

    for sym in symbols:
        if args.csv and sym != symbols[0]:
            break
        if args.csv:
            ohlcv = load_ohlcv_csv(str(args.csv))
        elif args.parquet and sym == symbols[0]:
            ohlcv = pd.read_parquet(args.parquet)
            if not isinstance(ohlcv.index, pd.DatetimeIndex):
                raise SystemExit("parquet must be indexed by DatetimeIndex")
            ohlcv = ohlcv[["open", "high", "low", "close", "volume"]].astype(float)
        elif args.vision:
            logger.info("Vision load %s %s %s → %s …", sym, args.timeframe, args.start, args.end)
            ohlcv = load_vision_ohlcv(sym, args.timeframe, start_d, end_d)
            logger.info("Loaded %d bars %s", len(ohlcv), sym)
        else:
            logger.info("Fetching %s %s (limit=%s)…", sym, args.timeframe, args.limit)
            try:
                ohlcv = asyncio.run(_fetch(sym, args.timeframe, args.limit))
            except Exception as exc:
                logger.error("Fetch failed %s (%s)", sym, exc)
                continue

        daily = (
            ohlcv.resample("1D")
            .agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
            .dropna()
        )
        trades = simulate_symbol(
            sym,
            ohlcv,
            daily_ohlcv=daily,
            cfg=cfg,
            signal_types=signal_filter,
        )
        summary = summarize_trades(trades)
        all_trades.extend(trades)
        per_symbol[sym] = {
            "bars": len(ohlcv),
            "summary": summary.__dict__,
            "by_type": _counts_by_type(trades),
        }

    combined = summarize_trades(all_trades)
    payload = {
        "lane": "long_vol_breakout" if args.breakout_only else "all",
        "timeframe": args.timeframe,
        "start": args.start,
        "end": args.end,
        "symbols": per_symbol,
        "combined_summary": combined.__dict__,
        "combined_by_type": _counts_by_type(all_trades),
        "trades": [t.__dict__ for t in all_trades],
    }
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(payload, default=str, indent=2), encoding="utf-8")
        logger.info("Wrote %s", args.out)

    if args.json:
        print(json.dumps(payload, default=str, indent=2))
    else:
        label = "Long-vol breakout" if args.breakout_only else "All signals"
        print(f"=== {label} | {args.start} → {args.end} | {args.timeframe} ===")
        for sym, row in per_symbol.items():
            s = row["summary"]
            print(
                f"{sym}: {s['trades']} trades, WR {s['win_rate']:.1%}, "
                f"R {s['total_r']:.2f}, PnL ${s['total_pnl_usd']:,.0f} | {row['by_type']}"
            )
        print(
            f"COMBINED: {combined.trades} trades, WR {combined.win_rate:.1%}, "
            f"R {combined.total_r:.2f}, PnL ${combined.total_pnl_usd:,.0f}"
        )
        print(f"By type: {_counts_by_type(all_trades)}")
    return 0


def _counts_by_type(trades) -> dict[str, int]:
    out: dict[str, int] = {}
    for t in trades:
        k = t.signal_type.value
        out[k] = out.get(k, 0) + 1
    return out


if __name__ == "__main__":
    sys.exit(main())