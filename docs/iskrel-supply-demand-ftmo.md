# Iskrel supply / demand — FTMO swing alerts (crypto)

**Lane:** parallel to TEMA — does not change `W_*` or Pine `quant_visualizer.pine`.

## What it does

On each **closed** bar (default **4h**):

1. Builds **supply/demand zones** from confirmed pivot lows/highs + tight bases (`iskrel_sd/zones.py`).
2. Fires when price **taps** a zone with rejection-style close.
3. Optional **TEMA confluence** (default on): same-side `compute_signal` grade **A+ or A**, respecting live **`SIG_MIN_ADX`** (20).
4. **SL** under/above zone + ATR pad; **TP = 2R** (FTMO-style swing framing — you size risk on the prop book).

Alerts: Discord/Telegram via existing webhooks when `ISKREL_SD_NOTIFY=true`. Strategy tag: `Iskrel-SD-FTMO-4h`.

## Env (Render / `python/.env`)

```env
ISKREL_SD_ENABLED=true
ISKREL_SD_NOTIFY=true
ISKREL_SD_TIMEFRAMES=4h
ISKREL_SD_REQUIRE_TEMA=true
ISKREL_SD_MIN_GRADE=A
ISKREL_SD_TP_RR=2.0
DISCORD_WEBHOOK_URL=...   # required for pushes
```

## API

- `GET /iskrel/sd/setups` — last pass rows + stats
- `POST /iskrel/sd/once?tf=4h` — force one pass (optional `notify=false` for dry run)

## Manual / prop

QMIE **never** places orders. For FTMO: target **≤1% risk per trade**, hold swing (4h), no martingale. Use printed SL/TP as brackets on your platform.