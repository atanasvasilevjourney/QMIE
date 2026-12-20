"""
python -m backtest.adr_range_run
================================
Walk-forward ablation for signal-TF ATR% and daily ADR target geometry.

Frozen book (same as docs/backtest-baseline.md post-filters):
  4h A/A+, closed WIN/LOSS, ATR% 0.4–4.0, ADX ≥ 20, OOS ≥ split.

ADR rules tested post-hoc (does not change compute_signal or W_*):
  * tp_adr ≤ 1.0   — scanner TP within one average daily range
  * tp_adr ≤ 1.25
  * sl_adr ≤ 0.60  — stop tighter than ~0.6× ADR
  * tp_adr > 1.25  — stretched target vs daily range

Not an order. Vision cache only.
"""
from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

import pandas as pd

from backtest.data_loader import load_klines
from backtest.overlay import summarize
from backtest.runner import run_backtest, results_to_dataframe

_HTF_MAP = {"1h": "4h", "4h": "1D", "1d": "1W"}
_DEFAULT_SYMBOLS = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT",
    "DOGEUSDT", "ADAUSDT", "AVAXUSDT", "LINKUSDT", "DOTUSDT",
]


def _parse_args(argv=None):
    p = argparse.ArgumentParser(description="ATR% + ADR rule ablation on frozen TEMA slice")
    p.add_argument("--symbols", nargs="+", default=_DEFAULT_SYMBOLS)
    p.add_argument("--tf", default="4h")
    p.add_argument("--start", default="2024-01-01")
    p.add_argument("--end", default=None, help="YYYY-MM-DD (default: yesterday)")
    p.add_argument("--split", default="2025-01-01", help="OOS from this date UTC")
    p.add_argument("--min-adx", type=float, default=20.0)
    p.add_argument("--min-atr-pct", type=float, default=0.4)
    p.add_argument("--max-atr-pct", type=float, default=4.0)
    p.add_argument("--out", default=str(Path(__file__).parent / "results"))
    return p.parse_args(argv)


def _frozen_aa(df: pd.DataFrame, args) -> pd.DataFrame:
    tf = str(args.tf).lower()
    g = df[
        (df["grade"].isin(["A", "A+"]))
        & (df["timeframe"].str.lower() == tf)
        & (df["atr_pct"] >= args.min_atr_pct)
        & (df["atr_pct"] <= args.max_atr_pct)
        & (df["adx_value"] >= args.min_adx)
        & (df["outcome"].isin(["WIN", "LOSS"]))
    ].copy()
    if args.split:
        split = pd.Timestamp(args.split, tz="UTC")
        ts = pd.to_datetime(g["timestamp"], utc=True)
        g = g[ts >= split].copy()
    return g


def _print_rule(label: str, subset: pd.DataFrame) -> None:
    recs = subset.to_dict(orient="records")
    s = summarize(recs, kept_only=False)
    med_tp = subset["tp_adr"].median() if "tp_adr" in subset and subset["tp_adr"].notna().any() else float("nan")
    med_atr = subset["atr_pct"].median() if len(subset) else float("nan")
    print(
        f"  {label:<28} n={s['n']:5d}  win={s['win_pct']:5.1f}%  "
        f"E[R]={s['expectancy_r']:6.3f}  PF={s['pf'] if s['pf'] is not None else float('nan'):5.2f}  "
        f"med ATR%={med_atr:.2f}  med TP×ADR={med_tp:.2f}"
    )


def main(argv=None) -> int:
    args = _parse_args(argv)
    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end) if args.end else date.today().replace(day=max(1, date.today().day - 1))
    if end < start:
        end = start
    tf = str(args.tf).lower()
    htf_rule = _HTF_MAP.get(tf, "1D")

    all_rows = []
    print(f"Collecting signals {start} → {end}  tf={tf}  ({len(args.symbols)} symbols)\n")
    for symbol in args.symbols:
        print(f"  {symbol} {tf} ...", end=" ", flush=True)
        df = load_klines(symbol, tf, start, end)
        if len(df) < 350:
            print(f"skip ({len(df)} bars)")
            continue
        batch = run_backtest(symbol, tf, df, htf_rule=htf_rule)
        all_rows.extend(batch)
        print(f"{len(batch)} signals")

    raw = results_to_dataframe(all_rows)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    raw.to_parquet(out_dir / "adr_range_raw.parquet", index=False)

    book = _frozen_aa(raw, args)
    if book.empty:
        print("\nNo closed OOS A/A+ rows after frozen gates. Download Vision cache?")
        return 1

    with_adr = book[book["tp_adr"].notna() & book["adr_pct"].notna()].copy()
    print(
        f"\nOOS≥{args.split}  4h A/A+  ADX≥{args.min_adx}  "
        f"ATR% {args.min_atr_pct}–{args.max_atr_pct}  (1.5/2.5 ATR SL/TP)\n"
    )
    print(f"  {'Rule':<28} {'n':>6}  {'win':>6}  {'E[R]':>7}  {'PF':>5}  context")
    print("  " + "-" * 72)
    _print_rule("baseline (frozen)", book)
    if len(with_adr) < len(book):
        print(f"  (ADR fields on {len(with_adr)}/{len(book)} rows — need ≥14 daily bars)")
    _print_rule("ATR band only", with_adr)
    _print_rule("tp_adr ≤ 1.00", with_adr[with_adr["tp_adr"] <= 1.0])
    _print_rule("tp_adr ≤ 1.25", with_adr[with_adr["tp_adr"] <= 1.25])
    _print_rule("sl_adr ≤ 0.60", with_adr[with_adr["sl_adr"].notna() & (with_adr["sl_adr"] <= 0.6)])
    _print_rule("tp_adr > 1.25 (stretch)", with_adr[with_adr["tp_adr"] > 1.25])
    _print_rule("tp in OOS ATR band + tp≤1ADR", with_adr[(with_adr["tp_adr"] <= 1.0)])

    book.to_parquet(out_dir / "adr_range_oos_aa.parquet", index=False)
    print(f"\nWrote {out_dir / 'adr_range_oos_aa.parquet'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())