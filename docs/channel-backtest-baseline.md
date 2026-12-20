# Channel breakout — frozen walk-forward

Measurement of **`channel.signals.eval_breakout`** on Binance Vision klines.
Separate from the TEMA engine in [`backtest-baseline.md`](backtest-baseline.md).
Parquet stays local (`python/backtest/results/`, gitignored).

**Signal-only:** fixed SL/TP from `configs/channel_v1.yaml` (Donchian + ATR).
No fees, no funding, no position overlap. High win rate with sub-1 average RR
is expected when stops sit beyond the channel.

## Engine identity

| Field | Value |
|---|---|
| Mode | `breakout` only (`cross_only`, EMA50 `ma_filter`, Donchian 20) |
| Config | `python/configs/channel_v1.yaml` |
| Outcome | First touch of SL or TP within 100 bars; same-bar both → LOSS |
| Data | Binance Vision USDT-M monthly klines |

## Command (frozen)

```bash
cd python
python -m backtest.channel_run \
  --symbols BTCUSDT ETHUSDT SOLUSDT \
  --tf 4h 1d \
  --modes breakout \
  --start 2024-01-01 --end 2025-11-30 \
  --split 2025-01-01
```

| Run | Value |
|---|---|
| Window | 2024-01-01 → 2025-11-30 |
| Split | IS `< 2025-01-01` · OOS `≥ 2025-01-01` |
| Raw signals | 926 |
| Recorded | 2026-12-20 (cloud agent) |

## Summary

| Slice | Signals | Closed | Win % | E[R] | PF | Avg RR |
|---|---:|---:|---:|---:|---:|---:|
| IS | 469 | 451 | 73.2% | +0.055 | 1.20 | 0.45 |
| OOS | 457 | 434 | 71.9% | +0.029 | 1.10 | 0.45 |

### By timeframe (IS / OOS closed)

| TF | IS E[R] | IS PF | OOS E[R] | OOS PF |
|---|---:|---:|---:|---:|
| 4h | +0.052 | 1.19 | +0.027 | 1.10 |
| 1d | +0.076 | 1.31 | +0.039 | 1.15 |

### By symbol — 4h breakout only (reference)

| Symbol | IS closed | IS E[R] | OOS closed | OOS E[R] |
|---|---:|---:|---:|---:|
| BTCUSDT | 128 | +0.092 | 133 | +0.058 |
| ETHUSDT | 131 | +0.016 | 117 | −0.035 |
| SOLUSDT | 140 | +0.048 | 143 | +0.050 |

Do not retune Donchian/EMA/ATR lengths on this sample without a one-variable
review. Mean-reversion mode uses `--modes mean_reversion` or both (default CLI).