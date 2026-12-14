# Orderflow & liquidation maps (crypto perps)

**Product home:** Desk **Flow** tab (Spaceman) + optional Terminal symbol context.  
**Never:** merge into TEMA `W_*`, mid-bar alerts, or broker paths.

---

## 1. What traders mean by these terms

| Term | Meaning on USDT perps | QMIE today | Target |
|------|----------------------|------------|--------|
| **Open interest (OI)** | Open contracts / positioning fuel | REST OI + Δ4h (Binance/Bybit; OKX level only) | Snapshot store + history sparkline |
| **Delta** | Aggressive buy vs sell **per bar** (or per trade in footprints) | Bar Δ: `2×takerBuy − volume` (Binance) or OHLC **proxy** | Same + optional tape Δ in **research** |
| **CVD** | Cumulative volume delta | Slope over last N bars + per-bar series in `GET /flow/orderflow/{symbol}` | Divergence vs price (Spaceman sprint 4) |
| **Liquidation map** | Where forced liquidations cluster in **price** (time×price heatmap) | **v1:** bins from Binance `forceOrders` + **model_v0** bands | Richer model or licensed feed (below) |
| **Liquidity / orderbook heatmap** | L2 depth stacked on chart (Coinglass “Liquidity Heatmap”) | Not built | Phase 4 — depth snapshots, display-only |
| **GEX maps** | Gamma exposure vs strike (options) | N/A for perps | Do **not** import equities GEX; crypto uses **OI/liq** maps instead |

“**Gest**” in UI mockups usually means **heatmap gauges** (Coinglass / Hyblock / Tickdeck-style), not options GEX.

---

## 2. What QMIE already ships

- **Flow screeners** (`GET /flow/screener`): views `oi`, `cvd`, `vp`, `tpo`, `funding`, `combo`.
- **Fields:** `open_interest`, `oi_change_pct`, `bar_delta`, `cvd_slope`, `delta_source`, funding, POC/VAH/VAL.
- **Engine:** `python/scanner/flow_metrics.py` — closed bars only; taker delta when Binance klines include `takerBuyBase`.

See `docs/spaceman-module-plan.md` for snapshot scheduler and divergence alerts.

---

## 3. New API (v1)

| Endpoint | Purpose |
|----------|---------|
| `GET /flow/orderflow/{symbol}?timeframe=4h&limit=48` | Closed-bar **delta + CVD series**, OI/funding strip, **liquidation_map** bands |

**Liquidation map sources (priority):**

1. **Realized:** Binance USDT-M `GET /fapi/v1/forceOrders` → bucket by price (when venue reachable).
2. **Estimated:** `model_v0` — fraction of OI notional at `mark × (1 ± 1/leverage)` for 5×/10×/20×/50× (clearly labeled).
3. **Future:** Operator `COINGLASS_API_KEY` → optional proxy endpoint (no scraping; respect ToS).

OKX/Bybit: use **model_v0** + OI until venue-specific liq history is added.

---

## 4. How this differs from commercial “liq heatmaps”

| Vendor | What you get |
|--------|----------------|
| [CoinGlass API](https://docs.coinglass.com/reference/liquidation-aggregate-heatmap) | Model-1 aggregate heatmap, coin liq lists, L/S ratio |
| Hyblock / Tensorcharts | Similar positioning + liq models |
| Exchange WS `!forceOrder@arr` | Real-time **events**, not full book of resting liq |

QMIE v1 is **honest bar-close desk context**: realized recent force orders where available, otherwise a **simple OI/leverage model** — same *category* as model-1 maps, not a pixel-perfect Coinglass clone.

**L2 liquidity heatmaps** need periodic depth snapshots (`/fapi/v1/depth`) — Phase 4 in Spaceman plan; heavy on rate limits.

---

## 5. Desk UI plan

### Flow tab (near term)

- On symbol **Review**, load `flow/orderflow` and show:
  - SVG **CVD sparkline** + last bar delta.
  - Table of **top liquidation bands** (long vs short USD).
  - Badge: `realized` | `model_v0` | `unavailable`.
- Optional sub-view **Orderflow** in screener tabs (sort by `|cvd_slope|` — already `cvd` view).

### Terminal tab (later)

- Overlay nearest liq band on `RuleTerminalChart` as horizontal zones (read-only).
- Rule plugins (tickdeck-style): “liq cluster below + CVD reversal” — **after** forward outcomes exist.

---

## 6. Hyperliquid & multi-venue

Per `docs/streaming-data-sources.md`:

- HL **meta + asset ctx** (funding, OI) = good **overlay** from this VM.
- HL **≠** Binance Pine venue — show `data_source` on every row.
- HL liquidation events via public WS are a **separate ingest worker** (phase G), not scanner scoring.

---

## 7. Implementation phases

| Phase | Deliverable | TEMA impact |
|-------|-------------|-------------|
| **OF-1** (done in code) | `/flow/orderflow/{symbol}` + tests | None |
| **OF-2** | Flow Review UI: CVD + liq bands | None |
| **OF-3** | `flow_snapshots` stores OI/CVD series | None |
| **OF-4** | CVD–price divergence detector + alerts | Checklist WATCH only |
| **OF-5** | Optional Coinglass proxy (env key) | None |
| **OF-6** | Depth snapshot heatmap (research) | Display-only |

---

## 8. Data quality rules

- Always show **`delta_source`**: `taker` vs `proxy`.
- Liquidation map **`source`**: `binance_force_orders` | `model_v0` | `unavailable`.
- **No** mixing proxy CVD into rule graduation without backtest.
- Geo-block (451): OKX flow still works; liq map falls back to model or empty.

---

## 9. Related files

- `python/scanner/flow_orderflow.py`
- `python/scanner/flow_metrics.py`
- `docs/terminal-capabilities-research.md` (roadmap)
- `docs/spaceman-module-plan.md` (Spaceman phases)