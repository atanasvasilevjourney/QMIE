# Tickdeck-style multi-strategy research (Hyperliquid + live screener)

**Status:** Phase 0 audit (gap list). Source: operator research brief (tickdeck `/pravila`, altFINS-style table, VWAP/trend strategies, HL funding/OI).

**Product principle (non-negotiable in QMIE):** A deterministic **signal engine + forward-test ledger**, with the screener as a **read-only view**. Same code path for backtest and live evaluation. No broker, no Hyperliquid order APIs.

This plan **does not** replace the frozen TEMA stack (`compute_signal`, Pine `quant_visualizer.pine`, `W_*`). New strategies live in **parallel modules** (same pattern as `long_vol/`, `levier/`).

---

## Phase 0 — Audit (current repo vs target)

### What already exists

| ChatGPT phase / feature | QMIE today | Location / notes |
|-------------------------|------------|------------------|
| Python core + Vite desk | Yes | `python/main.py`, `web/`; Vercel hosts **UI only** (`docs/deployment.md`) |
| Closed-bar discipline | Yes | `scanner/scheduler.py`, `test_no_scan_before_bar_close_grace` |
| Single “main” strategy (TEMA 7-component) | Yes | `scanner/signal_engine.py` + Pine parity tests |
| Second strategy (long-vol VWAP + Donchian) | Partial | `python/long_vol/` — backtest + `GET /longvol/candidates`; gates 6–10 open (`tasks/todo.md`) |
| VWAP tape screener (30m) | Yes | `python/levier/` — rolling VWAP dist, RSI, ADX rank; optional `[HL]` **display tag** only (`levier/hl_symbols.py`) |
| Flow / OI / CVD screener | v1 on-demand | `GET /flow/screener`, `flow_metrics.py` — Binance/OKX REST, not HL; no `FlowScheduler` snapshots yet (`docs/spaceman-module-plan.md`) |
| Signal store + idempotency | Yes (TEMA alerts) | SQLite `signals` table; `strategy` column on `TVSignal` |
| Paper / journal | Yes | Manual fills + `QMIE-Paper`; not per-strategy forward ledger |
| Backtest harness | Yes (TEMA) | `python/backtest/`; long-vol has separate event-study path |
| Walk-forward / frozen OOS | Yes (TEMA) | `docs/backtest-baseline.md`, `research/trend_lab/` |
| Multi-agent “desk” DAG | Yes (TEMA only) | `improve/desk.py` — not multi-strategy |
| Charting (desk) | SVG closed-bar | `GET /charts/*` — not a full charting engine |
| Render worker for API | Documented | Scanner on Render; **no** persistent HL WebSocket worker in-repo |

### Gaps (ordered by leverage)

1. **Unified `ResearchStrategy` protocol** — one interface for: `frozen_params()`, `evaluate_closed_bar(df, ctx) -> Signal | None`, used by backtest CLI and live scanner. Today: TEMA is special-cased; `long_vol` and `levier` are separate shapes.
2. **Forward ledger** — append-only live signals with `bar_close_ts`, later marked WIN/LOSS/TIMEOUT by a **separate** job (tickdeck NEW / on-trial / graduated). Today: SQLite stores TEMA alerts; no strategy-level live scorecard.
3. **Named strategies from the brief** — long VWAP, short VWAP, 4H trend, trend pullback: **not implemented** as signal modules (Levier is *tape rank*, not rule triggers; long-vol is Donchian breakout, not pullback).
4. **Hyperliquid data plane** — REST reachable from Cloud VM (`docs/streaming-data-sources.md`); **not wired**. Policy: HL **must not** feed `compute_signal` or Pine path. HL is for **Spaceman / research** (funding hourly, OI, `metaAndAssetCtxs`, optional candles).
5. **Always-on ingest** — ChatGPT plan needs WS + gap backfill outside Vercel. QMIE uses bar-close REST polling in-process today. Gap: dedicated `hl_ingest` worker (Docker/Fly/Render worker) writing snapshots to DB/Redis.
6. **Screener UI (tickdeck catalogue)** — Desk has OPS/SCREENS/Flow pieces; missing: per-strategy **rule cards** (what / why / when / exit), **stage** (forming / triggered / invalidated), **live record** (n, WR, expectancy) per strategy.
7. **Postgres** — ChatGPT suggests Supabase; QMIE is **SQLite-first** (+ optional Redis). Recommendation: extend SQLite schema for `research_signals` and `hl_ctx_snapshots` until row volume forces Postgres (operator choice).
8. **Regime detection** — Mentioned in brief; partial via radar/daily trend label only. No shared regime gate for plugin strategies.
9. **Charting engine** — Referenced OSS repos are **out of scope** for core desk; keep SVG + TradingView deep links unless a dedicated CHARTS phase is approved.

