"""CLI: run backtest on CSV/Parquet OHLCV or fetch via ccxt."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

import pandas as pd

from crypto_vol_scanner.backtest_engine import load_ohlcv_csv, simulate_symbol, summarize_trades
from crypto_vol_scanner.config import ScannerSettings
from crypto_vol_scanner.data_fetcher import DataFetcher

logger = logging.getLogger(__name__)


async def _fetch(symbol: str, timeframe: str, limit: int) -> pd.DataFrame:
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

    if args.json:
        payload = {
            "summary": summary.__dict__,
            "trades": [t.__dict__ for t in trades],
        }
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