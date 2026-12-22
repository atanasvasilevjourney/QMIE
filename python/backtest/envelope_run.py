"""
Keltner envelope mean-reversion backtest (50% @ mid, 50% @ opposite band).

Usage:
    cd python
    python -m backtest.envelope_run --symbols BTCUSDT --tf 15m 4h \\
        --start 2024-01-01 --split 2025-01-01
"""
from __future__ import annotations

import argparse
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from backtest.data_loader import load_klines
from backtest.envelope_runner import (
    default_config,
    rows_to_dataframe,
    run_envelope_backtest,
    summarize,
)


def _parse_args(argv=None):
    p = argparse.ArgumentParser(description="Keltner envelope MR backtest")
    p.add_argument("--symbols", nargs="+", default=["BTCUSDT"])
    p.add_argument("--tf", nargs="+", default=["15m", "4h"])
    p.add_argument("--start", default=str(date.today() - timedelta(days=730)))
    p.add_argument("--end", default=str(date.today() - timedelta(days=1)))
    p.add_argument("--split", default=None)
    p.add_argument(
        "--out",
        default=str(Path(__file__).parent / "results"),
    )
    p.add_argument("--lookahead", type=int, default=100)
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = _parse_args(argv)
    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg = default_config()

    all_rows = []
    combos = [(s, tf) for s in args.symbols for tf in args.tf]
    print(
        f"Envelope MR (Keltner {cfg.envelope.smooth}/{cfg.envelope.width}): "
        f"{len(combos)} combos, {start} → {end}\n"
    )

    for symbol, tf in combos:
        print(f"  {symbol} {tf} ...", end=" ", flush=True)
        try:
            df = load_klines(symbol, tf, start, end)
        except Exception as e:
            print(f"load error: {e}")
            continue
        if len(df) < cfg.min_bars + 10:
            print(f"skip ({len(df)} bars)")
            continue
        rows = run_envelope_backtest(
            symbol, tf, df, cfg=cfg, max_lookahead=args.lookahead
        )
        all_rows.extend(rows)
        print(f"{len(rows)} signals")

    df_out = rows_to_dataframe(all_rows)
    ts = pd.Timestamp.now().strftime("%Y%m%d_%H%M%S")
    stamped = out_dir / f"envelope_backtest_{ts}.parquet"
    latest = out_dir / "envelope_latest.parquet"
    if not df_out.empty:
        df_out.to_parquet(stamped, index=False)
        df_out.to_parquet(latest, index=False)

    print(f"\nTotal signals: {len(df_out)}")
    if df_out.empty:
        return 0

    split_date = date.fromisoformat(args.split) if args.split else None
    if split_date:
        split_ts = pd.Timestamp(split_date, tz="UTC")
        print(summarize(df_out[df_out["timestamp"] < split_ts], f"IN-SAMPLE (< {split_date})"))
        print(summarize(df_out[df_out["timestamp"] >= split_ts], f"OUT-OF-SAMPLE (>= {split_date})"))
    else:
        print(summarize(df_out, "All"))

    print(f"\nSaved: {latest}\n       {stamped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())