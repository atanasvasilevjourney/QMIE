# Terminal rebuild — research: what we have, what we can add

**Date:** 2026-03-27  
**References:** [tickdeck pravila](https://tickdeck.xyz/pravila), [TwilightCore AI Trading Terminal](https://twilightcore.info/projects/ai-trading-terminal), TradeTerminal / SignalCortex UI mocks (operator), QMIE PR [#52](https://github.com/atanasvasilevjourney/QMIE/pull/52) branch.

**Constraint:** QMIE remains **signal-only** — no broker, no HL order API, TEMA/Pine path frozen unless explicit OOS review.

---

## 1. Executive summary

You can get **80% of the “pro terminal” feel** (catalogue, live scanner, chart, feed, alerts, credibility badges) by **extending the rule engine + desk Terminal** on the existing Render/Vercel split. You do **not** need a greenfield Next.js + WebSocket + LLM stack like TwilightCore to match **tickdeck’s** trust model.

The **20% gap** vs Bloomberg-style mocks is mostly: **order book / L2**, **sub-minute streaming**, **LLM “confidence” panels**, and **full brokerage simulation** — each is optional and often **conflicts** with closed-bar discipline unless scoped as a separate “intraday monitor” product.

---

## 2. Inventory — what QMIE already accomplishes

### 2.1 Product lanes (independent engines)

| Lane | Engine | Timeframes | Output | Desk home |
|------|--------|------------|--------|-----------|
| **TEMA swing** | `compute_signal` + Pine | 1h/4h | A/A+ alerts | OPS, Screens, Charts |
| **Rule terminal** | `rule_engine/*` | 5m/1h/4h | Rule hits + ledger | Terminal tab |
| **Flow / Spaceman** | `flow_metrics` + `flow_orderflow` | 1h/4h | OI, bar-Δ, CVD, VA, funding, **liq bands** | Flow tab |
| **Levier tape** | `levier/` | 30m | VWAP dist leaderboard | OPS (Levier panel) |
| **Long-vol** | `long_vol/` | 15m | Donchian compression | API `/longvol` (partial) |
| **Radar spot** | `radar/` | 1d | RGG + coils | OPS / Today |

All share: **universe**, REST clients, journal, paper (`source=paper`), optional Discord/Telegram.

### 2.2 Terminal slice (rule engine — branch / PR #52)

| Capability | API / code | Notes |
|------------|------------|--------|
| Rule catalogue | `GET /rules/catalog` | 4 questions per rule (tickdeck pattern) |
| On-demand scan | `GET /rules/screener` | Top-N universe, multi-rule |
| Live bar-close scan | `ScannerScheduler._rule_engine_pass` | `RULE_ENGINE_LIVE_SCAN` |
| Fire ledger | `rule_fires` table | Idempotent per bar |
| Live feed | `GET /rules/feed` | NEW / TRIAL / GRADUATED (by **fire count** today) |
| Scan profile | `GET /rules/profile` | YAML-backed |
| Charting | `GET /charts/rule` + `lightweight-charts` | OHLC + EMA20/50 + levels |
| Alerts | `RULE-{id}` via `dispatch_inbound` | `RULE_ENGINE_NOTIFY` (default off) |
| Built-in rules (5) | VWAP L/S, trend stack, trend pullback, **ema5 pullback** | Plugins in `rule_engine/rules/` |

### 2.3 Credibility & research (partial)

| Capability | Status |
|------------|--------|
| TEMA walk-forward OOS | `docs/backtest-baseline.md`, `backtest/` |
| Per-rule backtest CLI | **Not wired** for `rule_engine` yet |
| Forward **outcomes** (WIN/LOSS on rule fires) | **Not built** — badges are approximate |
| OpenAI Take overlay | TEMA signals only (`/agents/analysis`) |
| Paper auto-fill on alerts | TEMA + configurable; rules can use same path via `signals` insert on notify |

---

## 3. Reference products — what they optimize for

### 3.1 Tickdeck

- **25 named rules**, public catalogue, **no formulas** on marketing page.
- **NEW** until 5 live matches, **trial** until 10 — then trust leaderboard.
- **HL-native** data (funding, OI, liquidations, wallets) for differentiated rules.
- **Closed 4h** (some 15m) — aligns with QMIE closed-bar policy.

**QMIE fit:** High. Rule engine + ledger + feed is the same product shape.

### 3.2 TwilightCore AI Trading Terminal

- **Equities** SPY/TSLA, **1m candles**, **15s WebSocket** refresh.
- **25+ indicators** on chart, **Claude** signals with **confidence %**.
- **Paper brokerage** ($100k), Kelly, slippage, Backtrader Sharpe on panel.
- Order book + trade history widgets.

**QMIE fit:** **UI layout** inspiration only. Engine should stay **deterministic rules + measured ledger**, not LLM confidence. Streaming L2 is a **separate ingest** project.

### 3.3 TradeTerminal-style (WAIT + pros/cons + hit rate)

- Multi-TF bias text, liquidity/BOS/FVG narrative, **measured TP1/TP2 hit rates**.
- States: BUY / SELL / **WAIT**.

**QMIE fit:** Add **`stage: WAIT | TRIGGERED`** per symbol+rule; right-rail **catalogue + feature JSON** as “pros/cons”; hit rates from **phase F outcomes**, not LLM.

### 3.4 SignalCortex “live rooms”

- Grid cards: **LIVE**, **Waiting for entry**, **TP2 hit / Stopped out**.
- Strategy name on every card (e.g. Opening Range Breakout).

**QMIE fit:** High. Terminal UI v2 = card grid fed by `rule_fires` + outcome job.

---

## 4. Gap matrix (can add vs should not)

| Feature | User mocks / TwilightCore | QMIE today | Can add? | How / cost |
|---------|---------------------------|------------|----------|------------|
| Multi-strategy picker | ✓ | Partial (filter in UI) | ✓ | localStorage + server profile table |
| All-crypto scan | ✓ | top 80 REST | ✓ | Raise `max_symbols_per_pass`, `SCAN_AUTO_UNIVERSE_TOP_N`, staggered TF passes |
| Live feed cards | ✓ | List feed | ✓ | UI grid + stages |
| Chart + indicators | RSI/MACD/BB | EMA20/50 | ✓ | Server overlays per rule; optional RSI pane |
| Drawing tools | ✓ | ✗ | Maybe | Defer or TV deep link — high UI cost |
| Order book / depth | ✓ | ✗ | Later | OKX/Binance depth REST or HL L2 — not for rule **scoring** |
| **Liquidation heatmap** | ✓ | Partial | ✓ v1 | `GET /flow/orderflow/{symbol}` — Binance force orders + model bands; see `docs/orderflow-liquidation-maps.md` |
| **OI / Delta / CVD maps** | ✓ | Partial | ✓ | Screener + CVD series API; footprint/L2 heatmap phase OF-6 |
| WebSocket tick stream | ✓ | ✗ | Later | Ingest worker; **do not** fuse into TEMA score |
| LLM confidence 90% | ✓ | Template Take only | **Avoid** for rules | Use graduation + backtest WR |
| Paper P&L dashboard | ✓ | Paper + journal | ✓ | Tag `RULE-*` paper rows; Terminal P&L strip |
| Per-strategy backtest panel | ✓ | TEMA only | ✓ | `python -m rule_engine.backtest --rule X` |
| Real tickdeck match counts | ✓ | Fire count proxy | ✓ | Outcome worker on SL/TP touch |
| HL funding/OI rules | tickdeck 9–24 | Flow v1 partial | ✓ | `hl_ctx` snapshots + new plugins |
| Wallet consensus | tickdeck 23 | ✗ | Hard | HL public wallets — research + compliance copy |
| SSE live updates | implied | 30s poll | ✓ | `GET /rules/stream` |
| Mobile / auth | some | Desk only | Later | Vercel + Clerk optional — not core edge |

---

## 5. What we can accomplish (realistic milestones)

### Milestone 1 — “Credible terminal” (4–6 engineering themes, no new venue)

1. **Outcome job** — After each fire, track bar-forward SL/TP → `rule_outcomes`; graduation uses **match count**, not fire count.
2. **Terminal UI v2** — SignalCortex-style **card grid** + TradeTerminal-style **detail rail** (catalogue + levels + WAIT).
3. **Scan profile** — Persist enabled rules, TF, top-N (SQLite or JSON on API).
4. **Per-rule backtest** — Vision/OKX historical, same `RuleStrategy.evaluate`, report WR/expectancy/**fees**.
5. **Chart packs** — `/charts/rule?pack=ema5` adds RSI subplot data for lightweight-charts.

**Outcome:** Feels like tickdeck + your mocks **without** pretending to be Bloomberg.

### Milestone 2 — “Full market crypto” (ops + data)

1. Universe **120–200** symbols with **token-bucket** kline fetch + cached snapshots table.
2. **Bar-close scheduler** writes `rule_scan_snapshots` so desk opens instantly (Spaceman plan pattern).
3. **Discord/Telegram** channels per rule or per graduation status.

**Outcome:** Live scanner on “all liquid perps” the API can serve.

### Milestone 3 — “Tickdeck differentiated rules” (HL read-only)

1. **`hl_ingest` worker** — `metaAndAssetCtxs`, optional WS candles (Render/Fly).
2. Plugins: **funding squeeze**, **OI expansion**, **BTC lag** (from tickdeck list).
3. Flow tab merged **view** optional — same row, rule + flow columns.

**Outcome:** Not “another EMA screener”; HL positioning edge.

### Milestone 4 — “TwilightCore-like polish” (optional, scope watch)

1. WebSocket **push** to desk (not 15s fake ticks — **bar close + new fires** only).
2. Richer paper sim (fees, slippage %) on rule tags only.
3. Portfolio analytics strip (paper equity by rule_id).

**Do not:** Claude-as-signal-engine for entries (conflicts with frozen rules narrative).

---

## 6. Recommended additions (priority order)

| # | Addition | User value | Fits QMIE? |
|---|----------|------------|------------|
| 1 | `rule_outcomes` + graduation on **matches** | tickdeck trust | ✓ |
| 2 | Live **room cards** UI | SignalCortex mock | ✓ |
| 3 | Signal **WAIT** state (setup without trigger) | TradeTerminal | ✓ (engine change) |
| 4 | Per-rule **backtest** CLI + desk panel | TwilightCore panel | ✓ |
| 5 | **Scan profile** API + UI checkboxes | Strategy pick | ✓ |
| 6 | RSI/MACD on `/charts/rule` | Chart mock | ✓ |
| 7 | SSE `/rules/stream` | Live feel | ✓ |
| 8 | Raise universe + snapshot cache | All crypto | ✓ (ops) |
| 9 | HL **ctx** ingest + 3 rules | tickdeck 9–24 | ✓ (data worker) |
| 10 | Order book widget | Bloomberg mock | ◐ (display only) |
| 11 | LLM rationale per fire | AI terminal | ◐ (overlay only, not grade) |
| 12 | WebSocket 1m ticks | TwilightCore | ✗ for rules (repaint); OK for watchlist price |

---

## 7. What to add from *your* strategies

Each new strat you share becomes:

1. `rule_engine/rules/<name>.py` implementing `RuleStrategy`.
2. YAML params under `configs/rule_engine_v1.yaml`.
3. Catalogue strings (what / why / when / exit).
4. One pytest fixture + optional Vision backtest lockbox file.
5. Automatic appearance in Terminal picker + feed + (optional) notify.

**No Pine change** unless you explicitly want TV parity for that rule family.

Templates already cover:

- HTF bias + execution TF (`ema5_trend_pullback` pattern).
- Session VWAP reclaim/reject.
- EMA stack + pullback (4h swing-style, not TEMA).

---

## 8. Architecture snapshot (target end state)

```text
                    ┌──────────────── Terminal (Vercel) ────────────────┐
                    │ Cards │ Chart (LWC) │ Catalogue │ Profile picker   │
                    └─────────────────────────┬─────────────────────────┘
                                              │ REST / SSE
┌─────────────────────────────────────────────▼─────────────────────────┐
│ Render FastAPI                                                         │
│  Scheduler: TEMA │ Rules │ Levier │ LongVol │ Radar │ Flow (cached)    │
│  rule_fires + rule_outcomes │ signals │ paper │ journal                 │
└─────────────────────────────────────────────┬─────────────────────────┘
                                              │
              OKX/Binance REST (perps)        │ optional HL ingest worker
```

---

## 9. Risks if we chase mocks too literally

| Risk | Mitigation |
|------|------------|
| Repaint / lookahead | Keep **evaluate** on last closed bar only; WAIT = separate pre-trigger state |
| Rate limits at 200+ symbols | Snapshots + stagger TFs; cap concurrent kline fetches |
| Fake AI edge | Never show confidence % without backtest/OOS label |
| Scope merge with TEMA | Keep `strategy` prefix `RULE-` vs `QMIE-*` |
| Vercel as scanner host | Forbidden — document in onboarding |

---

## 10. Suggested decision (for operator)

**Accomplish next:** Milestone 1 (outcomes + card UI + per-rule backtest) — maximizes tickdeck **trust** and matches your screenshots **without** a rewrite.

**Defer:** Full TwilightCore clone (WS ticks, order book, Claude entries).

**Parallel:** Finish `long_vol` gates if you want a 6th rule from existing code.

---

## Related docs

- `docs/tickdeck-terminal-rebuild.md` — phase list
- `docs/rule-engine.md` — adding rules
- `docs/spaceman-module-plan.md` — flow screeners + snapshots
- `docs/streaming-data-sources.md` — HL vs OKX vs Binance