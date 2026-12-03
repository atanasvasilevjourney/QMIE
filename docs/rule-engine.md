# Rule engine (multi-strategy, TEMA-independent)

Signal-only plugin rules on the **same crypto universe** as the scanner.
Uses `scanner.indicators` (RMA/EMA/ATR/ADX). Does **not** call `compute_signal`
or change Pine `W_*`.

## Built-in rules (v1)

| rule_id | Name | TF |
|---------|------|-----|
| `vwap_long` | Session VWAP reclaim | 4h, 1h |
| `vwap_short` | VWAP rejection wick | 4h, 1h |
| `trend_stack` | EMA 12/26/50 + Donchian break | 4h, 1h |
| `trend_pullback` | Trend + shallow pullback resume | 4h, 1h |

Config: `python/configs/rule_engine_v1.yaml`  
VWAP anchor: **UTC calendar day** (see `rule_engine/features.py`).

## API

- `GET /rules/catalog` — tickdeck-style copy per rule
- `GET /rules/screener?timeframe=4h&rule_id=&limit=48`

Desk: **Rules** tab (lazy scan on open).

## CLI (offline symbols)

```bash
cd python
python -m rule_engine.cli catalog
SCAN_DATA_SOURCE=okx python -m rule_engine.cli screener --timeframe 4h --limit 10
```

## Adding a rule

1. Subclass `RuleStrategy` in `rule_engine/rules/`.
2. Register in `rule_engine/registry.py`.
3. Add params under `configs/rule_engine_v1.yaml`.
4. Add tests in `tests/test_rule_engine.py`.

## Next (not in v1)

- Forward ledger table + outcome job
- `python -m research.run` backtest per rule_id
- Optional scheduler pass on bar close (cache snapshots)