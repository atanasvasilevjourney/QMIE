# QMIE Terminal App — development plan

**Product:** Desk **Terminal** + **Flow** orderflow — a tickdeck-style, rule-based live crypto screener and credibility feed on top of the existing QMIE scanner.  
**As of:** 2026-03-27  
**Branch / PR:** `cursor/rule-engine-signals-a839`, [#52](https://github.com/atanasvasilevjourney/QMIE/pull/52)

**North star:** Operator picks **strategies**, scans **liquid USDT perps**, reviews **charts + orderflow**, and trusts **forward-recorded** rule performance — **manual entry only**.

**Non-goals (unchanged):** Broker execution, Hyperliquid order API, retuning TEMA `W_*` from UI/LLM, sub-minute alerts into the 7-component score, equities/options GEX.

---

## 1. Problem and positioning

| Reference | What users want | QMIE answer |
|-----------|-----------------|-------------|
| [tickdeck pravila](https://tickdeck.xyz/pravila) | Open rules, live match record, full-market scan | Rule catalogue + `rule_fires` + feed (outcomes next) |
| [PerpSignal Desk](https://perpsignaldesk.com/) | Live OB, liq/liquidity heatmaps, CHOP, Cipher 15m AI, paper SaaS | Terminal **display** parity (PSD-1–4); **no** Cipher clone — see `docs/competitive-perpsignaldesk.md` |
| TradeTerminal / SignalCortex mocks | LIVE/WAIT cards, detail rail, measured stats | Terminal UI v2 + graduation on outcomes |
| Coinglass / Hyblock | OI, CVD, liquidation heatmaps | Flow screener + `/flow/orderflow` (v1 bands) |
| TwilightCore terminal | WS ticks, AI confidence | **Decline** as signal engine; optional template Take on flow only |

**Dual product in one desk:**

1. **TEMA book** — Pine-parity swing scanner (frozen OOS path).  
2. **Terminal app** — Plugin rule engine + flow/orderflow context + paper/journal tags.

They share universe, REST clients, notifiers, and SQLite — **not** scoring math.

---

## 2. Success criteria (definition of done)

### MVP (Terminal v1.0)

- [ ] Operator can enable/disable rules and timeframes from a **persisted scan profile** (server + UI).
- [ ] Bar-close scan runs on Render for configured TFs (5m / 1h / 4h) without blocking TEMA.
- [ ] **Live feed** shows fires with symbol, rule, levels, bar time; UI supports **card grid** + detail.
- [ ] **Graduation badges** use **forward outcomes** (WIN/LOSS on SL/TP touch), not fire count alone.
- [ ] Chart: `lightweight-charts` + EMA pack per rule; TV deep link for execution.
- [ ] Flow: OI/CVD screener + symbol **orderflow** (delta series, liq bands) with `data_source` / `delta_source` badges.
- [ ] Deploy: Vercel desk + Render API documented; `RULE_ENGINE_*` env vars in runbook.
- [ ] CI green: rule engine + flow orderflow tests; desk `npm run build`.

### v1.1 (credibility + scale)

- [ ] Per-rule **backtest CLI** (Vision/REST history, same `RuleStrategy.evaluate`).
- [ ] Universe **80–200** symbols with snapshot cache (no N× REST per desk click).
- [ ] SSE `GET /rules/stream` (bar-close events + new fires).
- [ ] Optional Discord/Telegram for **graduated** rules only (`RULE_ENGINE_NOTIFY`).

### v1.2 (differentiation)

- [ ] HL **read-only** ingest (OI, funding, liq events) for 3+ rule plugins.
- [ ] CVD–price divergence alerts (flow lane).
- [ ] Optional Coinglass API proxy for aggregate liq heatmaps (operator key).

---

## 3. Architecture

```text
┌──────────────────────────────────────────────────────────────────┐
│  Vercel — QMIE Desk (static SPA)                                  │
│  ORBIT │ OPS/Today │ Flow │ Terminal │ Charts │ Journal │ Guide   │
└────────────────────────────┬─────────────────────────────────────┘
                             │ HTTPS (rewrites → Render)
┌────────────────────────────▼─────────────────────────────────────┐
│  Render / Docker — FastAPI (:8080)                                 │
│  ┌─────────────┐ ┌──────────────┐ ┌─────────────┐ ┌──────────────┐ │
│  │ TEMA sched  │ │ Rule sched   │ │ Flow cache  │ │ Radar/Levier │ │
│  │ compute_    │ │ rule_engine  │ │ (snapshots) │ │ (existing)   │ │
│  │ signal      │ │ evaluate     │ │ flow_metrics│ │              │ │
│  └──────┬──────┘ └──────┬───────┘ └──────┬──────┘ └──────────────┘ │
│         │               │                 │                        │
│         ▼               ▼                 ▼                        │
│     signals         rule_fires      flow_snapshots (planned)        │
│                     rule_outcomes   (SQLite aiosqlite)              │
└────────────────────────────┬─────────────────────────────────────┘
                             │
              OKX / Binance / Bybit public REST
              (optional HL info worker — overlay only)
```

**Key invariants:** Closed-bar + 5s grace for alerts; Pine path untouched; notifier failures isolated; `quantity` always 0 on desk actions.

---

## 4. Workstreams and epics

### WS-A — Rule engine (backend)

| Epic | Description | Acceptance |
|------|-------------|------------|
| A1 Catalogue | Stable `RuleStrategy` protocol + YAML profile | `GET /rules/catalog`; 5+ built-in rules |
| A2 Live scan | `_rule_engine_pass` per TF on bar close | `last_rule_scan`, stats in `/health` |
| A3 Ledger | Idempotent `rule_fires` | Unique `(rule_id, symbol, tf, bar_ts)` |
| A4 Outcomes | Bar-forward SL/TP resolution | `rule_outcomes`; graduation uses match count |
| A5 Notify | `RULE-{id}` → `dispatch_inbound` | Graduated only; env-gated |
| A6 Backtest | `python -m rule_engine.backtest` | Report WR, expectancy, fees per rule |

**Status:** A1–A3, partial A5 shipped on PR #52. **A4, A6** = next priority.

### WS-B — Terminal UI (desk)

| Epic | Description | Acceptance |
|------|-------------|------------|
| B1 Nav + panel | Terminal tab, catalogue, screener, feed poll | RulesPanel / Terminal naming |
| B2 Chart | Dynamic `lightweight-charts`, `/charts/rule` | EMA20/50 + entry/SL/TP |
| B3 Cards v2 | SignalCortex grid: LIVE / WAIT / closed | Uses feed + outcomes |
| B4 Detail rail | Catalogue 4 questions + feature JSON | TradeTerminal-style, no fake AI % |
| B5 Profile | Strategy picker → `PATCH /rules/profile` | Survives refresh; YAML default |

**Status:** B1–B2 shipped. **B3–B5** next.

### WS-C — Flow & orderflow (Spaceman)

| Epic | Description | Acceptance |
|------|-------------|------------|
| C1 Screeners | OI, CVD, VP, TPO, funding | `GET /flow/screener` |
| C2 Orderflow API | Delta/CVD series + liq bands | `GET /flow/orderflow/{symbol}` |
| C3 Snapshots | `flow_snapshots` + scheduler | Screener reads DB, not live fan-out |
| C4 UI drill-down | CVD sparkline + liq table in Review | FlowDeskPanel |
| C5 Divergence | Price vs CVD detector | Tests + optional FLOW alert |
| C6 Depth heatmap | Research: depth snapshots | Display-only; rate-limit aware |

**Status:** C1–C2, C4 partial shipped. **C3, C5, C6** planned (`docs/orderflow-liquidation-maps.md`).

### WS-D — Data & universe

| Epic | Description | Acceptance |
|------|-------------|------------|
| D1 Top-N universe | Volume-ranked perps + liquidity floor | Config + tests |
| D2 Multi-venue badge | `data_source`, `delta_source` on every row | OKX fallback on cloud VM |
| D3 HL overlay worker | `metaAndAssetCtxs`, optional WS | No `compute_signal` |
| D4 External feeds | Coinglass proxy (optional key) | Labeled third-party |

### WS-E — Platform & quality

| Epic | Description | Acceptance |
|------|-------------|------------|
| E1 Deploy | Render env doc: `RULE_ENGINE_LIVE_SCAN`, notify flags | `docs/deployment.md` § Terminal |
| E2 Observability | `/health` rule_engine stats, last scan timestamps | Operator can debug stale feed |
| E3 Security | No shadow MCP for trading; public routes only | AGENTS.md compliance |
| E4 CI | pytest + web build on PR | GitHub Actions |

### WS-F — TEMA lane (parallel, frozen)

- No scope merge: journal may link manual fills to `RULE-*` or `QMIE-*` separately.
- One-knob catalog: `SCAN_TIMEFRAMES=4h` then `sig_min_adx` — per `strategy/reviews/`.

---

## 5. Phased roadmap

### Phase 0 — Foundation ✅ (PR #52)

Rule engine package, ema5 pullback, scheduler hook, `rule_fires`, feed/catalog/screener/profile, Terminal chart, docs.

### Phase 1 — Credible terminal (current focus)

**Goal:** Trustworthy live product without rewrite.

1. **Outcomes job** — `rule_outcomes` table; nightly or bar-close worker marks WIN/LOSS/OPEN.
2. **Graduation fix** — NEW &lt;5 **resolved** matches; TRIAL &lt;10; GRADUATED thereafter.
3. **Terminal UI v2** — card grid + WAIT state from engine.
4. **Scan profile API** — persist enabled rules + max_symbols to SQLite.
5. **Deployment** — merge PR #52; Render env template; smoke on production.

**Exit:** Operator demo: pick 2 rules → see live fires → chart + orderflow on symbol → badge reflects outcomes.

### Phase 2 — Measured edge

1. Per-rule backtest CLI + desk panel (stats only).
2. `flow_snapshots` scheduler; fast Flow tab.
3. SSE `/rules/stream`.
4. Universe 120+ with staggered TF passes.

**Exit:** Each rule shows backtest + forward stats side by side.

### Phase 3 — Full-market + HL differentiation

1. HL ingest worker (read-only).
2. Rules: funding squeeze, OI expansion, BTC lag (tickdeck-class).
3. Flow alerts (dedup, daily cap).
4. Optional Coinglass liq heatmap embed/proxy.

**Exit:** Terminal competes on **positioning** rules, not only EMA/VWAP.

### Phase 4 — Polish (optional)

- L2 liquidity heatmap (display).
- Terminal PnL strip (paper tagged `RULE-*`).
- Mobile-friendly Terminal layout.
- Auth (Clerk) only if multi-tenant hosting is required.

---

## 6. API surface (target)

| Route | Workstream | Phase |
|-------|------------|-------|
| `GET /rules/catalog` | A | 0 ✅ |
| `GET /rules/screener` | A | 0 ✅ |
| `GET /rules/feed` | A | 0 ✅ |
| `GET /rules/profile` | A | 0 ✅ |
| `PATCH /rules/profile` | A | 1 |
| `GET /rules/stream` | A | 2 |
| `GET /charts/rule` | B | 0 ✅ |
| `GET /flow/screener` | C | 0 ✅ |
| `GET /flow/orderflow/{symbol}` | C | 0 ✅ |
| `GET /flow/{symbol}` | C | 2 |
| `GET /flow/leaderboard` | C | 2 |

Full rule-engine usage: `docs/rule-engine.md`.

---

## 7. Data model (SQLite additions)

| Table | Phase | Purpose |
|-------|-------|---------|
| `rule_fires` | 0 ✅ | Alert ledger |
| `rule_outcomes` | 1 | WIN/LOSS/OPEN, exit bar, R-multiple |
| `rule_scan_profile` | 1 | Enabled rules, TFs, max_symbols |
| `flow_snapshots` | 2 | Cached OI/CVD/funding per bar |
| `flow_alerts` | 3 | Optional FLOW-* notifications |

---

## 8. Environment variables (Render)

| Variable | Default | Purpose |
|----------|---------|---------|
| `RULE_ENGINE_ENABLED` | true | Master switch |
| `RULE_ENGINE_LIVE_SCAN` | true | Bar-close passes |
| `RULE_ENGINE_NOTIFY` | false | Discord/Telegram for graduated rules |
| `SCAN_DATA_SOURCE` | binance | okx on geo-blocked VMs |
| `SCAN_AUTO_UNIVERSE_TOP_N` | (existing) | Universe size |
| `COINGLASS_API_KEY` | empty | Phase 3 optional |

---

## 9. Testing strategy

| Layer | What to run |
|-------|-------------|
| Unit | `pytest tests/test_rule_engine.py`, `test_ema5_pullback.py`, `test_flow_orderflow.py` |
| Integration | Mocked exchange JSON for flow + rule scan |
| E2E manual | Desk: Terminal feed + Flow orderflow + chart; `./scripts/terminal-smoke.sh` or `BASE_URL=https://qmie.onrender.com ./scripts/terminal-smoke.sh` |
| Regression | `test_no_scan_before_bar_close_grace`, `test_notifier_failure_isolated` |
| UI | `cd web && npm run lint && npm run build` |

**Evidence for release:** Screen recording of Terminal + Flow path; `/health` showing `rule_engine_passes` incrementing after 4h close (or `POST /scan/once` in staging).

---

## 10. Risks and mitigations

| Risk | Mitigation |
|------|------------|
| Fake credibility (fire count ≠ edge) | Ship Phase 1 outcomes before marketing “graduated” |
| Rate limits at scale | Snapshot tables; cap symbols per pass |
| Proxy CVD on OKX | Always show `delta_source` |
| Scope creep (AI %, broker) | PR checklist + this doc non-goals |
| Vercel as scanner host | Forbidden — `docs/deployment.md` |
| Pine drift from rules | Rules never call `compute_signal` until explicit spec |

---

## 11. Team execution model

Recommended **parallel tracks** after Phase 1 kickoff:

- **Track 1 (1 engineer):** Outcomes + graduation + notify gating.  
- **Track 2 (1 engineer):** Terminal UI v2 + profile API.  
- **Track 3 (0.5 engineer):** Flow snapshots + divergence.  

Single developer: strict order **1 → 2 → 3** per phase list.

**Sprint cadence:** Align with `python/improve/review.py` — **one variable** per week for TEMA; rule engine may tune **one rule param** per review file, not `W_*`.

---

## 12. Related documents

| Doc | Role |
|-----|------|
| `docs/tickdeck-terminal-rebuild.md` | Phase A–H shorthand |
| `docs/terminal-capabilities-research.md` | Competitive gap analysis |
| `docs/orderflow-liquidation-maps.md` | OI/CVD/liq map spec |
| `docs/spaceman-module-plan.md` | Flow module depth |
| `docs/rule-engine.md` | Adding rules |
| `docs/streaming-data-sources.md` | Venue policy |
| `docs/competitive-perpsignaldesk.md` | PerpSignal Desk benchmark |
| `docs/deployment.md` | Vercel vs Render |
| `tasks/terminal-app-todo.md` | Checkable sprint list |

---

## 13. Immediate next actions (Week 1)

1. Merge PR #52 to `master` after CI review.  
2. Implement `rule_outcomes` + graduation on match count.  
3. Add `PATCH /rules/profile` + desk persistence.  
4. Terminal card grid MVP (feed polling).  
5. Update `docs/deployment.md` with Terminal env block.  
6. Smoke test on Render with `SCAN_DATA_SOURCE=okx` + `RULE_ENGINE_LIVE_SCAN=true`.