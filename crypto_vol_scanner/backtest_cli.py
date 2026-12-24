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

from crypto_vol_scanner.backtest_engine import load_ohlcv_csv, simulate_symbol, summarize_trades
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
    args = p.parse_args(argv)

    cfg = ScannerSettings(scan_timeframe=args.timeframe)

    if args.csv:
        ohlcv = load_ohlcv_csv(str(args.csv))
    elif args.parquet:
        ohlcv = pd.read_parquet(args.parquet)
        if not isinstance(ohlcv.index, pd.DatetimeIndex):
            raise SystemExit("parquet must be indexed by DatetimeIndex")
        ohlcv = ohlcv[["open", "high", "low", "close", "volume"]].astype(float)
    elif args.vision:
        start_d = date.fromisoformat(args.start)
        end_d = date.fromisoformat(args.end)
        logger.info(
            "Vision load %s %s %s → %s …",
            args.symbol,
            args.timeframe,
            args.start,
            args.end,
        )
        ohlcv = load_vision_ohlcv(args.symbol, args.timeframe, start_d, end_d)
        logger.info("Loaded %d bars (%s → %s)", len(ohlcv), ohlcv.index[0], ohlcv.index[-1])
    else:
        logger.info("Fetching %s %s (limit=%s)…", args.symbol, args.timeframe, args.limit)
        try:
            ohlcv = asyncio.run(_fetch(args.symbol, args.timeframe, args.limit))
        except Exception as exc:
            logger.error("Fetch failed (%s). Use --csv or --parquet for offline backtests.", exc)
            return 1

    daily = (
        ohlcv.resample("1D")
        .agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
        .dropna()
    )
    trades = simulate_symbol(args.symbol, ohlcv, daily_ohlcv=daily, cfg=cfg)
    summary = summarize_trades(trades)

    payload = {
        "symbol": args.symbol,
        "timeframe": args.timeframe,
        "bars": len(ohlcv),
        "summary": summary.__dict__,
        "trades": [t.__dict__ for t in trades],
    }
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(payload, default=str, indent=2), encoding="utf-8")
        logger.info("Wrote %s", args.out)

    if args.json:
        print(json.dumps(payload, default=str, indent=2))
    else:
        print(f"Trades: {summary.trades}")
        print(f"Win rate: {summary.win_rate:.1%}")
        print(f"Total R: {summary.total_r:.2f}")
        print(f"Total PnL (fixed risk): ${summary.total_pnl_usd:,.2f}")
        print(f"Avg R: {summary.avg_r:.3f}")
        for t in trades[-10:]:
            print(
                f"  {t.signal_ts} {t.signal_type.value} → {t.exit_reason} "
                f"R={t.r_multiple:.2f} bars={t.bars_held}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())