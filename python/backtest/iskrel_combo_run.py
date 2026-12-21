"""Compare S/D exhaustion, liq sweep, and same-bar combo (Vision klines)."""
from __future__ import annotations

import argparse
from datetime import date, timedelta

import pandas as pd

from backtest.data_loader import load_klines, resample_ohlcv
from backtest.run import _HTF_MAP
from iskrel_combo.backtest import run_combo_backtest, summarize_combo
from iskrel_liq.backtest import run_liq_backtest, summarize_rows as summarize_liq
from iskrel_sd.backtest import run_sd_backtest, summarize_rows as summarize_sd
from iskrel_sd.exhaustion import ExhaustionConfig


def _print_block(label: str, summary: dict) -> None:
    if not summary.get("n"):
        print(f"  {label}: n=0")
        return
    print(
        f"  {label}: n={int(summary['n'])} "
        f"win%={summary['win_pct']*100:.1f} "
        f"E[R]={summary['expectancy_r']:+.3f} "
        f"PF={summary['pf']:.2f}"
    )


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description="Iskrel S/D + liq combo comparison")
    p.add_argument("--symbols", nargs="+", default=["BTCUSDT", "ETHUSDT", "SOLUSDT"])
    p.add_argument("--tf", default="4h")
    p.add_argument("--start", default="2024-06-01")
    p.add_argument("--end", default=str(date.today() - timedelta(days=1)))
    p.add_argument("--split", default="2025-01-01")
    p.add_argument(
        "--sd-zones-only",
        action="store_true",
        help="S/D without exhaustion gate (test overlap with liq)",
    )
    p.add_argument(
        "--liq-window-bars",
        type=int,
        default=0,
        help="Allow liq sweep up to N bars before S/D bar (0 = same bar only)",
    )
    args = p.parse_args(argv)

    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end)
    split = pd.Timestamp(date.fromisoformat(args.split), tz="UTC")
    htf = _HTF_MAP.get(args.tf, "1D")
    ex_cfg = ExhaustionConfig()

    print(
        f"Iskrel combo test | tf={args.tf} | {start}→{end} | split {args.split}",
        flush=True,
    )

    all_sd, all_liq, all_combo = [], [], []
    for sym in args.symbols:
        print(f"\n{sym}:", flush=True)
        df = load_klines(sym, args.tf, start, end)
        if len(df) < 350:
            print("  skip (short history)")
            continue
        htf_df = resample_ohlcv(df, htf) if htf else None
        daily = resample_ohlcv(df, "1D")

        req_ex = not args.sd_zones_only
        sd_rows = run_sd_backtest(
            df,
            symbol=sym,
            timeframe=args.tf,
            htf_df=htf_df,
            daily_df=daily,
            require_tema=False,
            lane="exhaustion",
            require_exhaustion=req_ex,
            exhaustion_cfg=ex_cfg,
        )
        liq_rows = run_liq_backtest(
            df,
            symbol=sym,
            timeframe=args.tf,
            htf_df=htf_df,
            daily_df=daily,
            require_tema=False,
        )
        combo_rows = run_combo_backtest(
            df,
            symbol=sym,
            timeframe=args.tf,
            htf_df=htf_df,
            daily_df=daily,
            exhaustion_cfg=ex_cfg,
            require_sd_exhaustion=req_ex,
            liq_window_bars=args.liq_window_bars,
        )
        all_sd.extend(sd_rows)
        all_liq.extend(liq_rows)
        all_combo.extend(combo_rows)
        print(f"  raw signals: S/D={len(sd_rows)} liq={len(liq_rows)} combo={len(combo_rows)}")

    def slice_rows(rows, ts_key="timestamp"):
        is_r = [r for r in rows if getattr(r, ts_key) < split]
        oos_r = [r for r in rows if getattr(r, ts_key) >= split]
        return is_r, oos_r

    for title, rows, summ in [
        (
            "S/D zones" + (" + exhaustion" if not args.sd_zones_only else ""),
            all_sd,
            summarize_sd,
        ),
        ("Liq sweep", all_liq, summarize_liq),
        ("Combo (same bar)", all_combo, summarize_combo),
    ]:
        print(f"\n=== {title} ===")
        is_r, oos_r = slice_rows(rows)
        _print_block("IS", summ(is_r))
        _print_block("OOS", summ(oos_r))
        _print_block("ALL", summ(rows))

    if all_combo:
        print("\nSample combo trades (last 5 closed):")
        closed = [r for r in all_combo if r.outcome in ("WIN", "LOSS")]
        for r in closed[-5:]:
            print(
                f"  {r.timestamp.date()} {r.symbol} {r.side} "
                f"zone={r.zone_kind} pool={r.pool_kind} → {r.outcome} "
                f"R={r.realized_r:+.2f}"
            )


if __name__ == "__main__":
    main()