# tema-crypto-standard walk-forward (TEMA 7-component)

Seven-component TEMA on liquid USDT-M perps. Use as the control strategy before applying the same engine to TradFi (strategy/tema-tradfi.yaml).

Engine: `qmie-7component-tema`. End date: **2026-12-21**. Do not retune `W_*` on this sample.

## Command

```bash
cd python
python -m backtest.strategy_run --spec python/strategy/tema-crypto-standard.yaml
```

Prefetch data only:

```bash
python -m backtest.fetch_data --spec python/strategy/tema-crypto-standard.yaml
```

## Data coverage

| Symbol/TF | Bars |
|---|---:|
| ADAUSDT/4h | 6390 |
| AVAXUSDT/4h | 6390 |
| BNBUSDT/4h | 6390 |
| BTCUSDT/4h | 6390 |
| DOGEUSDT/4h | 6390 |
| DOTUSDT/4h | 6390 |
| ETHUSDT/4h | 6390 |
| LINKUSDT/4h | 6390 |
| SOLUSDT/4h | 6390 |
| XRPUSDT/4h | 6390 |

Raw signals: 28464 · After gates: 18657

Gates: ADX≥20.0, ATR% 0.4–4.0

## By symbol (OOS, grades A+/A)

### BTCUSDT OOS (≥ 2025-01-01)

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor   sqn
   A+       71      70     34.3    1.67        -0.086           0.87 -0.56
    A      177     176     49.4    1.67         0.318           1.63  3.16
```

### ETHUSDT OOS (≥ 2025-01-01)

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor   sqn
   A+       56      56     33.9    1.67        -0.095           0.86 -0.56
    A      191     191     48.7    1.67         0.299           1.58  3.09
```

### SOLUSDT OOS (≥ 2025-01-01)

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor  sqn
   A+       52      52     53.8    1.67         0.436           1.94 2.34
    A      155     155     40.6    1.67         0.084           1.14 0.80
```

### BNBUSDT OOS (≥ 2025-01-01)

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor   sqn
   A+       55      55     30.9    1.67        -0.176           0.75 -1.05
    A      163     162     49.4    1.67         0.317           1.63  3.02
```

### XRPUSDT OOS (≥ 2025-01-01)

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor  sqn
   A+       86      86     44.2    1.67         0.178           1.32 1.24
    A      203     203     57.1    1.67         0.524           2.22 5.64
```

### DOGEUSDT OOS (≥ 2025-01-01)

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor  sqn
   A+       90      90     52.2    1.67         0.393           1.82 2.78
    A      215     215     53.0    1.67         0.414           1.88 4.55
```

### ADAUSDT OOS (≥ 2025-01-01)

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor  sqn
   A+      113     113     50.4    1.67         0.345           1.70 2.74
    A      174     174     50.0    1.67         0.334           1.67 3.29
```

### AVAXUSDT OOS (≥ 2025-01-01)

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor  sqn
   A+       89      89     43.8    1.67         0.169            1.3 1.20
    A      178     178     50.6    1.67         0.348            1.7 3.48
```

### LINKUSDT OOS (≥ 2025-01-01)

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor  sqn
   A+       76      76     39.5    1.67         0.053           1.09 0.35
    A      167     166     50.6    1.67         0.350           1.71 3.37
```

### DOTUSDT OOS (≥ 2025-01-01)

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor  sqn
   A+      124     124     58.1    1.67         0.549           2.31 4.62
    A      198     198     56.6    1.67         0.509           2.17 5.40
```

## Combined OOS (per-symbol split)

### All A+/A OOS

```
grade  signals  closed  win_pct  avg_rr  expectancy_r  profit_factor   sqn
   A+      812     811     45.7    1.67         0.220           1.41  4.71
    A     1821    1818     50.9    1.67         0.358           1.73 11.46
```
