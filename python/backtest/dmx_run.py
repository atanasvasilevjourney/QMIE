"""CLI: reproduce BTC DMX (TEMA cross + MACD OR) on Vision/OKX klines."""
from __future__ import annotations

import argparse
from datetime import date

from backtest.data_loader import load_klines
from backtest.dmx_strategy import DmxParams, signals_from_ohlcv, simulate_long_from_signals, summarize_trades


def main() -> None:
    p = argparse.ArgumentParser(description="BTC DMX TEMA+MACD backtest")
    p.add_argument("--symbol", default="BTCUSDT")
    p.add_argument("--tf", default="1d")
    p.add_argument("--start", default="2018-01-01")
    p.add_argument("--end", default=None)
    p.add_argument("--ema1", type=int, default=9)
    p.add_argument("--ema2", type=int, default=70)
    p.add_argument("--ema3", type=int, default=120)
    p.add_argument("--macd-fast", type=int, default=16)
    p.add_argument("--macd-slow", type=int, default=34)
    p.add_argument("--macd-signal", type=int, default=70)
    p.add_argument("--combine", choices=["or", "and"], default="or")
    args = p.parse_args()

    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end) if args.end else date.today()
    df = load_klines(args.symbol, args.tf, start, end)
    if df.empty:
        raise SystemExit(f"No data for {args.symbol} {args.tf}")

    params = DmxParams(
        ema1=args.ema1,
        ema2=args.ema2,
        ema3=args.ema3,
        macd_fast=args.macd_fast,
        macd_slow=args.macd_slow,
        macd_signal=args.macd_signal,
        combine=args.combine,
    )
    sig = signals_from_ohlcv(df, params)
    trades, equity = simulate_long_from_signals(df, sig)
    stats = summarize_trades(trades, equity)

    print(f"DMX backtest {args.symbol} {args.tf}  {start} → {end}")
    print(f"EMA {params.ema1}/{params.ema2}/{params.ema3}  MACD {params.macd_fast}/{params.macd_slow}/{params.macd_signal}  combine={params.combine}")
    for k, v in stats.items():
        if isinstance(v, float):
            print(f"  {k}: {v:.4f}")
        else:
            print(f"  {k}: {v}")


if __name__ == "__main__":
    main()