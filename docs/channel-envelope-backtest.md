# Keltner envelope mean reversion — BTC backtest

Faithful to the **KeltnerModified + Donchian** playbook (closed-bar, Vision klines):

- **Keltner:** EMA(20) mid, EMA(TR,20)×**2.3** upper/lower.
- **Long:** prior bar **touches lower band**; prior **low ≤ Donchian low** (capitulation); prior close **below** mid; signal bar **green** (`close > open`), **close > lower band**, still **below mid**.
- **Short:** symmetric at upper band.
- **Stop:** below sweep low / lower band minus `sl_pad_atr×ATR`.
- **Exit model:** **50%** at **Keltner mid**, **50%** at **opposite band** (runner); same-bar SL wins if SL and level both touched.

## Command

```bash
cd python
python -m backtest.envelope_run \
  --symbols BTCUSDT \
  --tf 15m 4h \
  --start 2024-01-01 --end 2025-11-30 \
  --split 2025-01-01
```

Parquet: `python/backtest/results/envelope_latest.parquet`

## BTC results (2026-12-20)

| Slice | Signals | Resolved | E[R] | Win % | PF | Mid hit % | Runner hit % |
|---|---:|---:|---:|---:|---:|---:|---:|
| IS | 1,527 | 1,485 | −0.069 | 35.9 | 0.87 | 50.5 | 26.1 |
| OOS | 1,349 | 1,310 | −0.082 | 33.3 | 0.86 | 46.6 | 24.2 |

**4h only (OOS):** 83 signals, E[R] ≈ −0.036, win% ≈ 34%.

**Interpretation:** On **BTC perps** this rule set is **not profitable** after partial exits (no fees modeled). ~half of trades reach **mid**; ~¼ reach **runner**. **15m** dominates signal count and drag. Treat as a **research baseline** — tighten regime (HTF trend, compression, band reject wick) one knob at a time before live alerts.

Config: `python/configs/channel_v1.yaml` → `envelope:` section.