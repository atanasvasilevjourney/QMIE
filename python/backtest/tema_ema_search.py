"""
BTC Triple-EMA period search (IS objective, OOS report only).

    cd python
    pip install -r ../research/requirements.txt   # optuna optional
    python -m backtest.tema_ema_search --tf 4h --method both

Does NOT change live Pine/server defaults. ``do_not_promote`` on all outputs.
"""
from __future__ import annotations

import argparse
import itertools
import math
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from backtest.data_loader import load_klines
from backtest.run import _HTF_MAP
from backtest.runner import run_backtest
from scanner.signal_engine import WEIGHTS_NO_HTF, WEIGHTS_TMA_EMA199

try:
    import optuna
    from optuna.samplers import TPESampler

    optuna.logging.set_verbosity(optuna.logging.WARNING)
except ImportError:  # pragma: no cover
    optuna = None  # type: ignore
    TPESampler = None  # type: ignore

DEFAULT_FAST = (7, 9, 12, 15)
DEFAULT_MID = (55, 70, 90, 110)
DEFAULT_SLOW = (150, 199, 220, 250)


@dataclass(frozen=True)
class TmaSet:
    fast: int
    mid: int
    slow: int

    def valid(self) -> bool:
        return self.fast < self.mid < self.slow


@dataclass
class SliceKpis:
    n_signals: int
    n_closed: int
    win_pct: float
    expectancy_r: float
    profit_factor: float


def _kpis_from_results(
    results: list,
    *,
    since: pd.Timestamp | None,
    before: pd.Timestamp | None,
    grades: tuple[str, ...] = ("A+", "A"),
) -> SliceKpis:
    rows = results
    if since is not None:
        rows = [r for r in rows if r.timestamp >= since]
    if before is not None:
        rows = [r for r in rows if r.timestamp < before]
    rows = [r for r in rows if r.grade in grades]
    closed = [r for r in rows if r.outcome in ("WIN", "LOSS")]
    if not closed:
        return SliceKpis(len(rows), 0, float("nan"), float("nan"), float("nan"))
    wins = [r for r in closed if r.outcome == "WIN"]
    win_pct = len(wins) / len(closed)
    rr_mean = sum(r.rr_ratio for r in closed) / len(closed)
    exp = win_pct * rr_mean - (1.0 - win_pct)
    wins_r = sum(r.rr_ratio for r in wins)
    losses_r = float(len(closed) - len(wins))
    pf = wins_r / losses_r if losses_r else float("inf")
    return SliceKpis(len(rows), len(closed), win_pct, exp, pf)


def _run_cfg(
    df: pd.DataFrame,
    symbol: str,
    tf: str,
    tma: TmaSet,
    score: str,
    htf_rule: str,
):
    kw = dict(
        symbol=symbol,
        tf=tf,
        df_base=df,
        htf_rule=htf_rule,
        tma_fast=tma.fast,
        tma_mid=tma.mid,
        tma_slow=tma.slow,
    )
    if score == "tma_ema199":
        return run_backtest(
            **kw,
            weights=WEIGHTS_TMA_EMA199,
            use_htf=False,
            require_tma_ema_agree=True,
        )
    if score == "no_htf":
        return run_backtest(**kw, weights=WEIGHTS_NO_HTF, use_htf=False)
    return run_backtest(**kw)


def evaluate_tma(
    df: pd.DataFrame,
    symbol: str,
    tf: str,
    tma: TmaSet,
    *,
    split: pd.Timestamp,
    score: str,
) -> tuple[SliceKpis, SliceKpis]:
    htf_rule = _HTF_MAP.get(tf, "1D")
    results = _run_cfg(df, symbol, tf, tma, score, htf_rule)
    is_k = _kpis_from_results(results, since=None, before=split)
    oos_k = _kpis_from_results(results, since=split, before=None)
    return is_k, oos_k


