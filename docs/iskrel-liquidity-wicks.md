# Iskrel liquidity sweeps (equal highs/lows · wick targets)

Parallel lane to TEMA and Iskrel S/D — **does not change** `W_*` or Pine `quant_visualizer.pine`.

## Concept (matches your MT5-style chart)

1. **Equal lows** (buy-side liquidity) or **equal highs** (sell-side) from **confirmed pivots** clustered within `ISKREL_LIQ_EQ_TOL_ATR × ATR` (default 0.25).
2. **Sweep + reclaim** on the **closed** bar: wick through the pool, close back the other side (liquidity grab).
3. **Impulse** filter: range ≥ `ISKREL_LIQ_IMPULSE_RANGE_ATR × ATR`, meaningful wick share (`ISKREL_LIQ_MIN_WICK_PCT`), close in direction.
4. **Take profit** at the **next liquidity magnet**: nearest opposing equal pool, else recent wick extreme (highs for longs, lows for shorts).
5. **Stop** beyond the sweep wick + ATR pad.

Optional `ISKREL_LIQ_REQUIRE_TEMA=true` adds same-side TEMA grade + `SIG_MIN_ADX` (default off so pure liquidity alerts fire).

## Discord

Strategy tag: `Iskrel-Liq-{tf}`. Env:

```env
ISKREL_LIQ_ENABLED=true
ISKREL_LIQ_NOTIFY=true
ISKREL_LIQ_TIMEFRAMES=15m,1h,4h,1d
```

## API

- `GET /iskrel/liq/setups`
- `POST /iskrel/liq/once?tf=15m&notify=false` — dry run

Manual entry only; not FTMO automation.

## Backtest

```bash
cd python
python -m backtest.iskrel_liq_run --symbols BTCUSDT ETHUSDT --tf 4h --start 2024-01-01 --split 2025-01-01
python -m backtest.iskrel_liq_run --symbols BTCUSDT --tf 15m --start 2024-06-01 --split 2025-01-01
```

Walk-forward split **2025-01-01**; wick-pool TP (variable R). Add `--require-tema --min-adx 20` to match TEMA-gated live book.

Dec 2026 rerun (BTC+ETH **4h**, no TEMA): OOS **~71%** wins but **E[R] −0.05R**, PF **~0.83** — many small-R wins vs full −1R losses. Tune impulse / `min_touches` or require TEMA before sizing real risk.

## Channel breakout → structure liquidity (LTC-style)

When **`ISKREL_LIQ_CHANNEL_ENABLED=true`** (default), the same Iskrel pass also checks:

1. **Donchian channel breakout** (tight box optional via compression filter)
2. **HL structure**: after the reference swing high, price did **not** make a lower low than the low before that high
3. **TP** = that **swing high** (sell-side liquidity), min **1R** by default (`ISKREL_LIQ_CHANNEL_MIN_TP_RR`)

Discord tag: **`Iskrel-LiqCh-{tf}`** (e.g. 15m LTCUSDT). Works on any symbol in the scanner universe including **LTCUSDT**.

## 15m quality: MTF EMA200 filter

On timeframes listed in **`ISKREL_LIQ_MTF_EMA_APPLY_TIMEFRAMES`** (default **`15m`** only), both sweep and channel setups are dropped unless **every** TF in **`ISKREL_LIQ_MTF_EMA_CHECK_TFS`** (default **`15m,1h,4h`**) has the **last closed bar**:

- **Long**: `close > EMA200`
- **Short**: `close < EMA200`

Uses Pine-compatible `scanner.indicators.ema`. Higher TFs (e.g. add **`1d`**) tighten the book further. **`1h` / `4h` / `1d` Iskrel passes are unchanged** unless you add them to `APPLY_TIMEFRAMES`.

## TradingView

Add `pine/iskrel_liquidity.pine` to your chart (same defaults as server). Boxes ≈ equal pools; triangles = sweep signals. Server uses causal pivot confirmation; TV may label one bar earlier on the last bar — use **closed bar** for decisions.