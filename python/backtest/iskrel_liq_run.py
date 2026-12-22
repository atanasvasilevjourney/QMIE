"""CLI: Iskrel liquidity sweep backtest (Vision klines)."""
from __future__ import annotations

import argparse
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from backtest.data_loader import load_klines, resample_ohlcv
from backtest.run import _HTF_MAP
from iskrel_liq.backtest import run_liq_backtest, summarize_rows


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description="Iskrel liquidity sweep backtest")
    p.add_argument("--symbols", nargs="+", default=["BTCUSDT", "ETHUSDT"])
    p.add_argument("--tf", default="4h")
    p.add_argument("--start", default="2024-01-01")
    p.add_argument("--end", default=str(date.today() - timedelta(days=1)))
    p.add_argument("--split", default="2025-01-01")
    p.add_argument("--require-tema", action="store_true")
    p.add_argument("--min-adx", type=float, default=0.0)
    p.add_argument("--min-tp-rr", type=float, default=0.0, help="Skip sweeps below reward:risk")
    p.add_argument("--min-touches", type=int, default=None)
    p.add_argument("--impulse-range-atr", type=float, default=None)
    p.add_argument("--penetration-atr", type=float, default=None)
    args = p.parse_args(argv)

    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end)
    split = pd.Timestamp(date.fromisoformat(args.split), tz="UTC")
    htf = _HTF_MAP.get(args.tf, "1D")

    all_rows = []
    print(
        f"Iskrel Liq backtest | tf={args.tf} | {start}→{end} | split {args.split} | "
        f"require_tema={args.require_tema} min_adx={args.min_adx} min_tp_rr={args.min_tp_rr}"
    )
    scan_kw: dict = {}
    if args.min_touches is not None:
        scan_kw["min_touches"] = args.min_touches
    if args.impulse_range_atr is not None:
        scan_kw["impulse_range_atr"] = args.impulse_range_atr
    if args.penetration_atr is not None:
        scan_kw["penetration_atr"] = args.penetration_atr
    if args.min_tp_rr > 0:
        scan_kw["min_tp_rr"] = args.min_tp_rr
    for sym in args.symbols:
        print(f"  loading {sym}...", flush=True)
        df = load_klines(sym, args.tf, start, end)
        if len(df) < 350:
            print(f"    skip ({len(df)} bars)")
            continue
        htf_df = resample_ohlcv(df, htf) if htf else None
        daily = resample_ohlcv(df, "1D")
        rows = run_liq_backtest(
            df,
            symbol=sym,
            timeframe=args.tf,
            htf_df=htf_df,
            daily_df=daily,
            require_tema=args.require_tema,
            min_adx=args.min_adx,
            **scan_kw,
        )
        all_rows.extend(rows)
        print(f"    setups {len(rows)} closed={sum(1 for r in rows if r.outcome in ('WIN','LOSS'))}")

    is_r = [r for r in all_rows if r.timestamp < split]
    oos_r = [r for r in all_rows if r.timestamp >= split]
    print(f"\nIS  {summarize_rows(is_r)}")
    print(f"OOS {summarize_rows(oos_r)}")
    print(f"ALL {summarize_rows(all_rows)}")

    out = Path(__file__).parent / "results" / f"iskrel_liq_{args.tf}.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    if all_rows:
        pd.DataFrame([r.__dict__ for r in all_rows]).to_parquet(out, index=False)
        print(f"Saved: {out}")


if __name__ == "__main__":
    main()