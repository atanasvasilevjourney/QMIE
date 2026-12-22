# Next-gen Iskrel Crypto (signal-only)

**Merged:** PR #51 (HL research plan), #59 (screens/chart/channel), master platform #58, rule terminal #52.

## One application, two hosts

| Piece | URL |
|-------|-----|
| Desk SPA | [qmie.vercel.app](https://qmie.vercel.app) |
| Scanner API | [qmie.onrender.com](https://qmie.onrender.com) |

## Command tab (mission control)

- **API:** `GET /platform/hub` — lane counts, radar breadth, rule-feed + alert previews.
- **Desk:** **Command** nav — cards jump to Terminal, Ops, Screens, Flow.
- **Default home** after persona pick: **Command** (not Flow-only).

## Fancy features already on master

| Feature | Where |
|---------|--------|
| Rule terminal + SSE feed + graduation | **Terminal** tab, `python/rule_engine/` |
| lightweight-charts EMA20/50 + levels | `RuleTerminalChart`, `/charts/rule` |
| TEMA + Radar + Channel + Levier | **Ops** |
| Vol channel on combo screens | **Screens** → Vol channel |
| Derivatives flow + bar screeners | **Flow** |
| 8-agent briefing | **Agents** |
| Paper forward-test | `PAPER_ENABLED`, Journal |
| Unified backtest CLI | `python -m backtest.platform` |

## Still not in scope (unless product changes)

- Broker / Hyperliquid order API
- Full TradingView-class indicator UI on **Charts** tab (use **Terminal** or TV links)
- Postgres / multi-tenant auth

## Next phases

See `docs/tickdeck-hl-research-plan.md`, `tasks/terminal-app-todo.md` Phase 3 (HL read-only ingest, HL-native rules).