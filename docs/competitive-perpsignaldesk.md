# Competitive note — PerpSignal Desk

**URL:** [perpsignaldesk.com](https://perpsignaldesk.com/)  
**Operator:** Apex Intelligence Analytics LLC  
**Positioning:** “Order-flow terminal & signal desk” — crypto/metals/energy perps, freemium SaaS, heavy SEO + social (Facebook organic).

**QMIE plan context:** `docs/qmie-terminal-app-development-plan.md`

---

## 1. What they ship (product surface)

| Layer | PerpSignal Desk | Notes |
|-------|-----------------|-------|
| **Marketing home** | Live BTC chart + tape ticker without login; public intel **delayed ≥15m** | Funnel to signup |
| **Terminal** (`/terminal`) | Order book, depth, **liquidity heatmap**, footprints, **live liquidations** | ~2s refresh on prices |
| **Signals** | BULL / BEAR / **CHOP**; “long & short probability” | Plan-gated real-time |
| **Cipher (Platinum)** | BTC **next-15m** LONG / SHORT / **NO TRADE** + evidence grid (trend, momentum, order flow, liquidity, derivatives) + **voice** + invalidation | AI/narrative product, not open rules |
| **Paper** | $10k simulated balance, journal, history | Account required |
| **Markets** | **26** symbols (23 crypto + XAU/XAG/WTI) | Not full perp universe |
| **Extras** | Sentiment index, whale alerts, large trades, global futures flow, BTC nodes replay, news/newsletter | Content + retention |

**Pricing (scraped 2026-03):** Free ($0), Premium ~$30/mo, Platinum ~$45/mo (holiday promos advertised).

---

## 2. Overlap with QMIE Terminal + Flow

| Capability | PerpSignal | QMIE today | QMIE plan |
|------------|------------|------------|-----------|
| Live chart multi-TF | ✅ 1m–4h | Terminal: LWC + rule chart | Extend overlays |
| Order book / L2 | ✅ | ❌ | Phase 4 / OF-6 display-only |
| Liquidity heatmap | ✅ | ❌ | OF-6 depth snapshots |
| Footprint | ✅ (Premium) | ❌ | Out of scope v1 (tick) |
| Live liquidations | ✅ | Partial (`forceOrders` bins) | OF-5 Coinglass optional |
| OI + funding | ✅ | Flow screener | `flow_snapshots` |
| CVD / order flow | ✅ (Cipher cites CVD) | Bar Δ + CVD series API | Divergence alerts |
| NO TRADE state | ✅ (Cipher) | Rule WAIT (planned) | Phase 1 engine |
| Open rule catalogue | ❌ (black box + CHOP) | ✅ tickdeck-style | Keep differentiator |
| Forward win record | ❌ (probabilities) | Partial (fire count) | **Outcomes job** |
| Paper trading | ✅ SaaS wallet | ✅ `PAPER_*` journal | Tag `RULE-*` |
| Discord/Telegram | ✅ Platinum private | ✅ optional webhooks | Graduated rules only |
| Auth / billing | ✅ core business | ❌ (operator desk) | Optional later |
| Metals/energy | ✅ | ❌ (USDT crypto perps) | **Non-goal** unless product pivot |

---

## 3. What to learn (UX patterns)

1. **Three-move story** — “see markets · understand flow · act from one desk” maps to QMIE **Flow → Terminal → Journal**.
2. **Public live chart, gated signals** — QMIE can show **public** `GET /charts/rule` + delayed feed on marketing site later; operator desk stays full fidelity on Render.
3. **CHOP / NO TRADE** — Explicit non-trade states reduce over-trading; align with rule-engine **WAIT** + Cipher-style **invalidation** line on cards (deterministic text, not LLM).
4. **Evidence checklist** — Cipher’s 5-input grid ≈ our **catalogue + feature JSON** on detail rail (trend, CVD, OI, funding, liquidity) — **template from snapshot**, not “4/5 long” pseudo-odds.
5. **Per-symbol deep links** — They have `/coin/btc/liquidation-heatmap`, `/order-book`; QMIE equivalent: `/flow/orderflow/BTCUSDT` + desk symbol review.
6. **Compliance copy** — “Educational · not financial advice · simulated” — mirror on Terminal/Flow panels (already partial).

---

## 4. What not to copy (QMIE invariants)

| PerpSignal pattern | Why skip or defer |
|--------------------|-------------------|
| 15m **AI voice** forecasts (Cipher) | Conflicts with frozen rules + measured edge narrative |
| **Long/short probability** without published rule ledger | Use graduation + backtest/OOS labels only |
| **2s tick** signal refresh | Repaint risk; keep **closed-bar** for alerts |
| Sub-minute scalper engine in same product as TEMA 4h book | Separate lanes (already architecture) |
| 26-market metals/energy expansion | Scope creep vs USDT-perp scanner |
| Aggressive freemium + delay tricks | QMIE is operator tooling, not growth SaaS (unless you pivot) |

---

## 5. Suggested roadmap adjustments (optional epics)

Add to **Phase 2–3** if you want parity with their **terminal workstation** (not Cipher):

| Epic | Delivers PerpSignal-like… | QMIE implementation |
|------|---------------------------|---------------------|
| **PSD-1** | Live OB panel | REST depth poll + SVG ladder (symbol drill-down) |
| **PSD-2** | Liquidity heatmap on chart | Depth history → LWC histogram overlay |
| **PSD-3** | BULL/BEAR/CHOP badge | Rule meta: `bias` + `chop_score` from ADX/ATR template on flow+rule row |
| **PSD-4** | Evidence strip | Terminal detail rail (5 checks from snapshot) |
| **PSD-5** | Public marketing terminal | Static deploy of read-only chart + 15m-delayed feed (Vercel only) |

**Do not** prioritize PSD-5 until Phase 1 outcomes ship — credibility beats marketing terminal.

---

## 6. Positioning sentence (vs PerpSignal)

**PerpSignal:** commercial order-flow workstation + probabilistic Cipher calls + paper SaaS.  
**QMIE Terminal:** self-hosted **named rules**, **forward-recorded** performance, TEMA swing book, flow context — **signal-only**, no subscription black box.

Use PerpSignal as **UI/terminal feature checklist**; use **tickdeck** as **trust model**; use **QMIE** for **Pine-parity swing** and **operator control**.

---

## 7. References

- [How it works](https://perpsignaldesk.com/how-it-works)
- [Liquidation heatmap (SEO)](https://perpsignaldesk.com/liquidation-heatmap)
- [Cipher intelligence](https://perpsignaldesk.com/cipher-intelligence)
- [Features](https://perpsignaldesk.com/features)