# Regime-Gated Donchian v2 [RGD]

Parallel **vol-channel** strategy (long and short). Does **not** change TEMA `W_*` or `quant_visualizer.pine`.

| Artifact | Path |
|----------|------|
| TradingView reference | `pine/regime_gated_donchian_v2.pine` |
| Closed-bar signal engine | `python/channel/rgd.py` |
| Channel modes env | `CHANNEL_MODES=…,rgd` (see `python/.env.example`) |
| Alerts | `QMIE-ChannelRGD-{tf}`, `setup_type=channel_rgd`, `reason=rgd_*` |

## Design (what it does)

1. **Adaptive Donchian** — breakout length 14 (calm vol) vs 34 (high vol) from ATR/Close percentrank.
2. **Efficiency ratio (ER)** — minimum path efficiency before entries.
3. **HTF liquidity tension** — smoothed position inside prior HTF range × ER; regime gate for long/short filters.
4. **Price–time correlation** — optional directional drift filter.
5. **Relative volume** — optional acceptance on breakouts.
6. **Adaptive defense** — acceptance-weighted Donchian trail for stops (Pine manages live; QMIE stamps **initial** stop / 2R target from entry bar).

QMIE is **signal-only**: no partial TP1, no risk-based sizing, no broker. Forward test via Journal / paper like other channel modes.

## Code review (Pine)

**Strengths**

- Clear regime stack (vol → channel width → ER → HTF tension → corr → vol).
- Breakout buffer in ATR reduces one-tick wicks.
- Pullback re-entries only when trend `state` is active and cooldown respected.
- Defense stop ratchets with structure instead of a fixed ATR stop only.

**Watch-outs**

1. **`request.security(…, lookahead = barmerge.lookahead_on)`** — even with `high[1]` / `low[1]`, prefer `lookahead_off` on HTF series in Pine for audit clarity. Python port uses **shifted HTF bars + ffill** (causal).
2. **`bar_index` correlation** — fine on one symbol; not comparable across tickers. Server uses the same definition for parity on a single series.
3. **Two `strategy.exit` calls** per side (`*-TP1` and `*-Trail`) — TradingView merges exits, but overlapping stop/limit pairs are easy to mis-tune; verify in Strategy Tester that size splits match intent.
4. **`default_qty_type=percent_of_equity` vs risk-based `qty`** — entries override with `qty=q`; defaults matter only if `rd <= 0`.
5. **`state` vs open position** — `state` can still read bullish while flat (pullback path); entries and alerts should use **trigger flags** (`longBrk` / `longPull`), not `state` alone.
6. **QMIE gap** — Pine runs full R-multiple trail + 50% at 2R; desk alerts use **single** SL/TP from entry (2R from initial stop). Trail behavior is **not** replayed in paper until a dedicated sim exists.

## Enable live (Render / Docker)

```bash
CHANNEL_ENABLED=true
CHANNEL_MODES=rgd          # or breakout,mean_reversion,rgd
CHANNEL_TIMEFRAMES=4h,1d   # typical; match your chart workflow
```

Backtest (channel harness):

```bash
cd python
python -m backtest.channel_run --modes rgd --symbols BTCUSDT ETHUSDT --tf 4h --start 2024-01-01
```

(Uses same SL/TP touch model as TEMA channel backtest — not Pine’s trailing partials.)

## Parity status

| Piece | Pine | Python `rgd.py` |
|-------|------|-----------------|
| Adaptive Donchian lengths | Yes | Yes |
| ER gate | Yes | Yes |
| HTF tension smoother | Yes | Yes (resampled HTF) |
| Corr / RVol filters | Yes | Yes |
| Breakout + pullback triggers | Yes | Yes |
| Partial TP / trail exits | Yes | **No** (alerts only) |

Regression tests: `python/tests/test_rgd_signals.py`.