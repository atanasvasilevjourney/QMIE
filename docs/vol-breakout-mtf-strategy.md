# Volatility breakout & MTF Donchian/VWAP — strategy review

Signal-only research notes for QMIE. Complements frozen long-vol v1 (`configs/long_vol_v1.yaml`) and the new `long_vol.scan` MTF labeler.

## What “long or short volatility” means here

| Regime | Tape | Favored playbook | Fade when |
|--------|------|------------------|-----------|
| **Long vol** (expansion) | Daily ATR% rising, Donchian width percentile low→breaking | Breakout **with** volume (rvol), VWAP reclaimed, ADX rising | Chase after +2.5 ATR extension / RSI>75 |
| **Short vol** (compression) | Width in bottom quartile, range-bound | Mean-revert: Donchian **fade**, VWAP **fade** from ±2σ | Same bar as macro breakout (BTC risk-on) |

Crypto perps mix both: altcoins often **expand** into BTC trends and **mean-revert** on funding extremes. A single “always breakout” rule loses fees in chop (see backtest below).

## QMIE modules (already in repo)

| Piece | Path | Role |
|-------|------|------|
| Long-vol breakout (15m exec, 1h Donchian) | `python/long_vol/` | Compression + gated breakout; live via `LONG_VOL_ENABLED` |
| Event study backtest | `long_vol/backtest/event_study.py`, `run_long_vol_jupyter.py` | Forward returns from **next bar open** |
| MTF vol rank + setup labels | `python/long_vol/scan/` | Rank top-N by **daily ATR(14)/close**; tag 5m–4h setups |
| LeveriScan tape | `python/levier/` | 30m VWAP extension leaderboard |
| TEMA swing book | `python/scanner/signal_engine.py` | Separate edge; do not merge weights |

## Empirical snapshot (7 majors, ~365d Vision 15m)

Run: `cd python && python3 research/notebooks/run_long_vol_jupyter.py`

| Cohort | n | Mean 24h net | Win% 24h |
|--------|---|--------------|----------|
| Raw compression + 1h Donchian break | 5,248 | **−0.18%** | 46% |
| All v1 gates pass | 63 | **+0.22%** | 60% |

**Interpretation:** Unfiltered breakouts are **negative expectancy** after ~11bps round trip. Edge concentrates in rare, filtered events. Largest gate blocks: `dist_atr` (not extended), `rvol`, `adx` band, `adx_slope`, `btc_ok`.

**Profitability levers (one change at a time):**

1. **Regime filter:** Trade breakouts only when daily ATR% is in top tercile *and* width was compressed (long-vol v1 already does the latter).
2. **Separate books:** Run **fade** setups (reject upper, VWAP +2σ fade) only when width percentile **> 70** and ADX < 20; run **breakout** only when width **< 25** and ADX slope > 0.
3. **HTF agreement:** Require 4h close same side of 24h VWAP as 15m trigger (not yet in v1).
4. **BTC gating:** Keep `close > BTC 24h VWAP` for long alts; optional inverse for shorts.
5. **Sizing:** Risk 0.25% with 2×ATR stop (yaml `risk_pct` / `stop_atr_mult`); portfolio engine still Gate 6 — use event study until live.
6. **Costs:** Stress 2× fees; if mean 24h edge < 0.15%, skip the setup.

## Setup dictionary (MTF scanner)

| Label | Logic (closed bar) | Typical vol regime |
|-------|-------------------|-------------------|
| `donchian_breakout_long` | Close crosses above prior N-bar high | Expansion |
| `donchian_breakout_short` | Close crosses below prior N-bar low | Expansion |
| `donchian_fade_long` | Prior close above channel, now inside | Chop / short vol |
| `donchian_fade_short` | Prior close below channel, now inside | Chop |
| `donchian_reject_upper` | High ≥ upper, close < upper | Fade / short vol |
| `vwap_breakout_long` | Close cross above rolling VWAP | Trend join |
| `vwap_fade_long` | From +2σ band back below VWAP | Short vol |
| `extended_*_vol` | dist_atr beyond ±2.5 with RSI extreme | Partial / fade watch |

Donchian uses **prior-window** highs/lows (`shift(1)`), matching radar and trend-lab parity tests.

## How to run

```bash
# Long-vol event study + PNGs → research/notebooks/output/long_vol
cd python && python3 research/notebooks/run_long_vol_jupyter.py

# Rank top 30 by daily ATR% + 15m/1h/4h setup tags (Vision cache)
python3 -m long_vol.cli volscan --top 30 --days 21 --timeframes 15m,1h,4h --json

# Latest-bar long-vol candidates (frozen yaml)
python3 -m long_vol.cli scan --symbols BTCUSDT ETHUSDT SOLUSDT --json
```

Live API: `GET /longvol/candidates` when `LONG_VOL_ENABLED=true`.

## Roadmap (not implemented — propose one knob at a time)

- Portfolio backtest engine (Gate 6) with correlated risk cap
- Short-vol fade event study (symmetric to breakout)
- Session VWAP (UTC 00:00) vs rolling 24h VWAP A/B
- Wire `volscan` to scheduler as watch-only desk tab