"""
Prefetch Binance Vision (+ REST fallback) for a strategy spec.

    cd python
    python -m backtest.fetch_data --spec ../strategy/tema-crypto-standard.yaml
"""
from __future__ import annotations

import argparse
import logging
from datetime import date

from .strategy_engine import fetch_strategy_data
from .strategy_spec import default_end, load_strategy_spec

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description="Prefetch klines for strategy YAML")
    p.add_argument("--spec", required=True)
    p.add_argument("--end", default=None)
    args = p.parse_args(argv)
    spec = load_strategy_spec(args.spec)
    end = date.fromisoformat(args.end) if args.end else default_end()
    counts = fetch_strategy_data(spec, end)
    short = {k: v for k, v in counts.items() if v < 350}
    if short:
        print("Warning: <350 bars (may need BACKTEST_FAPI_BASE REST):", short)
    print(f"Cached {len(counts)} series through {end}")


if __name__ == "__main__":
    main()