# AGENTS.md

Project conventions for humans and cloud agents. Core product notes live in `CLAUDE.md` and `docs/`.

## Cursor Cloud specific instructions

### Services

| Service | How to run | Notes |
|---|---|---|
| QMIE API | `cd python && /workspace/.venv/bin/uvicorn main:app --host 0.0.0.0 --port 8080` | Health: `GET /health`. SQLite under `python/data/` (gitignored). |
| Iskrel Crypto desk UI | `cd web && npm run dev` | Vite on `:5173`. Proxies `/qmie` → `http://127.0.0.1:8080`. |

Do not put service startup in the environment update script — start them in the session (tmux is fine).

### Lint / test / build

- Python: `cd python && /workspace/.venv/bin/pytest -v` (see `CLAUDE.md`). Coverage optional.
- Desk UI: `cd web && npm run lint`, `npm run test`, and `npm run build`. Theme: Light/Dark toggle (`localStorage` key `qmie-desk-theme`). Type and color tokens live in `web/DESIGN.md`. Orbis WebGL stays dark; chrome/panels follow the theme.
- Standard Docker path remains `docker/` + root README.
- Multi-agent briefing: `GET /agents/briefing` or `cd python && python -m improve.agents` (read-only; GO/WATCH/SKIP is not an order).
- Analysis overlay: `GET /agents/analysis/{id}` (on-demand Take + ATR levels). Empty `OPENAI_API_KEY` uses the template. Briefing must not call OpenAI.
- Hedge-fund DAG analog: `GET /agents/desk` (start→data→strategy→risk→portfolio). `quantity` is always 0. Not LangGraph. Not a broker.

### Cloud gotchas

