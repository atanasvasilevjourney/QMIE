"""Backward-compatible entrypoint → ``strategy/tema-tradfi.yaml``."""
from __future__ import annotations

import sys
from pathlib import Path

from .strategy_run import main as strategy_main

_DEFAULT_SPEC = Path(__file__).resolve().parents[2] / "strategy" / "tema-tradfi.yaml"


def main(argv=None) -> None:
    args = list(argv) if argv is not None else sys.argv[1:]
    if not any(a.startswith("--spec") for a in args):
        args = ["--spec", str(_DEFAULT_SPEC), *args]
    strategy_main(args)


if __name__ == "__main__":
    main()