def _objective_is(is_k: SliceKpis, *, min_closed: int) -> float:
    if is_k.n_closed < min_closed or not math.isfinite(is_k.expectancy_r):
        return -10.0
    # Primary: A/A+ expectancy R on IS; light reward for sample size stability
    return is_k.expectancy_r + 0.01 * min(is_k.n_closed, 500) / 500.0


def grid_search(
    df: pd.DataFrame,
    symbol: str,
    tf: str,
    split: pd.Timestamp,
    score: str,
    fast_vals: tuple[int, ...],
    mid_vals: tuple[int, ...],
    slow_vals: tuple[int, ...],
    min_closed: int,
) -> pd.DataFrame:
    rows = []
    for f, m, s in itertools.product(fast_vals, mid_vals, slow_vals):
        tma = TmaSet(f, m, s)
        if not tma.valid():
            continue
        is_k, oos_k = evaluate_tma(df, symbol, tf, tma, split=split, score=score)
        obj = _objective_is(is_k, min_closed=min_closed)
        rows.append(
            {
                "fast": f,
                "mid": m,
                "slow": s,
                "is_obj": obj,
                "is_closed": is_k.n_closed,
                "is_win_pct": is_k.win_pct,
                "is_E_R": is_k.expectancy_r,
                "is_PF": is_k.profit_factor,
                "oos_closed": oos_k.n_closed,
                "oos_win_pct": oos_k.win_pct,
                "oos_E_R": oos_k.expectancy_r,
                "oos_PF": oos_k.profit_factor,
            }
        )
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    return out.sort_values("is_obj", ascending=False).reset_index(drop=True)


def bayesian_search(
    df: pd.DataFrame,
    symbol: str,
    tf: str,
    split: pd.Timestamp,
    score: str,
    *,
    n_trials: int,
    seed: int,
    min_closed: int,
) -> tuple[TmaSet, pd.DataFrame]:
    htf_rule = _HTF_MAP.get(tf, "1D")
    trial_rows: list[dict] = []

    def objective(trial) -> float:
        f = trial.suggest_int("fast", 5, 21)
        m = trial.suggest_int("mid", 30, 130)
        s = trial.suggest_int("slow", 120, 280)
        tma = TmaSet(f, m, s)
        if not tma.valid():
            return -10.0
        results = _run_cfg(df, symbol, tf, tma, score, htf_rule)
        is_k = _kpis_from_results(results, since=None, before=split)
        oos_k = _kpis_from_results(results, since=split, before=None)
        obj = _objective_is(is_k, min_closed=min_closed)
        trial_rows.append(
            {
                "fast": f,
                "mid": m,
                "slow": s,
                "is_obj": obj,
                "is_closed": is_k.n_closed,
                "is_E_R": is_k.expectancy_r,
                "oos_closed": oos_k.n_closed,
                "oos_E_R": oos_k.expectancy_r,
            }
        )
        return obj

    if optuna is None or TPESampler is None:
        raise RuntimeError("optuna not installed — pip install -r research/requirements.txt")

    study = optuna.create_study(direction="maximize", sampler=TPESampler(seed=seed))
    study.optimize(objective, n_trials=n_trials, show_progress_bar=False)
    bp = study.best_params
    best = TmaSet(int(bp["fast"]), int(bp["mid"]), int(bp["slow"]))
    return best, pd.DataFrame(trial_rows)


