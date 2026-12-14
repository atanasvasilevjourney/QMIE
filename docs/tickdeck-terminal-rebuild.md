# Tickdeck-style terminal rebuild (QMIE desk)

**Full development plan:** `docs/qmie-terminal-app-development-plan.md` · **Tasks:** `tasks/terminal-app-todo.md`

Target: **[tickdeck.xyz/pravila](https://tickdeck.xyz/pravila)** — open rule catalogue, live forward record, strategy pick, full-market scan, chart + signal feed. **QMIE stays signal-only** (no HL order API).

## What tickdeck does (product model)

| Layer | Tickdeck | QMIE target |
|-------|----------|-------------|
| Catalogue | 25 rules × 4 questions (what/why/when/exit); no hidden thresholds | `GET /rules/catalog` + desk cards |
| Live credibility | 🆕 NEW (&lt;5 matches), 🧪 trial (&lt;10), then trust stats | `rule_fires` + `GET /rules/feed` (outcomes phase 2) |
| Scanner | All HL perps, closed-bar rules, 15m checks for some | `SymbolUniverse` top-N + rule engine bar-close passes |
| Terminal | Charts + live plan + wallet sign-in | Desk **Rules** tab → **Terminal** (chart + feed) |
| Alerts | Live readings pushed to user | Discord/Telegram via `RULE-{id}` TVSignal shape |

TEMA remains a **separate module** (Pine parity book). Tickdeck-like product = **rule engine + ledger + terminal UI**.

## Architecture (rebuild, not rewrite)

```
┌─────────────────────────────────────────────────────────────┐
│  Vercel desk (Terminal UI)                                   │
│  · Strategy picker (enabled rules from YAML + localStorage) │
│  · Universe: top 30–200 USDT perps                          │
│  · Chart: lightweight-charts + EMA/signal marks               │
│  · Live feed: SSE/poll GET /rules/feed                        │
└───────────────────────────┬─────────────────────────────────┘
                            │
┌───────────────────────────▼─────────────────────────────────┐
│  Render FastAPI + ScannerScheduler                             │
│  TEMA path (unchanged) │ RuleEngine bar-close (5m/1h/4h)      │
│         │              │ → evaluate → ledger → optional notify │
└───────────────────────────┬─────────────────────────────────────┘
                            │
                     SQLite rule_fires + signals
```

**Not on Vercel:** bar-close loop, SQLite, Discord. **Optional phase 2:** HL `metaAndAssetCtxs` worker for OI/funding rules (tickdeck 9–24).

## Phases

| Phase | Deliverable | Status |
|-------|-------------|--------|
| A | Rule engine + catalogue + on-demand screener | **Done** (PR #52) |
| B | `rule_fires` ledger + live feed + graduation badges | **This sprint** |
| C | Bar-close live scan + optional Discord for rules | **This sprint** |
| D | Embedded chart engine (`lightweight-charts`) + `/charts/rule` | **This sprint** |
| E | Operator scan profile (strategies + top-N) in UI | **This sprint** (localStorage) |
| F | Forward **outcomes** job (WIN/LOSS) → real tickdeck match counts | Next |
| G | HL-native rules (funding, OI, wallet consensus) | Next |
| H | SSE live stream `/rules/stream` | Next |

## Charting choice

- **Not** rebuilding TradingView.
- **Yes** `lightweight-charts` in desk for execution TF (5m/15m/1h) with EMA overlays and entry/SL/TP lines.
- Pine / TV deep link remains for TEMA and manual execution.

## “All crypto” universe

- Use `SCAN_AUTO_UNIVERSE_TOP_N` + `rule_engine` `max_symbols_per_pass` (default 48 → raise to 120 in YAML when API allows).
- Liquidity floor: `min_quote_vol_24h_usdt`.
- Low-cap alts: optional exclude via rule params (ema5 already allowlists majors).

## Alerts like tickdeck

- Idempotency: `rule_id|symbol|timeframe|bar_close_ts`.
- Strategy id: `RULE-{rule_id}` in Discord embed + catalogue link in copy.
- Notify only when `RULE_ENGINE_NOTIFY=true` (default false to avoid spam during rollout).