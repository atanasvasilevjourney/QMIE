# tema-tradfi walk-forward (TEMA 7-component)

Apply the crypto-standard TEMA walk-forward to TradFi. BTC group uses the long window as control; TradFi group uses post-listing dates.

Engine: `qmie-7component-tema`. End date: **2026-12-21**. Do not retune `W_*` on this sample.

## Command

```bash
cd python
python -m backtest.strategy_run --spec python/strategy/tema-tradfi.yaml
```

Prefetch data only:

```bash
python -m backtest.fetch_data --spec python/strategy/tema-tradfi.yaml
```

## Data coverage

| Symbol/TF | Bars |
|---|---:|
| AMZNUSDT/4h | 1767 |
| BTCUSDT/4h | 6390 |
| GOOGLUSDT/4h | 1497 |
| NVDAUSDT/4h | 1497 |
| QQQUSDT/4h | 1431 |
| SPYUSDT/4h | 1431 |
| TSLAUSDT/4h | 1839 |
| USDBRLUSDT/4h | 423 |
| XAGUSDT/4h | 1966 |
| XAUUSDT/4h | 2128 |

Raw signals: 6517 · After gates: 5222

Gates: ADX≥20.0, ATR% 0.4–4.0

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

### XAGUSDT OOS (≥ 2026-01-01)

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor  sqn
   A+       26      26     57.7    1.67         0.539           2.27 2.04
    A       53      53     47.2    1.67         0.258           1.49 1.40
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

### AMZNUSDT OOS (≥ 2026-01-01)

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor   sqn
   A+        1       1      0.0    1.67        -1.000           0.00  0.00
    A       15      15      6.7    1.67        -0.822           0.12 -4.62
```

### GOOGLUSDT OOS (≥ 2026-01-01)

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor   sqn
   A+        2       2      0.0    1.67        -1.000           0.00  0.00
    A       16      16     12.5    1.67        -0.667           0.24 -2.93
```

### USDBRLUSDT OOS (≥ 2026-01-01)

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor  sqn
    A        1       1      0.0    1.67          -1.0            0.0  0.0
```

## Combined OOS (per-symbol split)

### All A+/A OOS

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor  sqn
   A+      110     109     41.3    1.67         0.101           1.17 0.80
    A      344     343     44.9    1.67         0.197           1.36 2.75
```
