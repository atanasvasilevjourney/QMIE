"""Replay one rule on a CSV or a Vision-cached symbol.

Examples:
  python -m rule_engine.backtest --rule trend_stack --csv bars.csv
  python -m rule_engine.backtest --rule trend_stack --symbol BTCUSDT --timeframe 4h

CSV needs columns open,high,low,close,volume and a UTC datetime index column
named time or open_time.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import pandas as pd

from rule_engine.config import load_rule_engine_config
from rule_engine.registry import get_rule
from rule_engine.walkforward import walk_rule


def load_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    col = "time" if "time" in df.columns else "open_time"
    df[col] = pd.to_datetime(df[col], utc=True)
    df = df.set_index(col).sort_index()
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.dropna(subset=["open", "high", "low", "close", "volume"])


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="QMIE rule walk-forward (signal-only)")
    p.add_argument("--rule", required=True)
    p.add_argument("--csv", type=Path)
    p.add_argument("--symbol", default="BTCUSDT")
    p.add_argument("--timeframe", default="4h")
    p.add_argument("--start", default="2024-01-01")
    p.add_argument("--end", default="2024-06-01")
    p.add_argument("--config", type=Path, default=Path("configs/rule_engine_v1.yaml"))
    args = p.parse_args(argv)
    rule = get_rule(args.rule)
    if rule is None:
        print(f"unknown rule {args.rule}", file=sys.stderr)
        return 2
    if args.csv:
        df = load_csv(args.csv)
    else:
        from backtest.data_loader import load_klines

        df = load_klines(
            args.symbol,
            args.timeframe,
            date.fromisoformat(args.start),
            date.fromisoformat(args.end),
        )
    cfg = load_rule_engine_config(args.config) if args.config.exists() else None
    params = dict((cfg.params.get(rule.rule_id) if cfg else None) or {})
    min_bars = cfg.scan.min_bars if cfg else 80
    report = walk_rule(
        df,
        rule,
        symbol=args.symbol,
        timeframe=args.timeframe,
        params=params,
        min_bars=min_bars,
    )
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
