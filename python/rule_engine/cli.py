"""CLI: python -m rule_engine.cli screener | catalog."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _cmd_catalog(_: argparse.Namespace) -> int:
    from rule_engine.engine import catalog_payload

    print(json.dumps({"rules": catalog_payload()}, indent=2))
    return 0


def _cmd_screener(args: argparse.Namespace) -> int:
    from config import get_settings
    from rule_engine.config import load_rule_engine_config
    from rule_engine.live_scan import build_rule_screener
    from scanner.exchange_clients import get_client

    s = get_settings()
    cfg_path = ROOT / args.config
    cfg = load_rule_engine_config(cfg_path)
    if args.rule_id:
        cfg = cfg.model_copy(deep=True)
        cfg.rules_enabled = [args.rule_id]

    async def run() -> dict:
        client = get_client(s.scan_data_source)
        try:
            symbols = s.symbols_static
            return await build_rule_screener(
                client,
                symbols,
                timeframe=args.timeframe,
                cfg=cfg,
                max_symbols=args.limit,
            )
        finally:
            await client.close()

    out = asyncio.run(run())
    print(json.dumps(out, indent=2, default=str))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="rule_engine")
    sub = p.add_subparsers(dest="cmd", required=True)
    c1 = sub.add_parser("catalog", help="list built-in rules")
    c1.set_defaults(func=_cmd_catalog)
    c2 = sub.add_parser("screener", help="scan static symbols from .env")
    c2.add_argument("--config", default="configs/rule_engine_v1.yaml")
    c2.add_argument("--timeframe", default="4h")
    c2.add_argument("--rule-id", default="")
    c2.add_argument("--limit", type=int, default=20)
    c2.set_defaults(func=_cmd_screener)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())