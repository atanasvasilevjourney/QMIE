# QMIE Terminal App — task tracker

Master plan: `docs/qmie-terminal-app-development-plan.md`

## Phase 1 — Credible terminal (in progress)

### Backend
- [x] Rule engine package + built-in rules (vwap, trend, ema5 pullback)
- [x] `rule_fires` ledger + `GET /rules/feed`
- [x] Bar-close `_rule_engine_pass` + config flags
- [x] `GET /flow/orderflow/{symbol}` (OI, delta, CVD, liq bands)
- [x] `rule_outcomes` table + bar-forward SL/TP job
- [x] Graduation: NEW/TRIAL/GRADUATED from **outcomes**, not fire count
- [x] `PATCH /rules/profile` (enabled rules, TFs, max_symbols)
- [x] `docs/deployment.md` — Terminal env section
- [x] Per-rule backtest CLI (`python -m rule_engine.backtest`)

### Desk UI
- [x] Terminal tab + RulesPanel (catalogue, screener, feed)
- [x] `lightweight-charts` + `/charts/rule`
- [x] Flow Review orderflow block (CVD + liq bands)
- [x] Feed **card grid** (LIVE / WAIT / closed)
- [x] Detail rail (catalogue 4 questions + levels)
- [x] Scan profile UI wired to `PATCH /rules/profile`
- [x] Rule stage column in screener (WAIT engine path when rules emit watch)

### Quality
- [x] `tests/test_rule_engine.py`, `test_flow_orderflow.py`
- [x] E2E smoke script `scripts/terminal-smoke.sh` (see plan §9)
- [x] CI desk job: `web` lint, test, build on every PR/push

## Phase 2 — Measured edge
- [x] `flow_snapshots` on 4h close; Flow screener reads cache when present
- [x] `GET /rules/stream` (SSE) + desk EventSource refresh
- [x] Universe cap 120 in `rule_engine_v1.yaml`
- [x] Desk forward-record panel (`GET /rules/stats`)
- [x] `python -m rule_engine.backtest` walk-forward on CSV or Vision cache
- [x] Briefing agents: terminal + flow, isolated from scanner (33 briefing/desk tests)

## Phase 3 — HL + alerts
- [ ] HL read-only ingest worker
- [ ] 3 HL-context rule plugins
- [ ] CVD divergence + optional FLOW alerts
- [ ] Optional Coinglass proxy (env key)

## Decisions needed (product)
- [ ] Default Terminal TF set: 5m+1h+4h vs 1h+4h only for live scan
- [ ] Separate Discord webhook tag `[RULE]` vs shared channel
- [ ] VP session boundary: UTC day vs rolling 24h