# crypto_vol_scanner

Production-oriented volatility-regime scanner for liquid USDT-margined linear perpetuals.

- **Long volatility:** Donchian + anchored daily VWAP breakout expansion (`LONG_VOL_LONG` / `LONG_VOL_SHORT`)
- **Short volatility:** Mean-reversion fades at Donchian / VWAP 2σ extremes (`SHORT_VOL_FADE_*`)
- **Data:** `ccxt.async_support` with semaphore throttling and exponential backoff on HTTP 429
- **Scheduling:** sleeps until the next UTC candle close plus a 2s buffer (see `main.py`)

## Setup

```bash
cd crypto_vol_scanner
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Environment variables use the `CVS_` prefix (see `config.py`).

## Run

```bash
python -m crypto_vol_scanner.main --once    # single scan
python -m crypto_vol_scanner.main           # scheduler loop
```

## Tests

```bash
pytest -v
```

## Backtest

Bar-by-bar simulator: signal on **closed** bar `t`, fill at **open** of `t+1`, intrabar stop / TP1 (fixed risk from config).

```bash
# Offline CSV (columns: timestamp, open, high, low, close, volume)
PYTHONPATH=.. python -m crypto_vol_scanner.backtest_cli --csv /path/to/btc_1h.csv

# Binance Vision (recommended; uses QMIE python venv + cache)
cd ..  # repo root
PYTHONPATH=python:. /workspace/.venv/bin/python -m crypto_vol_scanner.backtest_cli \
  --vision --symbol BTC/USDT:USDT --timeframe 1h --start 2024-01-01 --end 2025-01-01 \
  --out /tmp/cvs_backtest.json

# Parquet / ccxt also supported (see --help)
```

This is a **research harness**, not the QMIE `python -m backtest.run` TEMA walk-forward. For portfolio-grade Vision runs, wire `backtest.data_loader` or extend `backtest_cli` with a `--vision` symbol flag.