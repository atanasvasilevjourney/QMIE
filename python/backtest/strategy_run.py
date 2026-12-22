"""
YAML-driven TEMA walk-forward (crypto standard + TradFi).

    cd python
    python -m backtest.strategy_run --spec ../strategy/tema-crypto-standard.yaml
    python -m backtest.strategy_run --spec ../strategy/tema-tradfi.yaml
"""
from __future__ import annotations

import argparse
import logging
from datetime import date
from pathlib import Path

import pandas as pd

from .strategy_engine import run_strategy_spec
from .strategy_report import build_markdown_report
from .strategy_spec import default_end, load_strategy_spec

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def _parse_args(argv=None):
    p = argparse.ArgumentParser(description="QMIE YAML strategy backtest")
    p.add_argument("--spec", required=True, help="Path to strategy YAML under repo strategy/")
    p.add_argument("--end", default=None, help="End date YYYY-MM-DD (default: yesterday)")
    p.add_argument("--tf", nargs="+", default=None, help="Override spec timeframes")
    p.add_argument("--symbols", nargs="+", default=None, help="Override symbol list (flat specs)")
    p.add_argument("--out", default=str(Path(__file__).parent / "results"))
    p.add_argument("--no-doc", action="store_true")
    return p.parse_args(argv)


def main(argv=None) -> None:
    args = _parse_args(argv)
    spec = load_strategy_spec(args.spec)
    end = date.fromisoformat(args.end) if args.end else default_end()

    if args.tf:
        spec.timeframes = [t.lower() for t in args.tf]
    if args.symbols:
        syms = [s.upper() for s in args.symbols]
        start = spec.start_for(syms[0])
        split = spec.split_for(syms[0])
        from .strategy_spec import SymbolWindow

        spec.symbol_windows = [
            SymbolWindow(s, start, split, "override") for s in syms
        ]

    print(f"Strategy {spec.name}: {len(spec.symbol_windows)} symbols, "
          f"TFs={spec.timeframes}, end={end}\n")

    raw, gated, bar_counts = run_strategy_spec(spec, end)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = pd.Timestamp.now().strftime("%Y%m%d_%H%M%S")
    stamped = out_dir / f"{spec.name}_{ts}.parquet"
    latest = out_dir / spec.parquet_name
    gated.to_parquet(stamped, index=False)
    gated.to_parquet(latest, index=False)

    print(f"\nGated signals: {len(gated)}")
    print(f"Saved: {latest}")

    if not args.no_doc:
        from .strategy_spec import REPO_ROOT

        try:
            spec_rel = str(spec.source_path.relative_to(REPO_ROOT))
        except ValueError:
            spec_rel = str(spec.source_path)
        md = build_markdown_report(
            spec,
            raw=raw,
            gated=gated,
            bar_counts=bar_counts,
            end_iso=str(end),
            spec_relpath=spec_rel,
        )
        spec.doc_path.parent.mkdir(parents=True, exist_ok=True)
        spec.doc_path.write_text(md, encoding="utf-8")
        print(f"Doc:   {spec.doc_path}")


if __name__ == "__main__":
    main()