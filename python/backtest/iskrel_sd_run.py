"""CLI: Iskrel S/D backtest vs QMIE TEMA baseline (Vision klines)."""
from __future__ import annotations

import argparse
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from backtest.data_loader import load_klines, resample_ohlcv
from backtest.run import _HTF_MAP, _DEFAULT_SYMBOLS
from backtest.runner import run_backtest, results_to_dataframe
from iskrel_sd.backtest import run_sd_backtest, summarize_rows
from iskrel_sd.exhaustion import ExhaustionConfig


def _kpis(rows, split: pd.Timestamp | None, label: str) -> None:
    if split is None:
        sub = rows
        print(f"\n{label} (all): {summarize_rows(sub)}")
        return
    is_r = [r for r in rows if r.timestamp < split]
    oos_r = [r for r in rows if r.timestamp >= split]
    print(f"\n{label} IS (< {split.date()}):  {summarize_rows(is_r)}")
    print(f"{label} OOS (>= {split.date()}): {summarize_rows(oos_r)}")
    print(f"{label} ALL: {summarize_rows(rows)}")


def _tema_kpis(df_sig, split: pd.Timestamp | None) -> None:
    if df_sig.empty:
        print("\nTEMA: no signals")
        return
    closed = df_sig[df_sig["outcome"].isin(["WIN", "LOSS"])]
    if split is not None:
        for name, mask in (
            ("TEMA A/A+ IS", closed["timestamp"] < split),
            ("TEMA A/A+ OOS", closed["timestamp"] >= split),
        ):
            g = closed[mask & closed["grade"].isin(["A+", "A"])]
            if g.empty:
                print(f"\n{name}: no closed")
                continue
            wins = g[g["outcome"] == "WIN"]
            wp = len(wins) / len(g)
            exp = wp * g["rr_ratio"].mean() - (1 - wp)
            pf = wins["rr_ratio"].sum() / max(1.0, float(len(g) - len(wins)))
            print(f"\n{name}: n={len(g)} win%={wp*100:.1f} E[R]={exp:+.3f} PF={pf:.2f}")


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description="Iskrel S/D + QMIE comparison backtest")
    p.add_argument("--symbols", nargs="+", default=["BTCUSDT", "ETHUSDT", "SOLUSDT"])
    p.add_argument("--tf", default="4h")
    p.add_argument("--start", default="2024-01-01")
    p.add_argument("--end", default=str(date.today() - timedelta(days=1)))
    p.add_argument("--split", default="2025-01-01")
    p.add_argument("--require-tema", action="store_true", default=False)
    p.add_argument("--tema", action="store_true", help="Require TEMA A/A+ confluence")
    p.add_argument("--no-tema", action="store_true", help="Alias: zones / exhaustion only")
    p.add_argument("--lane", default="exhaustion", choices=("exhaustion", "ftmo"))
    p.add_argument("--require-exhaustion", action="store_true", default=True)
    p.add_argument("--no-exhaustion", action="store_true", help="Zone taps without RSI/ADX gate")
    p.add_argument("--min-adx", type=float, default=20.0)
    p.add_argument("--tp-rr", type=float, default=2.0)
    p.add_argument("--compare-tema", action="store_true", default=False)
    p.add_argument("--out", default=str(Path(__file__).parent / "results"))
    args = p.parse_args(argv)

    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end)
    split = pd.Timestamp(date.fromisoformat(args.split), tz="UTC")
    require_tema = (args.require_tema or args.tema) and not args.no_tema
    require_exhaustion = args.require_exhaustion and not args.no_exhaustion
    ex_cfg = ExhaustionConfig()
    htf = _HTF_MAP.get(args.tf, "1D")

    all_sd = []
    print(
        f"Iskrel S/D backtest | tf={args.tf} | {start}→{end} | split {args.split} | "
        f"lane={args.lane} exhaustion={require_exhaustion} require_tema={require_tema} "
        f"min_adx={args.min_adx} tp_rr={args.tp_rr}"
    )

    for sym in args.symbols:
        print(f"  loading {sym}...", flush=True)
        df = load_klines(sym, args.tf, start, end)
        if len(df) < 350:
            print(f"    skip ({len(df)} bars)")
            continue
        df_htf = resample_ohlcv(df, htf) if htf else None
        df_daily = resample_ohlcv(df, "1D")
        rows = run_sd_backtest(
            df,
            symbol=sym,
            timeframe=args.tf,
            htf_df=df_htf,
            daily_df=df_daily,
            require_tema=require_tema,
            min_adx=args.min_adx,
            tp_rr=args.tp_rr,
            lane=args.lane,
            require_exhaustion=require_exhaustion,
            exhaustion_cfg=ex_cfg,
        )
        all_sd.extend(rows)
        print(f"    S/D setups: {len(rows)} closed={sum(1 for r in rows if r.outcome in ('WIN','LOSS'))}")

        if args.compare_tema:
            tema_res = run_backtest(sym, args.tf, df, htf_rule=htf)
            df_t = results_to_dataframe(tema_res)
            df_t = df_t[df_t["grade"].isin(["A+", "A"])]
            if not df_t.empty:
                out_dir = Path(args.out)
                out_dir.mkdir(parents=True, exist_ok=True)
                df_t.to_parquet(out_dir / f"tema_{sym}_{args.tf}.parquet", index=False)

    _kpis(all_sd, split, "Iskrel S/D (2R SL/TP from zone)")

    if args.compare_tema and len(args.symbols) == 1:
        df = results_to_dataframe(
            run_backtest(args.symbols[0], args.tf, load_klines(args.symbols[0], args.tf, start, end), htf_rule=htf)
        )
        _tema_kpis(df, split)


if __name__ == "__main__":
    main()