### Explicit non-goals (repo policy)

- Hyperliquid (or any) **trading** API, CCXT private keys, wallet state for sizing.
- Tick streaming into TEMA score or mid-bar alerts.
- Retuning `W_*` from MCP, flow panel, or LLM Take.
- Replacing Binance USDT-M as the **Pine parity** venue for TEMA.

---

## Architecture (QMIE-shaped)

```
                    ┌─────────────────────────────────────┐
                    │  TEMA path (unchanged)              │
                    │  OKX/Binance REST → compute_signal  │
                    │  → alerts (Pine parity)             │
                    └─────────────────────────────────────┘

┌──────────────────────────┐     ┌──────────────────────────────┐
│ HL ingest worker         │     │ Exchange REST (OKX/Binance)  │
│ (Render/Fly/VPS)         │     │ candles for research symbols │
│ WS: candles 4h/1h/15m    │     └──────────────┬───────────────┘
│ REST: metaAndAssetCtxs   │                    │
│ gap detect + backfill    │                    ▼
└────────────┬─────────────┘     ┌──────────────────────────────┐
             │                   │ ResearchEngine (Python)        │
             └──────────────────►│ closed bar only                │
                                 │ plugins: vwap_long, vwap_short │
                                 │ trend, trend_pullback          │
                                 │ (+ phase 6: funding/OI rules)  │
                                 └──────────────┬───────────────┘
                                                │
                    SQLite: candles, hl_ctx, research_signals, outcomes
                                                │
                                                ▼
                    Vercel desk: Research tab — altFINS/tickdeck table
                    Render API: SSE or poll `/research/screener`
```

**Hosting split (matches existing deploy):**

| Component | Host |
|-----------|------|
| Desk UI | Vercel (`web/dist`, rewrites to Render) |
| FastAPI + TEMA scheduler | Render / Docker |
| HL WebSocket ingest | **New** long-lived worker (not Vercel serverless) |

---

## Strategy specs (draft parameters — freeze before live ledger)

All fire **only** on closed bars. VWAP anchor for crypto: **UTC daily session** (00:00 UTC reset) unless a strategy YAML says rolling 24h — document one choice per strategy in `configs/research_*.yaml`.

| Strategy ID | Hypothesis | Trigger (draft) | Exit (draft) |
|-------------|------------|-----------------|--------------|
| `vwap_long` | Buyers reclaim session VWAP | Close above VWAP after ≥N bars below; volume > median; HTF not bearish | SL below reclaim low or 1.5×ATR; TP 1R scale |
| `vwap_short` | Failed VWAP reclaim | Wick above VWAP, close below; bearish HTF filter | Mirror |
| `trend_4h` | Trend persistence | EMA stack + ADX ≥ threshold + Donchian break | ATR trail |
| `trend_pullback_4h` | Enter existing trend | Trend valid; pullback to EMA21 or VWAP within depth bound; resume candle | SL beyond pullback; ½ at 1R |

**Phase 6 (HL-native, differentiated):** funding squeeze, OI expansion vs price, liquidation flush, BTC lag RS — require `hl_ctx` time series from ingest.

---

## Screener columns (target UI)

`updated`, `symbol`, `strategy`, `side`, `timeframe`, `stage`, `bar_age`, `entry`, `stop`, `r_to_target`, `funding`, `oi_chg`, `vol_24h`, `live_n`, `live_wr`, `live_e`, `status` (NEW / trial / graduated).

Filters: strategy, side, min OI/volume, stage, status.

Rule catalogue page: four questions per strategy (tickdeck pattern).

---

## Evaluation gates

