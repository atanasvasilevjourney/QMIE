# TradFi + BTC walk-forward (TEMA 7-component)

Frozen measurement for **BTC control** + **Binance TradFi USDT perps**. Same engine as [`docs/backtest-baseline.md`](backtest-baseline.md). Do not retune `W_*` on this sample.

**Strategy slice:** trend-following TEMA **4h** only (same as crypto OOS proposal). TradFi listings are young — treat symbol-level OOS tables as **directional**, not definitive, until Vision history lengthens. Live scanner path: `strategy/tradfi-btc.yaml`.

## Command

```bash
cd python
python -m backtest.tradfi_run --tf 4h \
  --btc-start 2024-01-01 --btc-split 2025-01-01 \
  --tradfi-start 2025-12-01 --tradfi-split 2026-01-01 \
  --min-adx 20.0 --min-atr-pct 0.4 --max-atr-pct 4.0
```

## Data coverage

| Symbol/TF | Bars loaded |
|---|---:|
| BTCUSDT/4h | 6390 |
| NVDAUSDT/4h | 1497 |
| QQQUSDT/4h | 1431 |
| SPYUSDT/4h | 1431 |
| TSLAUSDT/4h | 1839 |
| XAUUSDT/4h | 2128 |

Raw signals: 4860 · After ATR/ADX gates: 3826

## By symbol (OOS, grades A+/A)

### BTCUSDT OOS (≥ 2025-01-01)

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor   sqn
   A+       71      70     34.3    1.67        -0.086           0.87 -0.56
    A      177     176     49.4    1.67         0.318           1.63  3.16
```

### XAUUSDT OOS (≥ 2026-01-01)

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor   sqn
   A+        6       6     33.3    1.67        -0.111           0.83 -0.20
    A       46      46     43.5    1.67         0.160           1.28  0.81
```

### SPYUSDT OOS (≥ 2026-01-01)

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor  sqn
    A        6       6     66.7    1.67         0.778           3.33 1.38
```

### QQQUSDT OOS (≥ 2026-01-01)

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor  sqn
    A        2       2     50.0    1.67         0.334           1.67 0.25
```

### NVDAUSDT OOS (≥ 2026-01-01)

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor  sqn
   A+        4       4    100.0    1.67         1.667            NaN 0.00
    A       22      22     63.6    1.67         0.697           2.92 2.49
```

### TSLAUSDT OOS (≥ 2026-01-01)

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor  sqn
    A        6       6      0.0    1.67          -1.0            0.0  0.0
```

## Combined OOS (BTC split vs TradFi split per row)

### All A/A+ OOS

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor  sqn
   A+       81      80     37.5    1.67         0.000           1.00 0.00
    A      259     258     48.8    1.67         0.302           1.59 3.64
```
