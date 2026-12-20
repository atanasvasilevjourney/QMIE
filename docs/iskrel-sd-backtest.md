# Iskrel supply / demand — backtest

Historical evaluation uses Binance Vision klines (same cache as `python -m backtest.run`), walk-forward split at **2025-01-01**, and the zone tap + optional TEMA gate in `iskrel_sd/`.

## CLI

```bash
cd python
pip install -r requirements.txt  # includes pytest deps for local dev

# Production-style: zone tap + TEMA A/A+ + SIG_MIN_ADX (default 20)
python -m backtest.iskrel_sd_run \
  --symbols BTCUSDT ETHUSDT SOLUSDT \
  --tf 4h --start 2024-01-01 --split 2025-01-01 --min-adx 20

# Zone taps only (no TEMA)
python -m backtest.iskrel_sd_run --no-tema --min-adx 0 --symbols BTCUSDT
```

Compare to the frozen TEMA baseline:

```bash
python -m backtest.run --symbols BTCUSDT ETHUSDT SOLUSDT BNBUSDT XRPUSDT \
  --tf 4h --start 2024-01-01 --split 2025-01-01 --min-adx 20
```

## Interpretation (Dec 2026 rerun)

| Lane | OOS closed (5 symbols, 4h) | PF | Verdict |
|------|----------------------------|-----|---------|
| TEMA A/A+ + ADX ≥ 20 | ~929 | ~1.60 | **Primary measured edge** — matches live scanner. |
| S/D tap only, 2R TP | **586** | **1.62** | OOS E[R] **+0.34R**; exploratory — exit model differs from scanner ATR levels. |
| S/D + TEMA + ADX 20 (prod) | **16** OOS (**19** all) | 8.67 | OOS win **81%**, E[R] **+1.44R** — **sample too small**; confluence alerts only. |

QMIE does not execute orders. R-multiples ignore fees, slippage, and prop-firm rules.

See also `docs/iskrel-supply-demand-ftmo.md` (live scheduler) and `docs/backtest-baseline.md` (TEMA walk-forward).