1. Frozen backtest per strategy (fees/slippage conservative; next-bar-open fills).
2. Walk-forward + locked lockbox file per strategy YAML.
3. Forward ledger: write once at emit; outcome job never rewrites history.
4. Status: NEW until 5 live matches; trial until 10; graduated only after minimum n.
5. Drift monitor: live expectancy vs backtest → alert (Discord/Telegram optional).

---

## Phased delivery (repo-aligned)

| Phase | Deliverable | Gate |
|-------|-------------|------|
| **0** | This audit + `ResearchStrategy` RFC in code | Gap list signed off |
| **1** | `python/hl/` read-only client + `hl_ingest` skeleton; SQLite `hl_ctx_snapshots` | 7d run, no unexplained candle gaps |
| **2** | `python/research/` package: protocol + 4 strategies + unit tests on fixtures | Parity vs frozen vectors; no lookahead tests |
| **3** | Backtest CLI per strategy + committed lockbox CSV | Params frozen in YAML |
| **4** | `GET /research/screener` + desk tab (persona: spaceman or new “research”) | Signal visible within 1 bar of close |
| **5** | Forward ledger + scorecard + tickdeck status flags | 30+ live signals per strategy before trusting UI stats |
| **6** | HL-native rules using funding/OI | Same gates as phase 5 |

**Parallel work already in flight:** finish `long_vol` gates 6–9 (`tasks/todo.md`) — do not duplicate Donchian logic inside VWAP plugins.

---

## External references (research only)

| Reference | Use in QMIE |
|-----------|-------------|
| [tickdeck pravila](https://tickdeck.xyz/pravila) | Rule catalogue UX + NEW/trial graduation |
| Osprey (funding heatmap) | Spaceman funding view layout |
| vsBTC (HL WS pattern) | Ingest worker subscription shape |
| `hyperliquid-python-sdk` | Optional; prefer thin `aiohttp` like existing exchange clients |
| Algorithmic-Trading-Engine / signal-research-engine / HMIE repos | Patterns for plugin registry and ledgers — **no** new runtime deps without approval |

**Rate limits (verify in HL docs before sizing):** REST weight/min, WS connection cap, `candleSnapshot` weight per 60 bars — token bucket backfill, WS for live closes.

---

## Risks (from brief, QMIE-specific)

| Risk | Mitigation |
|------|------------|
| Venue mix-up (HL USDC vs Binance USDT-M) | Never route HL candles into TEMA; badge `data_source` on every row |
| Lookahead | `bar_closed` enforced at `ResearchEngine` boundary |
| WS gaps | Backfill + mark signals `unreliable` if gap overlaps window |
| Multiple testing across 25×200 | Trial thresholds + regime-stratified reports |
| Vercel as scanner host | Forbidden — UI only |
| Scope creep into execution | `places_orders: false` on all research API responses |

---

## Phase 0 decision log

| Question | Recommendation |
|----------|----------------|
| HL for live candles on research strategies? | **Yes**, read-only ingest worker + SQLite |
| HL for TEMA/Pine alerts? | **No** |
| Postgres now? | **No** — SQLite until ingest volume proves need |
| Worker host | **Render background worker** or second Fly process (operator已有 Render for API) |
| First implementation slice | Phase 1 HL ctx poll + Phase 2 `vwap_long`/`vwap_short` on **HL 4h** only (two strategies, one TF) |

---

## Next engineering slice (Phases 1–2 starter)

1. Add `python/hl/info_client.py` — `candle_snapshot`, `meta_and_asset_ctxs`, `all_mids` (aiohttp, no SDK dep).
2. Add `python/research/protocol.py` — `ResearchSignal` dataclass + `ResearchStrategy` ABC.
3. Implement `vwap_long` / `vwap_short` with tests from `tests/conftest.py` OHLCV fixtures.
4. Migration in `db.py`: `research_signals` table (strategy_id, symbol, side, tf, bar_ts, stage, params_hash).
5. Wire `GET /research/screener` read path (empty until scheduler registers).

Operator confirmation needed before Phase 1 land:

- Accept HL as **research venue only** (explicit scope OK per `streaming-data-sources.md` overlay wording).
- Worker hosting target (Render worker vs Fly).
- VWAP session anchor: UTC daily vs rolling 24h.