# Iskrel Crypto — master platform (signal-only)

One desk (**Iskrel Crypto**, `powered by QMIE`) + one FastAPI host. Parallel scanners — not one merged score.

## Live lanes

| Lane | Desk | API / env |
|------|------|-----------|
| TEMA A/A+ | OPS | `SCAN_*`, `compute_signal` |
| Trend Radar | OPS | `RADAR_*` |
| Channel (Donchian) | OPS table | `CHANNEL_*` |
| Long-vol 15m | alerts | `LONG_VOL_*` |
| LeveriScan 30m | OPS | `LEVIER_SCAN_*` |
| Derivatives flow | Flow → Derivatives | `/api/flow`, `FLOW_*` |
| Bar flow screener | Flow → Screener | `/flow/screener` (+ 4h DB cache) |
| Rule terminal | **rules** tab | `RULE_ENGINE_*`, `/rules/*` |
| Iskrel S/D FTMO swing | Discord/Telegram | `ISKREL_SD_*`, `/iskrel/sd/*` |

## Unified backtest

```bash
cd python
python -m backtest.platform list
python -m backtest.platform tema --start 2024-01-01 --split 2025-01-01
python -m backtest.platform channel --symbols BTCUSDT --tf 4h --split 2025-01-01
python -m backtest.platform rule --rule trend_stack --symbol BTCUSDT --timeframe 4h
```

Results parquet: `python/backtest/results/` (gitignored). Optional Streamlit: `streamlit run backtest/app.py` (TEMA parquet).

## Deploy

- **Vercel:** desk static; rewrites proxy `/api/flow`, `/rules/*`, `/channel/*`, `/longvol/*` to Render.
- **Render:** Docker image; set `RULE_ENGINE_ENABLED`, `CHANNEL_ENABLED`, `FLOW_BACKGROUND_REFRESH`. Trades never execute.