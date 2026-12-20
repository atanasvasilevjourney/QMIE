# Multi-timeframe Discord (Render)

Production (`render.yaml` / Render dashboard) as of Dec 2026:

| Lane | Env | Timeframes |
|------|-----|------------|
| TEMA scanner (A/A+ alerts) | `SCAN_TIMEFRAMES` | `15m,1h,4h,1d` |
| Channel breakout / mean reversion | `CHANNEL_TIMEFRAMES` | `15m,1h,4h,1d` |
| Iskrel S/D + TEMA gate | `ISKREL_SD_TIMEFRAMES` | `15m,1h,4h,1d` |

HTF map: `SCAN_HTF_MAP=15m:1h,1h:4h,4h:1d,1d:1w`.

**Note:** Daily TEMA A/A+ was weak in frozen OOS (`docs/kovaview-overlay-backtest.md`); daily alerts are for awareness. Primary measured swing edge remains **4h** (`docs/backtest-baseline.md`).

Deploy branch for Render web service: `cursor/render-backend-a231` (merge `master` before push).