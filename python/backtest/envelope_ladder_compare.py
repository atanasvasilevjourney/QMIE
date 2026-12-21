"""
Compare envelope exit rules: legacy 50/50 mid/runner vs TP1 ladders (1R vs Keltner mid).

Usage:
    cd python
    python -m backtest.envelope_ladder_compare --symbols BTCUSDT --tf 15m \\
        --start 2024-01-01 --split 2025-01-01
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from backtest.data_loader import load_klines
from backtest.envelope_ladder import LadderPlan, evaluate_ladder
from backtest.envelope_runner import _evaluate_scaled, default_config
from channel.features import build_feature_frame
from channel.signals import eval_envelope_reversion


@dataclass
class LadderRow:
    symbol: str
    timeframe: str
    timestamp: pd.Timestamp
    side: str
    plan_id: str
    outcome: str
    realized_r: float | None
    tp1_hit: bool
    tp2_hit: bool
    tp3_hit: bool


def _run_plan(
    symbol: str,
    tf: str,
    df: pd.DataFrame,
    feats: pd.DataFrame,
    *,
    plan_id: str,
    plan: LadderPlan,
    max_lookahead: int,
) -> list[LadderRow]:
    cfg = default_config()
    rows: list[LadderRow] = []
    start = cfg.min_bars
    for i in range(start, len(feats)):
        setup = eval_envelope_reversion(symbol, tf, feats, i, cfg)
        if setup is None:
            continue
        side_s = setup.side.value
        entry = setup.signal_price
        sl = setup.stop_loss
        f = setup.features
        outcome, _, realized, h1, h2, h3 = evaluate_ladder(
            df,
            i,
            side_s,
            entry,
            sl,
            kc_mid=float(f["kc_mid"]),
            kc_upper=float(f["kc_upper"]),
            kc_lower=float(f["kc_lower"]),
            plan=plan,
            max_lookahead=max_lookahead,
        )
        rows.append(
            LadderRow(
                symbol=symbol,
                timeframe=tf,
                timestamp=feats.index[i],
                side=side_s,
                plan_id=plan_id,
                outcome=outcome,
                realized_r=realized,
                tp1_hit=h1,
                tp2_hit=h2,
                tp3_hit=h3,
            )
        )
    return rows


def _legacy_scaled_rows(symbol: str, tf: str, df: pd.DataFrame, feats: pd.DataFrame, max_lookahead: int):
    cfg = default_config()
    out = []
    start = cfg.min_bars
    for i in range(start, len(feats)):
        setup = eval_envelope_reversion(symbol, tf, feats, i, cfg)
        if setup is None:
            continue
        side_s = setup.side.value
        entry = setup.signal_price
        sl = setup.stop_loss
        kc_mid = float(setup.features["kc_mid"])
        if side_s == "BUY":
            tp_mid, tp_runner = kc_mid, float(setup.features["kc_upper"])
        else:
            tp_mid, tp_runner = kc_mid, float(setup.features["kc_lower"])
        outcome, _, realized, mid_hit, runner_hit = _evaluate_scaled(
            df, i, side_s, entry, sl, tp_mid, tp_runner, max_lookahead=max_lookahead
        )
        out.append(
            {
                "timestamp": feats.index[i],
                "outcome": outcome,
                "realized_r": realized,
                "mid_hit": mid_hit,
                "runner_hit": runner_hit,
            }
        )
    return pd.DataFrame(out)


def _metrics(df: pd.DataFrame, *, label: str) -> dict[str, float | str | int]:
    if df.empty:
        return {"label": label, "n": 0}
    closed = df[df["realized_r"].notna() & (df["outcome"] != "OPEN")]
    partial = df[df["outcome"] == "OPEN"]
    row: dict[str, float | str | int] = {
        "label": label,
        "n": len(df),
        "resolved": len(closed),
        "open_partial": len(partial),
    }
    if closed.empty:
        return row
    exp = float(closed["realized_r"].mean())
    wr = float((closed["realized_r"] > 0).mean())
    wins = closed[closed["realized_r"] > 0]["realized_r"].sum()
    losses = abs(closed[closed["realized_r"] <= 0]["realized_r"].sum())
    pf = float(wins / losses) if losses else float("inf")
    row.update({"e_r": exp, "win_pct": 100 * wr, "pf": pf})
    if "tp1_hit" in df.columns:
        row["tp1_hit_pct"] = 100 * float(df["tp1_hit"].mean())
        row["tp3_hit_pct"] = 100 * float(df["tp3_hit"].mean())
    if "mid_hit" in df.columns:
        row["mid_hit_pct"] = 100 * float(df["mid_hit"].mean())
        row["runner_hit_pct"] = 100 * float(df["runner_hit"].mean())
    return row


def _fmt(m: dict) -> str:
    if m.get("n", 0) == 0:
        return f"{m['label']}: no signals"
    base = (
        f"{m['label']}: n={m['n']} resolved={m.get('resolved', 0)} "
        f"E[R]={m.get('e_r', 0):+.3f} win%={m.get('win_pct', 0):.1f} "
        f"PF={m.get('pf', 0):.2f}"
    )
    extra = []
    if "tp1_hit_pct" in m:
        extra.append(f"tp1%={m['tp1_hit_pct']:.1f} tp3%={m['tp3_hit_pct']:.1f}")
    if "mid_hit_pct" in m:
        extra.append(f"mid%={m['mid_hit_pct']:.1f} run%={m['runner_hit_pct']:.1f}")
    return base + (" " + " ".join(extra) if extra else "")


def _parse_args(argv=None):
    p = argparse.ArgumentParser(description="Compare envelope exit ladders")
    p.add_argument("--symbols", nargs="+", default=["BTCUSDT"])
    p.add_argument("--tf", nargs="+", default=["15m"])
    p.add_argument("--start", default=str(date.today() - timedelta(days=730)))
    p.add_argument("--end", default=str(date.today() - timedelta(days=1)))
    p.add_argument("--split", default="2025-01-01")
    p.add_argument("--lookahead", type=int, default=100)
    p.add_argument(
        "--out",
        default=str(Path(__file__).parent / "results" / "envelope_ladder_compare.md"),
    )
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = _parse_args(argv)
    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end)
    split_ts = pd.Timestamp(date.fromisoformat(args.split), tz="UTC")
    cfg = default_config()

    sections: list[str] = [
        "# Envelope exit ladder comparison",
        f"Window: {start} → {end} | OOS split ≥ {args.split}",
        f"Legs: 30% TP1 → BE → 30% TP2 @ 1.5R → 40% runner @ opposite Keltner band",
        "",
    ]

    pick_votes: dict[str, int] = {"ladder_tp1_1r_be": 0, "ladder_tp1_mid_be": 0}

    for symbol in args.symbols:
        for tf in args.tf:
            print(f"{symbol} {tf} ...", flush=True)
            try:
                df = load_klines(symbol, tf, start, end)
            except Exception as e:
                sections.append(f"## {symbol} {tf}\n\nLoad error: {e}\n")
                continue
            if len(df) < cfg.min_bars + 10:
                sections.append(f"## {symbol} {tf}\n\nToo few bars: {len(df)}\n")
                continue
            feats = build_feature_frame(df, cfg)

            block = [f"## {symbol} {tf}", ""]
            metrics_all: list[dict] = []

            leg_df = pd.DataFrame(
                [
                    r.__dict__
                    for r in _run_plan(
                        symbol,
                        tf,
                        df,
                        feats,
                        plan_id="ladder_tp1_1r_be",
                        plan=LadderPlan(tp1_mode="1r"),
                        max_lookahead=args.lookahead,
                    )
                ]
            )
            mid_df = pd.DataFrame(
                [
                    r.__dict__
                    for r in _run_plan(
                        symbol,
                        tf,
                        df,
                        feats,
                        plan_id="ladder_tp1_mid_be",
                        plan=LadderPlan(tp1_mode="kc_mid"),
                        max_lookahead=args.lookahead,
                    )
                ]
            )
            legacy_df = _legacy_scaled_rows(symbol, tf, df, feats, args.lookahead)

            for name, frame in [
                ("legacy_50_mid_runner", legacy_df),
                ("ladder_tp1_1r_be", leg_df),
                ("ladder_tp1_mid_be", mid_df),
            ]:
                for label, part in [
                    ("ALL", frame),
                    ("IS", frame[frame["timestamp"] < split_ts]),
                    ("OOS", frame[frame["timestamp"] >= split_ts]),
                ]:
                    m = _metrics(part, label=f"{name} {label}")
                    metrics_all.append(m)
                    block.append(_fmt(m))

            block.append("")
            oos_1r = _metrics(leg_df[leg_df["timestamp"] >= split_ts], label="ladder_tp1_1r_be OOS")
            oos_mid = _metrics(mid_df[mid_df["timestamp"] >= split_ts], label="ladder_tp1_mid_be OOS")
            if oos_1r.get("e_r", -999) > oos_mid.get("e_r", -999):
                winner = "ladder_tp1_1r_be (TP1 @ 1R)"
                pick_votes["ladder_tp1_1r_be"] += 1
            else:
                winner = "ladder_tp1_mid_be (TP1 @ Keltner mid)"
                pick_votes["ladder_tp1_mid_be"] += 1
            block.append(f"**OOS pick for {symbol} {tf}:** {winner}")
            block.append("")
            sections.extend(block)
            print("\n".join(block[-6:]))

    sections.extend(
        [
            "## Recommendation",
            "",
            f"- OOS E[R] wins: TP1@1R={pick_votes['ladder_tp1_1r_be']}, "
            f"TP1@mid={pick_votes['ladder_tp1_mid_be']} (per symbol×tf slice).",
            "- Prefer the plan with higher **OOS E[R]** and PF ≥ 1 on the timeframe you trade (15m channel).",
            "- Both ladders include **BE after TP1**; legacy 50/50 has no BE (included as baseline only).",
            "",
        ]
    )
    if pick_votes["ladder_tp1_1r_be"] > pick_votes["ladder_tp1_mid_be"]:
        sections.append("**Default rule:** `ladder_tp1_1r_be` — TP1 at **1R**, then BE, TP2 @ 1.5R, runner @ band.")
    elif pick_votes["ladder_tp1_mid_be"] > pick_votes["ladder_tp1_1r_be"]:
        sections.append(
            "**Default rule:** `ladder_tp1_mid_be` — TP1 at **Keltner mid**, then BE, TP2 @ 1.5R, runner @ band."
        )
    else:
        sections.append("**Default rule:** tie on OOS — use **Keltner mid** for TP1 (matches channel geometry on desk).")

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(sections)
    out_path.write_text(text, encoding="utf-8")
    print(f"\nWrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())