- **Exchange REST geo-blocks:** Binance Futures (`fapi`) and Bybit public endpoints often return 451/403 from this VM. `SCAN_DATA_SOURCE=okx` (OKX USDT-margined swaps) is reachable here — session env only unless the operator confirms `.env`. With `SCAN_DATA_SOURCE=binance`, an HTTP 418 IP ban fail-fasts (no 300s pace sleep) and crypto klines/funding fall back to OKX. TradFi still needs Binance. Historical Vision (`data.binance.vision`) still works for backtests. Yahoo/Kraken/CoinGecko last prices are **not** the scanner. Do not treat empty `/radar` as a UI bug when health is `ok`.
- **Strategy backtests (YAML):** `strategy/tema-crypto-standard.yaml` (10 crypto perps) and `strategy/tema-tradfi.yaml` (BTC + TradFi). Prefetch: `python -m backtest.fetch_data --spec strategy/tema-crypto-standard.yaml`. Run: `python -m backtest.strategy_run --spec strategy/tema-tradfi.yaml`. Vision + `BACKTEST_FAPI_BASE` REST merge. Docs: `docs/backtest-crypto-standard.md`, `docs/tradfi-backtest-baseline.md`.
- **Binance TradFi universe:** With `SCAN_DATA_SOURCE=binance`, the scanner merges USDT TradFi perps (tokenized stocks, index ETFs, metals, FX) from `exchangeInfo` when reachable; `SCAN_BINANCE_TRADFI_CATEGORIES` overrides categories (default when unset: `stocks,indices,metals,forex`; `none` disables). USDC-settled FX (e.g. `EURUSDUSDC`) is out of scope. `GET /universe` lists `binance_tradfi_categories` when active. OKX cannot serve these symbols.
- **Desk `Sync: Failed to fetch` / `desk API unreachable`:** the browser never reached FastAPI. Open `http://127.0.0.1:5173` (Vite `/qmie` → `:8080`). The UI now also retries `http://127.0.0.1:8080` (CORS). Empty radar / Binance 451 is a **different** problem — see `docs/streaming-data-sources.md`. Do **not** add Hyperliquid trading APIs. A Vercel `404: NOT_FOUND` with status Ready is an empty static deploy of the monorepo root — not a scanner host. See `docs/deployment.md` (Vercel = desk UI only).
- **Secrets:** Discord/Telegram webhooks and `WEBHOOK_SECRET` are optional for desk UI + journal. HMAC webhook posts need a matching secret from `python/.env`.
- **Desk tabs:** **COMMAND** is the mission hub (`GET /platform/hub`). Landing is **ORBIT** (Orbis Universe 3D). **OPS** holds Trend Radar plus separate tables for TEMA scanner vs daily breakout (long **and** short) vs **EXIT** (paper close + PnL). **SCREENS** is the combo review list (`GET /screens`: unique symbols from 4h A/A+, daily breakout, radar coils, ranked book). **Terminal** (`rules` tab) is the tickdeck-style rule scanner (`GET /rules/screener`, `/rules/feed`, `/charts/rule`, catalogue) — TEMA-independent; `RULE_ENGINE_LIVE_SCAN` default true on API host. Space next, Shift+Space flags a local focus list (not a fill). **CHARTS** is SVG equity + closed-bar price with entry/exit/SL/TP marks (no JS chart library; `/charts/book` and `/charts/price` load only while CHARTS or SCREENS is open). **GUIDE** is the trading-guide module. **FLOW** has two sub-tabs: **Derivatives flow** (`GET /api/flow?symbol=BTC|ETH|SOL`) and **Screener** (`GET /flow/screener`, bar-close OI/CVD cache). **Backtest:** `python -m backtest.platform` dispatches TEMA, channel, and rule walk-forwards (Vision klines). Do not put the 3D universe back on OPS. Row **DETAILS** expands stored alert/radar fields; it is not a historical HL replay (a 67–68k BTC higher-low only appears if that closed bar actually graded A/A+). Equities Deep View screening workflows map to existing QMIE views in `docs/deepview-screening-map.md` — do not port CAN SLIM, IPO screens, or a custom `W_*` filter DSL. KovaView skip gates (`too_late`, BTC-RED `buys_allowed`, cooldown) are **not** on the native checklist — they cut winners on the 4h A/A+ slice (`docs/kovaview-overlay-backtest.md`). Radar BTC color on the briefing card is display only. Do not Optuna per ticker or import SMA20 trails / ATR×2.5 as the paper exit (`docs/kovaview-equity-map.md`).
- **Paper book:** `PAPER_ENABLED` (default true) auto-fills a journal row for every ENTRY at `signal_price` (`PAPER_NOTIONAL_USDT` / price). Closed bars that touch SL (first) or TP write a `QMIE-Paper` EXIT with cash PnL. `POST /paper/sync` backfills. Never an order. Do not treat paper PnL as live edge until 30 closed *manual* fills.
- **Discord trade replies:** With `PAPER_NOTIFY_EXITS=true` (default), when paper marks **stop** or **take profit** on closed bars—or you **PATCH /journal/{id}** with an exit—the scanner **replies on the original entry embed** (`Target hit` / `Stopped out`, entry/exit/R/PnL). Requires `DISCORD_WEBHOOK_URL`; entry alerts must be sent with message-id capture (default for ENTRY).
- **Signal-only:** Never add broker/execution paths. Desk JOURNAL still accepts manual fills (live clicks). Paper rows are tagged `source=paper`.
- **Shadow MCP:** `.cursor/mcp.json` TradingView MCP is not the scanner; do not retune `W_*` from it (`docs/tradingview-mcp.md`).
- **Frozen OOS:** `docs/backtest-baseline.md` is the TMA 9/90/199 walk-forward. Re-run with `python -m backtest.run --start 2024-01-01 --split 2025-01-01 --min-adx 20 --min-atr-pct 0.4 --max-atr-pct 4.0` (Vision cache, not `fapi`). Do not retune `W_*` on that sample. One-knob proposal: `strategy/reviews/2026-08-17.md` (`SCAN_TIMEFRAMES=4h`, not applied). `strategy/reviews/2026-08-25.md` restates that hold — the review CLI's next catalog item is `sig_min_adx` 0→20 because `scan_timeframes` was already proposed; do not apply ADX until 4h is live and measured. Do **not** add `1d` to `SCAN_TIMEFRAMES` — daily A/A+ OOS loses (ungated E[R] −0.273; see `docs/kovaview-overlay-backtest.md`). Journal `success` on this desk is mostly paper/qa fills, not a 30-fill manual book.
