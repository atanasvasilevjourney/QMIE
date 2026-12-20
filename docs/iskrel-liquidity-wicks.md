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

## TradingView

Add `pine/iskrel_liquidity.pine` to your chart (same defaults as server). Boxes ≈ equal pools; triangles = sweep signals. Server uses causal pivot confirmation; TV may label one bar earlier on the last bar — use **closed bar** for decisions.