def _parse_int_list(s: str, default: tuple[int, ...]) -> tuple[int, ...]:
    s = (s or "").strip()
    if not s:
        return default
    return tuple(int(x) for x in s.split(",") if x.strip())


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description="BTC TMA period grid / Bayesian search (IS fit)")
    p.add_argument("--symbol", default="BTCUSDT")
    p.add_argument("--tf", default="4h")
    p.add_argument("--start", default="2024-01-01")
    p.add_argument("--split", default="2025-01-01")
    p.add_argument("--end", default=str(date.today() - timedelta(days=1)))
    p.add_argument(
        "--score",
        choices=["full", "no_htf", "tma_ema199"],
        default="full",
        help="TEMA score variant (same as backtest.run)",
    )
    p.add_argument("--method", choices=["grid", "bayes", "both"], default="both")
    p.add_argument("--fast", default="", help="Grid fast lengths comma-sep, default 7,9,12,15")
    p.add_argument("--mid", default="", help="Grid mid lengths")
    p.add_argument("--slow", default="", help="Grid slow lengths")
    p.add_argument("--bayes-trials", type=int, default=32)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--min-closed", type=int, default=40, help="Min IS A/A+ closed trades")
    p.add_argument("--out", default=str(Path(__file__).parent / "results"))
    args = p.parse_args(argv)

    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end)
    split = pd.Timestamp(date.fromisoformat(args.split), tz="UTC")
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    df = load_klines(args.symbol, args.tf, start, end)
    print(
        f"TMA search {args.symbol} {args.tf} | {start}→{end} | split {args.split} | "
        f"score={args.score} | bars={len(df)}"
    )
    print("WARNING: IS-fit only. OOS columns are holdout — do not auto-promote to Pine/live.\n")

    frozen = TmaSet(9, 90, 199)
    is_f, oos_f = evaluate_tma(df, args.symbol, args.tf, frozen, split=split, score=args.score)
    print(
        f"Baseline 9/90/199 — IS A/A+ closed={is_f.n_closed} E[R]={is_f.expectancy_r:+.3f} PF={is_f.profit_factor:.2f}"
    )
    print(
        f"Baseline 9/90/199 — OOS A/A+ closed={oos_f.n_closed} E[R]={oos_f.expectancy_r:+.3f} PF={oos_f.profit_factor:.2f}\n"
    )

    fast_v = _parse_int_list(args.fast, DEFAULT_FAST)
    mid_v = _parse_int_list(args.mid, DEFAULT_MID)
    slow_v = _parse_int_list(args.slow, DEFAULT_SLOW)

    if args.method in ("grid", "both"):
        print(f"Grid search ({len(fast_v)}×{len(mid_v)}×{len(slow_v)} cube, fast<mid<slow)...")
        grid_df = grid_search(
            df, args.symbol, args.tf, split, args.score, fast_v, mid_v, slow_v, args.min_closed,
        )
        path = out_dir / f"tma_grid_{args.symbol}_{args.tf}_{args.score}.csv"
        grid_df.to_csv(path, index=False)
        print(f"Saved {path}")
        if not grid_df.empty:
            top = grid_df.head(5)
            print("\nTop 5 by IS objective (with OOS holdout):")
            print(
                top[
                    ["fast", "mid", "slow", "is_E_R", "is_PF", "oos_E_R", "oos_PF", "oos_closed"]
                ].to_string(index=False)
            )
        print()

    if args.method in ("bayes", "both"):
        print(f"Bayesian (Optuna TPE), {args.bayes_trials} trials...")
        best, trials = bayesian_search(
            df,
            args.symbol,
            args.tf,
            split,
            args.score,
            n_trials=args.bayes_trials,
            seed=args.seed,
            min_closed=args.min_closed,
        )
        path = out_dir / f"tma_bayes_trials_{args.symbol}_{args.tf}_{args.score}.csv"
        trials.sort_values("is_obj", ascending=False).to_csv(path, index=False)
        is_b, oos_b = evaluate_tma(df, args.symbol, args.tf, best, split=split, score=args.score)
        print(f"Best IS params: {best.fast}/{best.mid}/{best.slow}")
        print(
            f"  IS  A/A+ closed={is_b.n_closed} E[R]={is_b.expectancy_r:+.3f} PF={is_b.profit_factor:.2f}"
        )
        print(
            f"  OOS A/A+ closed={oos_b.n_closed} E[R]={oos_b.expectancy_r:+.3f} PF={oos_b.profit_factor:.2f}"
        )
        print(f"Saved trials {path}")


if __name__ == "__main__":
    main()