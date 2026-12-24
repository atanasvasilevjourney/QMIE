# Breakout Turbo Monte Carlo — TEMA 4h A+ and Channel 15m / 1h

Signal-only evaluation replay. QMIE does not place orders.

This measures whether frozen scanner / channel trade books can pass a
**Breakout 1-Step Turbo $5,000** evaluation under the published equity
limits. It does **not** retune `W_*`, Donchian lengths, or live knobs.

## Account rules (Turbo $5k)

From [Breakout program rules](https://www.breakoutprop.com/program-rules/)
(updated 2026-10-29) and the $5k Turbo dashboard:

| Rule | Value |
|---|---|
| Start equity | $5,000 |
| Profit target | +$450 → **$5,450** |
| Max drawdown | **static** $150 → floor **$4,850** (does not trail) |
| Max daily loss | **3%** of balance at **00:30 UTC**, marked on equity |
| Time limit | none |
| Fees | 0.04% per side (0.08% round trip) on notional |
| Swap | 0.033% of notional per day, prorated by hold time |
| Leverage | BTC 10x; ETH/SOL/BNB/XRP/DOGE/ADA/AVAX/LINK/DOT 5x |

A breach is equity at or through **either** floor. There is no
consistency rule and no minimum trading days.

## Trade books

| Book | Source | Filter |
|---|---|---|
| `tema_4h_aplus` | `python -m backtest.run --tf 4h` | grade **A+**, 4h, ADX ≥ 20, ATR% 0.4–4.0 |
| `tema_15m_aplus` | `python -m backtest.run --tf 15m --out backtest/results/tema_15m` | same gates; HTF is 1h |
| `channel_15m` | `python -m backtest.channel_run --tf 15m 1h` | 15m, breakout + mean reversion |
| `channel_1h` | same | 1h, both modes |
| `channel_15m_1h` | same | 15m and 1h together |
| `combined` | union | TEMA 4h A+ ∪ Channel 15m ∪ Channel 1h |

Default decision sample is **OOS ≥ 2025-01-01**, matching the frozen
walk-forwards. Outcome model is the existing first-touch SL/TP
(same-bar both → LOSS).

## Sizing and path rules

- Risk-based: `$risk` per trade, notional = risk / stop-distance.
- Notional is capped by Breakout leverage × current balance.
- Default book: max 3 concurrent, one open position per symbol.
- Optional open-risk guard (default on): skip a fill when open 1R plus
  the new 1R would reach remaining room to the tighter of the daily
  and static floors.
- Intra-trade MAE can breach a floor before the close.

## Monte Carlo methods

1. **Historical starts** — new $5k eval every 7 days; replay the actual
   subsequent trade sequence (keeps clustering and the daily clock).
2. **Bootstrap** — sample closed trades with replacement, rebuild a
   synthetic calendar from empirical inter-arrival gaps.
3. **Shuffle** — keep timestamps and stops; permute win/loss, R, and MAE.

Pass rate is the share of paths that print ≥ $5,450 before either
breach. Paths that exhaust the sample without pass or fail are
`incomplete`.

## Reproduce

```bash
cd python
python -m backtest.run --tf 4h --start 2024-01-01 --split 2025-01-01 \
  --min-adx 20 --min-atr-pct 0.4 --max-atr-pct 4.0
python -m backtest.run --tf 15m --start 2024-01-01 --split 2025-01-01 \
  --min-adx 20 --min-atr-pct 0.4 --max-atr-pct 4.0 \
  --out backtest/results/tema_15m
python -m backtest.channel_run --tf 15m 1h --start 2024-01-01 --split 2025-01-01
python -m backtest.prop_mc --sample oos --n-sims 1000
# equivalent: python -m backtest.platform prop --sample oos --n-sims 1000
```

JSON lands in `python/backtest/results/prop_mc_turbo.json` (gitignored).

## Results (OOS ≥ 2025-01-01, 1,000 bootstrap paths, seed 42)

Vision klines 2024-01-01 → 2026-12-21, 10 USDT-M names. Decision sample
is OOS. Pass rate below is **historical starts** (new $5k eval every 7
days). Bootstrap is the resampled robustness check.

### Trade-book quality (closed, before fees)

| Book | Closed | Win % | E[R] | PF |
|---|---:|---:|---:|---:|
| TEMA 4h A+ | 811 | 45.75 | +0.220 | 1.406 |
| TEMA 15m A+ | 12,310 | 38.48 | +0.026 | 1.043 |
| Channel 15m | 40,931 | 69.72 | +0.022 | 1.072 |
| Channel 1h | 10,345 | 70.66 | +0.035 | 1.119 |
| Channel 15m+1h | 51,276 | 69.91 | +0.025 | 1.081 |
| Combined | 52,087 | 69.54 | +0.028 | 1.090 |

Channel win rate is high because stops sit beyond the Donchian band
(avg winner ≈ 0.47R). After Breakout 0.08% round-trip fees, that thin
R edge does not survive Turbo's $150 buffer.

### Historical-start pass rate by risk per trade

| Risk $ | TEMA 4h A+ | TEMA 15m A+ | Channel 15m | Channel 1h | Combined |
|---:|---:|---:|---:|---:|---:|
| 12.50 | 13.1% | 6.0% | 0.0% | 0.0% | 2.0% |
| 20.00 | 41.4% | 13.0% | 2.0% | 2.0% | 2.0% |
| **25.00** | **43.4%** | 12.0% | 1.0% | 2.0% | 8.0% |
| 37.50 | 28.3% | 7.0% | 1.0% | 4.0% | 5.0% |
| 50.00 | 23.2% | 6.0% | 3.0% | 7.0% | 4.0% |

TEMA 4h A+ at **$25 risk** (0.50% of $5,000):

- Historical pass **43.4%** (99 weekly starts)
- Bootstrap pass 45.9% · shuffle pass 65.0%
- Median days to pass: 117 · median trades: 46
- Fail max DD 52.5% · fail daily 2.0%
- Full OOS path from 2025-01-04 **passes** at $5,451 after 111 fills,
  321 days, $68 fees, $40 swap. Trough equity $4,901.

At $12.50, bootstrap pass is 81.7% but 68.7% of historical starts are
still incomplete when the sample ends — too slow for a practical eval.
At $37.50–$50 the 3% daily / $150 static floors dominate.

### TEMA 15m A+

Same gates as 4h (A+, ADX ≥ 20, ATR% 0.4–4.0). HTF vote is the 1h resample,
matching the live `15m:1h` map.

OOS closed 12,310. Win 38.5%, E[R] +0.026, PF 1.04. Average stop is 1.17% of
price, so $25 risk is about $2,130 notional.

Best historical pass is **13.0% at $20**. Every full OOS path fails:

| Risk $ | Full path | Days | Fees |
|---:|---|---:|---:|
| 12.50 | fail max DD at $4,844 | 5.3 | $30 |
| 20.00 | fail daily at $4,949 | 3.7 | $34 |
| 25.00 | fail daily at $4,964 | 3.4 | $40 |

A 38% win rate with a near-zero edge clusters enough 1R losses to hit the
$150 Turbo buffer within a few days. Do not use TEMA 15m A+ for this eval.
Keep the 4h A+ book.

### Channel and combined books

Every Channel 15m / 1h full OOS path **fails** the $4,850 floor.
Best historical pass is 7% (1h at $50). Combined TEMA+Channel is
dominated by 15m frequency: at $25, historical pass 8%, full path
fails daily loss on day 19 after $130 fees.

Do not run Channel 15m or 1h as the Turbo evaluation engine on this
sample. TEMA 4h A+ at $20–$25 risk is the only book with a usable
pass rate, and even then more than half of weekly starts breach the
static floor.

### Sizing note

$25 risk on TEMA (avg stop ≈ 3.7% of price) is about $680 notional,
well inside Breakout leverage. Channel 15m fires often enough that
fees alone can consume the $150 Turbo buffer before the +$450 target.
