"""Backtest summary tables (shared by ``run`` and ``tradfi_run``)."""
from __future__ import annotations

import math

import pandas as pd


def grade_summary_rows(subset: pd.DataFrame) -> list[dict]:
    if subset.empty or "outcome" not in subset.columns:
        return []
    closed = subset[subset["outcome"] != "OPEN"]
    if closed.empty:
        return []
    grade_order = ["A+", "A", "B", "C"]
    rows: list[dict] = []
    for g in grade_order:
        g_df = closed[closed["grade"] == g]
        if len(g_df) == 0:
            continue
        win_rate = (g_df["outcome"] == "WIN").mean()
        avg_rr = g_df["rr_ratio"].mean()
        expectancy = win_rate * avg_rr - (1 - win_rate) * 1.0
        wins_r = g_df.loc[g_df["outcome"] == "WIN", "rr_ratio"].sum()
        losses_r = float(len(g_df[g_df["outcome"] == "LOSS"]))
        pf = wins_r / losses_r if losses_r > 0 else float("inf")
        r_series = g_df["realized_r"].dropna()
        r_std = r_series.std()
        sqn = (r_series.mean() / r_std * math.sqrt(len(r_series)) if r_std > 0 else 0.0)
        rows.append({
            "grade": g,
            "signals": len(subset[subset["grade"] == g]),
            "closed": len(g_df),
            "win_pct": round(100 * win_rate, 1),
            "avg_rr": round(avg_rr, 2),
            "expectancy_r": round(expectancy, 3),
            "profit_factor": round(pf, 2) if pf != float("inf") else None,
            "sqn": round(sqn, 2),
        })
    return rows


def format_grade_table(rows: list[dict]) -> str:
    if not rows:
        return "_no closed trades_"
    df = pd.DataFrame(rows)
    try:
        return df.to_markdown(index=False)
    except ImportError:
        return "```\n" + df.to_string(index=False) + "\n```"