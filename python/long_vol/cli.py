"""CLI: python -m long_vol.cli scan | eventstudy (stub)."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _cmd_scan(args: argparse.Namespace) -> int:
    from backtest.data_loader import load_klines
    from long_vol.config import LongVolConfig, load_config
    from long_vol.live_scan import candidate_to_scan_fields, scan_closed_bar

    cfg_path = Path(args.config)
    if not cfg_path.is_absolute():
        cfg_path = ROOT / cfg_path
    cfg = load_config(cfg_path)
    if args.width_lookback:
        d = cfg.model_dump()
        d["features"]["width_pct_lookback_1h_bars"] = args.width_lookback
        cfg = LongVolConfig.model_validate(d)

    end = date.today() - timedelta(days=1)
    start = end - timedelta(days=args.days)
    btc = load_klines(cfg.data.btc_symbol, "15m", start, end)
    symbols = args.symbols or ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
    out = []
    for sym in symbols:
        df = load_klines(sym, "15m", start, end)
        if len(df) < cfg.features.vwap_bars + 5:
            continue
        cand, _ = scan_closed_bar(sym, df, cfg=cfg, btc15=btc)
        out.append(candidate_to_scan_fields(cand))
    if args.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        for row in out:
            flag = "ALERT" if row.get("alert") else "watch"
            print(f"{flag} {row['symbol']} gates={row.get('gates')} dist_atr={row.get('features', {}).get('dist_atr')}")
    return 0


def _load_panels(args: argparse.Namespace, cfg, *, default_symbols: list[str]) -> tuple[dict, object]:
    from backtest.data_loader import load_klines

    end = date.today() - timedelta(days=1)
    start = end - timedelta(days=args.days)
    symbols = args.symbols or default_symbols
    btc = load_klines(cfg.data.btc_symbol, "15m", start, end)
    panels: dict = {}
    for sym in symbols:
        df = load_klines(sym, "15m", start, end)
        if len(df) > 500:
            panels[sym] = df
    return panels, btc


def _cmd_backtest(args: argparse.Namespace) -> int:
    from long_vol.backtest.event_study import run_event_study
    from long_vol.backtest.trade_sim import run_trade_backtest, split_dev_lockbox, summarize_trades
    from long_vol.config import LongVolConfig, load_config

    cfg_path = Path(args.config)
    if not cfg_path.is_absolute():
        cfg_path = ROOT / cfg_path
    cfg = load_config(cfg_path)
    if args.width_lookback:
        d = cfg.model_dump()
        d["features"]["width_pct_lookback_1h_bars"] = args.width_lookback
        cfg = LongVolConfig.model_validate(d)

    from long_vol.scan.volscan import DEFAULT_LIQUID_SYMBOLS

    panels, btc = _load_panels(args, cfg, default_symbols=DEFAULT_LIQUID_SYMBOLS[: args.max_symbols])
    if not panels:
        print("no data loaded", file=sys.stderr)
        return 1

    trades = run_trade_backtest(panels, cfg, btc15=btc, gated_only=not args.raw)
    dev, lock = split_dev_lockbox(trades, cfg.backtest.lockbox_frac)
    event = run_event_study(panels, cfg, btc15=btc)

    report = {
        "period": {"days": args.days, "symbols": list(panels.keys())},
        "trade_sim": {
            "all": summarize_trades(trades),
            "dev": summarize_trades(dev),
            "lockbox": summarize_trades(lock),
            "by_exit": {
                str(k): {"count": int(v["count"]), "mean_r": float(v["mean"]), "sum_r": float(v["sum"])}
                for k, v in trades.groupby("exit_reason")["r_multiple"]
                .agg(count="count", mean="mean", sum="sum")
                .to_dict(orient="index")
                .items()
            }
            if not trades.empty
            else {},
        },
        "event_study": {
            "raw_triggers": len(event.events),
            "all_gates": int(event.events["all_gates"].sum()) if "all_gates" in event.events.columns else 0,
        },
    }
    if args.json:
        print(json.dumps(report, indent=2, default=str))
    else:
        print(f"Long-vol backtest  ({args.days}d, {len(panels)} symbols, frozen config)")
        for label, frame in [("ALL", trades), ("DEV", dev), ("LOCKBOX", lock)]:
            s = summarize_trades(frame)
            print(
                f"  {label:8} n={int(s.get('n', 0)):3d}  "
                f"win={s.get('win_rate_pct', 0):.1f}%  "
                f"mean_R={s.get('mean_r', 0):+.3f}  "
                f"sum_R={s.get('sum_r', 0):+.2f}  "
                f"PF={s.get('profit_factor', float('nan')):.2f}"
            )
        if not trades.empty:
            print("  exits:", trades.groupby("exit_reason")["r_multiple"].agg(["count", "mean"]))
    out_path = Path("/opt/cursor/artifacts/long_vol_backtest_report.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, default=str))
    trades.to_csv(out_path.with_name("long_vol_backtest_trades.csv"), index=False)
    print("wrote", out_path)
    return 0


def _donchian_symbols(args: argparse.Namespace) -> list[str]:
    from long_vol.scan.volscan import DEFAULT_LIQUID_SYMBOLS

    return args.symbols or DEFAULT_LIQUID_SYMBOLS[: args.max_symbols]


def _load_1h_panels(args: argparse.Namespace) -> tuple[dict, dict]:
    from backtest.data_loader import load_klines

    end = date.today() - timedelta(days=1)
    start_1h = end - timedelta(days=args.days)
    start_1d = end - timedelta(days=max(args.days, 45))
    panels_1h: dict = {}
    daily: dict = {}
    for sym in _donchian_symbols(args):
        df1 = load_klines(sym, "1h", start_1h, end)
        if len(df1) >= 50:
            panels_1h[sym] = df1
        dfD = load_klines(sym, "1d", start_1d, end)
        if len(dfD) >= 20:
            daily[sym] = dfD
    return panels_1h, daily


def _cmd_donchian_scan(args: argparse.Namespace) -> int:
    from long_vol.donchian_1h.scan import scan_donchian_1h_universe

    panels_1h, daily = _load_1h_panels(args)
    rows = scan_donchian_1h_universe(panels_1h, daily, top_n_atr=args.top)
    if args.json:
        print(json.dumps(rows, indent=2, default=str))
    else:
        alerts = [r for r in rows if r.get("alert")]
        print(f"1H Donchian(20) scan — {len(panels_1h)} symbols, {len(alerts)} break alerts")
        for r in alerts:
            print(
                f"  {r['side']:5} {r['symbol']:12} close={r['close']:.4g} "
                f"up={r['don_up']:.4g} dn={r['don_dn']:.4g}"
            )
        if not alerts:
            print("  (no closed-bar break on latest 1h)")
    return 0


def _cmd_donchian_backtest(args: argparse.Namespace) -> int:
    from long_vol.donchian_1h.backtest import run_donchian_1h_backtest

    panels_1h, _ = _load_1h_panels(args)
    if not panels_1h:
        print("no 1h data", file=sys.stderr)
        return 1
    res = run_donchian_1h_backtest(
        panels_1h,
        entry_n=args.entry,
        exit_n=args.exit,
        stop_atr_mult=args.stop_atr,
        cooldown_bars=args.cooldown,
    )
    report = {
        "period_days": args.days,
        "symbols": list(panels_1h.keys()),
        "params": {"entry_n": args.entry, "exit_n": args.exit, "stop_atr": args.stop_atr},
        "summary": res.summary,
        "by_side": res.summary_by_side,
        "events": len(res.events),
    }
    art = Path("/opt/cursor/artifacts")
    art.mkdir(parents=True, exist_ok=True)
    (art / "donchian_1h_backtest_report.json").write_text(json.dumps(report, indent=2, default=str))
    res.trades.to_csv(art / "donchian_1h_trades.csv", index=False)
    if args.json:
        print(json.dumps(report, indent=2, default=str))
    else:
        print(f"1H Donchian breakout validation ({args.days}d, {len(panels_1h)} symbols, DC {args.entry}/{args.exit})")
        print(f"  Events (raw breaks): {len(res.events)}  |  Trades: {res.summary.get('n', 0)}")
        print(
            f"  ALL   win={res.summary.get('win_rate_pct', 0):.1f}%  "
            f"mean_net={res.summary.get('mean_net_pct', 0):+.3f}%  "
            f"median_net={res.summary.get('median_net_pct', 0):+.3f}%  "
            f"PF={res.summary.get('profit_factor', float('nan')):.2f}"
        )
        if res.summary.get("event_study_24h_mean_pct") is not None:
            print(f"  Event study hold-24h mean net: {res.summary['event_study_24h_mean_pct']:+.3f}%")
        for side, s in res.summary_by_side.items():
            print(
                f"  {side:5} n={s.get('n', 0):4d} win={s.get('win_rate_pct', 0):.1f}% "
                f"mean_net={s.get('mean_net_pct', 0):+.3f}% PF={s.get('profit_factor', float('nan')):.2f}"
            )
    print("wrote", art / "donchian_1h_backtest_report.json")
    return 0


def _cmd_volscan(args: argparse.Namespace) -> int:
    from long_vol.scan.volscan import INTRADAY_TFS, run_volscan

    tfs = tuple(s.strip() for s in args.timeframes.split(",") if s.strip())
    if not tfs:
        tfs = INTRADAY_TFS
    payload = run_volscan(
        symbols=args.symbols,
        top_n=args.top,
        days_daily=args.days_daily,
        days_intraday=args.days,
        timeframes=tfs,
    )
    if args.json:
        print(json.dumps(payload, indent=2, default=str))
    else:
        print(f"Vol rank (top {args.top} by daily ATR% as of {payload['end']}):")
        for r in payload["vol_rank"][:10]:
            exp = r.get("atr_expansion_pct")
            exp_s = f" exp14d={exp:+.1f}%" if exp == exp else ""
            print(f"  {r['symbol']:12} atr%={r['atr_pct']:.2f}{exp_s}")
        print(f"MTF setups on {len(payload['mtf_watch'])} symbols:")
        for row in payload["mtf_watch"][:15]:
            flat = []
            for tf, hits in row["setups"].items():
                for h in hits:
                    flat.append(f"{tf}:{h['setup']}")
            print(f"  {row['symbol']}: {', '.join(flat)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="longvol")
    sub = p.add_subparsers(dest="cmd", required=True)
    scan = sub.add_parser("scan", help="Latest-bar candidates (Vision cache)")
    scan.add_argument("--config", default="configs/long_vol_v1.yaml")
    scan.add_argument("--symbols", nargs="+")
    scan.add_argument("--days", type=int, default=30)
    scan.add_argument("--width-lookback", type=int, default=0)
    scan.add_argument("--json", action="store_true")
    scan.set_defaults(func=_cmd_scan)
    vscan = sub.add_parser(
        "volscan",
        help="Rank universe by 14d daily ATR%% + MTF Donchian/VWAP setup labels",
    )
    vscan.add_argument("--top", type=int, default=30)
    vscan.add_argument("--days", type=int, default=21, help="intraday history days")
    vscan.add_argument("--days-daily", type=int, default=45)
    vscan.add_argument("--symbols", nargs="+")
    vscan.add_argument("--timeframes", default=",".join(("15m", "1h", "4h")))
    vscan.add_argument("--json", action="store_true")
    vscan.set_defaults(func=_cmd_volscan)
    bt = sub.add_parser("backtest", help="Trade sim + event-study summary (Vision 15m)")
    bt.add_argument("--config", default="configs/long_vol_v1.yaml")
    bt.add_argument("--symbols", nargs="+")
    bt.add_argument("--days", type=int, default=365)
    bt.add_argument("--max-symbols", type=int, default=12)
    bt.add_argument("--width-lookback", type=int, default=0)
    bt.add_argument("--raw", action="store_true", help="include ungated entries (debug)")
    bt.add_argument("--json", action="store_true")
    bt.set_defaults(func=_cmd_backtest)
    dscan = sub.add_parser("donchian-scan", help="Latest closed 1h DC(20) long/short breaks")
    dscan.add_argument("--symbols", nargs="+")
    dscan.add_argument("--days", type=int, default=45)
    dscan.add_argument("--max-symbols", type=int, default=30)
    dscan.add_argument("--top", type=int, default=50, help="ATR rank context")
    dscan.add_argument("--json", action="store_true")
    dscan.set_defaults(func=_cmd_donchian_scan)
    dbt = sub.add_parser("donchian-backtest", help="Validate 1h Donchian breakout (long+short)")
    dbt.add_argument("--symbols", nargs="+")
    dbt.add_argument("--days", type=int, default=365)
    dbt.add_argument("--max-symbols", type=int, default=20)
    dbt.add_argument("--entry", type=int, default=20)
    dbt.add_argument("--exit", type=int, default=10)
    dbt.add_argument("--stop-atr", type=float, default=2.0)
    dbt.add_argument("--cooldown", type=int, default=6, help="1h bars between entries")
    dbt.add_argument("--json", action="store_true")
    dbt.set_defaults(func=_cmd_donchian_backtest)
    args = p.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
