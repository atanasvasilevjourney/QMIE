"""
TradFi + BTC walk-forward backtest (same TEMA engine as ``backtest.run``).

Vision where available; REST merge for short TradFi history.

    cd python
    python -m backtest.tradfi_run --tf 4h \\
      --btc-start 2024-01-01 --btc-split 2025-01-01 \\
      --tradfi-start 2025-12-01 --tradfi-split 2026-01-01 \\
      --min-adx 20 --min-atr-pct 0.4 --max-atr-pct 4.0
"""
from __future__ import annotations

import argparse
import logging
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from .data_loader import load_klines_merged
from .runner import run_backtest, results_to_dataframe
from .summary_table import format_grade_table, grade_summary_rows
from .tradfi_basket import BTC_SYMBOL, DEFAULT_BTC_TRADFI_SYMBOLS

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)

_HTF_MAP = {"1h": "4h", "4h": "1D", "1d": "1W"}
_WARMUP_MIN = 350


def _parse_args(argv=None):
    p = argparse.ArgumentParser(description="QMIE TradFi + BTC backtest")
    p.add_argument("--symbols", nargs="+", default=DEFAULT_BTC_TRADFI_SYMBOLS)
    p.add_argument("--tf", nargs="+", default=["4h"])
    p.add_argument("--end", default=str(date.today() - timedelta(days=1)))
    p.add_argument("--btc-start", default="2024-01-01")
    p.add_argument("--btc-split", default="2025-01-01")
    p.add_argument("--tradfi-start", default="2025-12-01")
    p.add_argument("--tradfi-split", default="2026-01-01")
    p.add_argument("--min-atr-pct", type=float, default=0.4)
    p.add_argument("--max-atr-pct", type=float, default=4.0)
    p.add_argument("--min-adx", type=float, default=20.0)
    p.add_argument("--min-grade", default="A",
                   help="Report focus grades A+/A only in headline; table keeps all")
    p.add_argument("--out", default=str(Path(__file__).parent / "results"))
    p.add_argument("--doc", default=str(Path(__file__).parent.parent.parent / "docs" / "tradfi-backtest-baseline.md"))
    return p.parse_args(argv)


def _start_for(symbol: str, args) -> date:
    if symbol.upper() == BTC_SYMBOL:
        return date.fromisoformat(args.btc_start)
    return date.fromisoformat(args.tradfi_start)


def _split_for(symbol: str, args) -> date:
    if symbol.upper() == BTC_SYMBOL:
        return date.fromisoformat(args.btc_split)
    return date.fromisoformat(args.tradfi_split)


def _apply_filters(df: pd.DataFrame, args) -> pd.DataFrame:
    out = df
    if args.min_atr_pct > 0 or args.max_atr_pct < 99:
        out = out[
            (out["atr_pct"] >= args.min_atr_pct) &
            (out["atr_pct"] <= args.max_atr_pct)
        ].copy()
    if args.min_adx > 0 and "adx_value" in out.columns:
        out = out[out["adx_value"] >= args.min_adx].copy()
    return out


def _report_slice(label: str, subset: pd.DataFrame) -> str:
    rows = grade_summary_rows(subset)
    return f"### {label}\n\n{format_grade_table(rows)}\n"


def main(argv=None) -> None:
    args = _parse_args(argv)
    end = date.fromisoformat(args.end)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    all_results = []
    bar_counts: dict[str, int] = {}
    for symbol in args.symbols:
        sym = symbol.upper()
        start = _start_for(sym, args)
        for tf in args.tf:
            key = f"{sym}/{tf}"
            print(f"  {key} ({start} → {end}) ...", end=" ", flush=True)
            htf_rule = _HTF_MAP.get(tf.lower(), "1D")
            df = load_klines_merged(sym, tf, start, end)
            bar_counts[key] = len(df)
            if len(df) < _WARMUP_MIN:
                print(f"skipped ({len(df)} bars)")
                continue
            results = run_backtest(sym, tf, df, htf_rule=htf_rule)
            all_results.extend(results)
            print(f"{len(results)} signals")

    raw = results_to_dataframe(all_results)
    gated = _apply_filters(raw, args)

    ts = pd.Timestamp.now().strftime("%Y%m%d_%H%M%S")
    stamped = out_dir / f"tradfi_btc_{ts}.parquet"
    latest = out_dir / "tradfi_btc_latest.parquet"
    gated.to_parquet(stamped, index=False)
    gated.to_parquet(latest, index=False)

    md_parts = [
        "# TradFi + BTC walk-forward (TEMA 7-component)\n",
        "Frozen measurement for **BTC control** + **Binance TradFi USDT perps**. "
        "Same engine as [`docs/backtest-baseline.md`](backtest-baseline.md). "
        "Do not retune `W_*` on this sample.\n",
        "## Command\n",
        "```bash",
        "cd python",
        "python -m backtest.tradfi_run --tf 4h \\",
        f"  --btc-start {args.btc_start} --btc-split {args.btc_split} \\",
        f"  --tradfi-start {args.tradfi_start} --tradfi-split {args.tradfi_split} \\",
        f"  --min-adx {args.min_adx} --min-atr-pct {args.min_atr_pct} --max-atr-pct {args.max_atr_pct}",
        "```\n",
        "## Data coverage\n",
        "| Symbol/TF | Bars loaded |",
        "|---|---:|",
    ]
    for k, n in sorted(bar_counts.items()):
        md_parts.append(f"| {k} | {n} |")
    md_parts.append("")
    md_parts.append(f"Raw signals: {len(raw)} · After ATR/ADX gates: {len(gated)}\n")

    # Per-symbol OOS for A/A+ focus
    md_parts.append("## By symbol (OOS, grades A+/A)\n")
    focus_grades = {"A+", "A"}
    for sym in args.symbols:
        sym_u = sym.upper()
        split_d = _split_for(sym_u, args)
        split_ts = pd.Timestamp(split_d, tz="UTC")
        sym_df = gated[
            (gated["symbol"] == sym_u) &
            (gated["grade"].isin(focus_grades)) &
            (gated["timestamp"] >= split_ts)
        ]
        md_parts.append(_report_slice(f"{sym_u} OOS (≥ {split_d})", sym_df))

    md_parts.append("## Combined OOS (BTC split vs TradFi split per row)\n")
    oos_rows = []
    for _, row in gated.iterrows():
        sym = row["symbol"]
        split_ts = pd.Timestamp(_split_for(sym, args), tz="UTC")
        if row["timestamp"] >= split_ts and row["grade"] in focus_grades:
            oos_rows.append(row)
    if oos_rows:
        oos_df = pd.DataFrame(oos_rows)
        md_parts.append(_report_slice("All A/A+ OOS", oos_df))
    else:
        md_parts.append("_No OOS A/A+ rows (short TradFi window or no signals)._ \n")

    doc_path = Path(args.doc)
    doc_path.parent.mkdir(parents=True, exist_ok=True)
    doc_text = "\n".join(md_parts)
    doc_path.write_text(doc_text, encoding="utf-8")

    print(f"\nGated signals: {len(gated)}")
    print(f"Saved: {latest}")
    print(f"Doc:   {doc_path}")


if __name__ == "__main__":
    main()