"""Markdown reports for strategy walk-forward runs."""
from __future__ import annotations

import pandas as pd

from .strategy_spec import StrategySpec
from .summary_table import format_grade_table, grade_summary_rows


def build_markdown_report(
    spec: StrategySpec,
    *,
    raw: pd.DataFrame,
    gated: pd.DataFrame,
    bar_counts: dict[str, int],
    end_iso: str,
    spec_relpath: str,
) -> str:
    grades = set(spec.report_grades)
    parts = [
        f"# {spec.name} walk-forward (TEMA 7-component)\n",
        spec.description + "\n" if spec.description else "",
        f"Engine: `{spec.engine}`. End date: **{end_iso}**. "
        "Do not retune `W_*` on this sample.\n",
        "## Command\n",
        "```bash",
        "cd python",
        f"python -m backtest.strategy_run --spec {spec_relpath}",
        "```\n",
        "Prefetch data only:\n",
        "```bash",
        f"python -m backtest.fetch_data --spec {spec_relpath}",
        "```\n",
        "## Data coverage\n",
        "| Symbol/TF | Bars |",
        "|---|---:|",
    ]
    for k, n in sorted(bar_counts.items()):
        parts.append(f"| {k} | {n} |")
    parts.append("")
    parts.append(f"Raw signals: {len(raw)} · After gates: {len(gated)}\n")
    parts.append(
        f"Gates: ADX≥{spec.gates['min_adx']}, "
        f"ATR% {spec.gates['min_atr_pct']}–{spec.gates['max_atr_pct']}\n"
    )

    parts.append(f"## By symbol (OOS, grades {'/'.join(spec.report_grades)})\n")
    for sym in spec.symbols():
        split_d = spec.split_for(sym)
        split_ts = pd.Timestamp(split_d, tz="UTC")
        sym_df = gated[
            (gated["symbol"] == sym)
            & (gated["grade"].isin(grades))
            & (gated["timestamp"] >= split_ts)
        ]
        rows = grade_summary_rows(sym_df)
        parts.append(f"### {sym} OOS (≥ {split_d})\n\n{format_grade_table(rows)}\n")

    oos_mask = pd.Series(False, index=gated.index)
    for sym in spec.symbols():
        split_ts = pd.Timestamp(spec.split_for(sym), tz="UTC")
        oos_mask |= (gated["symbol"] == sym) & (gated["timestamp"] >= split_ts)
    combined = gated[oos_mask & gated["grade"].isin(grades)]
    parts.append("## Combined OOS (per-symbol split)\n")
    parts.append(
        f"### All {'/'.join(spec.report_grades)} OOS\n\n"
        f"{format_grade_table(grade_summary_rows(combined))}\n"
    )
    return "\n".join(parts)