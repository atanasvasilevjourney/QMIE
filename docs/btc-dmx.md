# BTC DMX (TEMA cross + MACD)

TradingView strategy **BTC DMX** (operator screenshot): daily BTC, long only, leverage 1.

| Input | Default |
|-------|---------|
| First / second / third EMA | 9 / 70 / 120 (plain `ema` on close) |
| MACD | 16 / 34 / signal 70 |
| Combine | **OR** |
| Backtest from | 2018-01-01 |

This is **not** QMIE live TEMA scoring (9/90/199 seven-component grades). It is a separate research lane.

## Logic

1. **Triple EMA block** — same as `TEMA-TEMPLATE` notebook: buy on any pairwise bullish cross (9↗70, 9↗120, 70↗120); sell on any bearish cross.
2. **MACD block** — `scanner.indicators.ema` MACD line vs signal cross.
3. **OR** — entry if either block fires entry; exit if either block fires exit.
4. Signals shift +1 bar before simulation (no same-bar lookahead).

Pine sibling: `pine/btc_dmx.pine`.

## Python

```bash
cd python
python -m backtest.dmx_run --symbol BTCUSDT --tf 1d --start 2018-01-01
```

Optional flags: `--ema1`, `--ema2`, `--ema3`, `--macd-fast`, `--macd-slow`, `--macd-signal`, `--combine or|and`.

## Reference metrics (2026-12, Binance Vision `BTCUSDT` 1d)

| Metric | Python replay | TV screenshot (BTCUSD) |
|--------|---------------|------------------------|
| Trades | 38 round trips | 58 |
| Profit factor | ~3.5 | 2.26 |
| Sharpe | ~0.97 | 1.02 |
| Max DD | ~−57% | −58.7% |
| Avg bars / trade | ~34 | 31 |

Trade count differs most likely from **index feed (BTCUSD vs USDT)** and TV strategy accounting (order counts / partial fills). Shape (DD, Sharpe, PF) is in family.

## Related uploads

- `research/external/qqq_tema_macd_boruta_ensemble.py` — QQQ **TEMA-on-price MACD** grid + Boruta ensemble (different MACD definition).
- Notebook triple-EMA grid — crossover search on TQQQ; not the fixed 9/70/120 DMX params.