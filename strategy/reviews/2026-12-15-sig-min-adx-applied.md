# Applied: `sig_min_adx` 0 → 20

**Date:** 2026-12-15  
**Status:** applied (code + `baseline.yaml` + Render blueprint)

## Evidence (BTCUSDT 4h, 2024→2026, split 2025-01-01, TEMA 9/90/199)

| Slice | A/A+ PF (no ADX gate) | A/A+ PF (ADX ≥ 20) |
|-------|------------------------|---------------------|
| OOS   | 1.30                   | **1.37**            |
| IS    | 1.14                   | 1.02                |

OOS E[R] A/A+: +0.171 → +0.203. A+ OOS PF remains &lt; 1; gate helps **A** grade most.

## Change

- `python/config.py` default `sig_min_adx: 20.0`
- `SIG_MIN_ADX=20` in `.env.example`, `render.yaml`, `strategy/baseline.yaml`

Scanner suppresses dispatch when `res.adx_value < sig_min_adx` (`scheduler.py`).

## Not in this change

- `SCAN_TIMEFRAMES=4h` only (still `1h,4h`)
- ATR band 0.4–4.0 on live (still 0.10–8.0)
- TMA period changes / DMX lane

## Rollback

Set `SIG_MIN_ADX=0` in Render env + `.env`, revert `baseline.yaml`, redeploy.