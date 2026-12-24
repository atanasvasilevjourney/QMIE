# Channel strategies (Donchian + EMA + ATR)

**Iskrel Crypto** desk (`powered by QMIE`). Signal-only adjunct to the TEMA scanner.
**Does not change** `compute_signal` or Pine `W_*`.

## Modes

| Mode | Rule (closed bar) |
|------|-------------------|
| **Breakout** | Close crosses above prior Donchian high (long) or below prior low (short); `cross_only` skips bars that were already outside. Optional EMA50 trend filter. |
| **Mean reversion** | Prior bar stretched from EMA by `stretch_atr` × ATR; current bar reverts toward EMA. |

Stops/targets use ATR multiples and Donchian bands (`configs/channel_v1.yaml`).

## Timeframes

Scheduler runs independently per bar close: **15m, 1h, 4h, 1d** (configurable).
Live klines from the exchange client are already closed-only; the channel
scan scores that last closed bar and does not drop it again.

## Env

```bash
CHANNEL_ENABLED=true
CHANNEL_NOTIFY=true
CHANNEL_TIMEFRAMES=15m,1h,4h,1d
CHANNEL_MODES=breakout,mean_reversion
```

## API

- `GET /channel/candidates` — last scan rows
- `POST /channel/once?tf=4h&notify=false` — admin pass

Alerts use strategies `QMIE-ChannelBreakout-{tf}` and `QMIE-ChannelMR-{tf}`. Desk OPS table: **Channel (Donchian + ATR)**.

## Backtest (Vision klines)

Separate from `python -m backtest.run` (TEMA engine). Walks every bar through the same rules as live, then scores fixed SL/TP (conservative same-bar = LOSS).

Breakout only (skip mean reversion):

```bash
cd python
python -m backtest.platform channel \
  --symbols BTCUSDT ETHUSDT SOLUSDT \
  --tf 4h 1d \
  --modes breakout \
  --start 2024-01-01 --end 2025-11-30 \
  --split 2025-01-01
```

(`python -m backtest.channel_run` with the same flags is equivalent.)

Frozen IS/OOS table: [`channel-backtest-baseline.md`](channel-backtest-baseline.md).

Parquet: `python/backtest/results/channel_latest.parquet` (gitignored).