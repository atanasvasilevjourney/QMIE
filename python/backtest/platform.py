"""
Iskrel / QMIE unified backtest dispatcher (signal-only, Vision klines).

Usage:
    cd python
    python -m backtest.platform tema --start 2024-01-01 --split 2025-01-01
    python -m backtest.platform channel --symbols BTCUSDT ETHUSDT --tf 4h
    python -m backtest.platform rule --rule trend_stack --symbol BTCUSDT --timeframe 4h
    python -m backtest.platform list
"""
from __future__ import annotations

import argparse
from pathlib import Path

ENGINES = ("tema", "channel", "envelope", "rule", "overlay", "adr_range", "coil", "prop")


def _run_tema(rest: list[str]) -> int:
    from backtest import run as tema_run

    return tema_run.main(rest)


def _run_channel(rest: list[str]) -> int:
    from backtest import channel_run

    return channel_run.main(rest)


def _run_envelope(rest: list[str]) -> int:
    from backtest import envelope_run

    return envelope_run.main(rest)


def _run_rule(rest: list[str]) -> int:
    from rule_engine import backtest as rule_bt

    return rule_bt.main(rest)


def _run_overlay(rest: list[str]) -> int:
    from backtest import overlay_run

    return overlay_run.main(rest)


def _run_adr_range(rest: list[str]) -> int:
    from backtest import adr_range_run

    return adr_range_run.main(rest)


def _run_coil(rest: list[str]) -> int:
    from backtest import coil_tema_book

    coil_tema_book.main(rest)
    return 0


def _run_prop(rest: list[str]) -> int:
    from backtest import prop_mc

    return prop_mc.main(rest)


def _cmd_list(_: argparse.Namespace) -> int:
    root = Path(__file__).resolve().parent
    print("Iskrel backtest engines (python -m backtest.platform <engine> ...)")
    for name in ENGINES:
        print(f"  {name}")
    print("\nTEMA:     frozen 7-component scanner (backtest.run)")
    print("Channel:  Donchian breakout/MR (channel_run)")
    print("Envelope: Keltner band MR 50%% mid / runner (envelope_run)")
    print("Rule:     terminal rule walk-forward (rule_engine.backtest)")
    print("Overlay:  KovaView gates on TEMA slice (overlay_run)")
    print("Adr_range: ATR% + ADR target rule ablation (adr_range_run)")
    print("Coil:     radar coil + TEMA book sim (coil_tema_book)")
    print("Prop:     Breakout Turbo Monte Carlo (prop_mc)")
    print(f"\nParquet results: {root / 'results'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Iskrel Crypto unified backtest entry (delegates to engine CLIs)",
    )
    parser.add_argument(
        "engine",
        nargs="?",
        choices=["list", *ENGINES],
        default="list",
        help="backtest engine (default: list)",
    )
    args, rest = parser.parse_known_args(argv)
    if args.engine == "list":
        return _cmd_list(args)
    dispatch = {
        "tema": _run_tema,
        "channel": _run_channel,
        "envelope": _run_envelope,
        "rule": _run_rule,
        "overlay": _run_overlay,
        "adr_range": _run_adr_range,
        "coil": _run_coil,
        "prop": _run_prop,
    }
    return dispatch[args.engine](rest)


if __name__ == "__main__":
    raise SystemExit(main())