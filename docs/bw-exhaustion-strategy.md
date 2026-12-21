# Exhaustion-zone book

Signal-only lane for the LTC 15m pair: a Donchian breakout long, then a
mean-reversion short off an RSI exhaustion high. It does not change the
TEMA score, `W_*`, or Pine `quant_visualizer.pine`, and it does not
place orders.

## What the charts were

On 20 Dec 2026 the LTCUSDT 15m short closed with stop 0.66 (1.504%) and
target 1.21 (2.758%). That ratio is 1.83. The stop sat on the exhaustion
high. The target sat on the exhaustion lows. The earlier long was the
Donchian 20 breakout (`DC 20` on the chart: 43.78 / 44.28 / 43.28) while
price was still above the 200 EMA.

The BW EXH study is the zone map, not the order. RMR Z-Score `20 / 1.5`
is the extension filter on the fade. The `0.3` on that study is its own
z-score exit. This book exits at the opposing zone, or at 1.83R when no
opposing zone is far enough. ORB and gap-fill studies were on the chart
and are not part of this book.

## Rules (closed bar)

Zone engine, same facts as the episode study:

- RSI(14) at or above 70 starts a high episode. It tracks the highest
  high and the peak RSI, and ends when RSI closes back below 70. Lows
  use 30.
- The zone is the wick of the extreme bar, padded to 0.25 ATR and
  rejected above 3 ATR. ATR is the ATR at the end of the episode.
- Score, frozen then: saturation depth (1, or 2 if RSI reached 80 / 20),
  climax volume, fade within 5 bars, episode-to-episode divergence,
  wick larger than 0.45 of the body. Grade S/A/B/C/D at 6/5/4/3.
- A zone breaks on a close through its far edge. It is held if it
  reaches 400 bars unbroken. A close inside is the first touch.

Setups:

| Setup | Rule |
| --- | --- |
| Breakout long | Close crosses above the prior 20-bar high, close above EMA200, and price is not already inside an exhaustion high. Stop is the broken high. Target is the next exhaustion high if it pays at least 1.2R, otherwise 1.83R. |
| Breakout short | Mirror, close below EMA200, not inside an exhaustion low. |
| MR short | First close inside an exhaustion high scored at least 3, z-score of close vs SMA(20) at least +1.5. Stop is the zone top. Target is the nearest exhaustion low, or 1.83R when none qualifies. |
| MR long | Mirror, z-score at or below −1.5. |

The 15m EMA200 trend filter used by the channel lane is not applied
here. It would block the short, and that short is the extended fade.

## Review of the zone study

The episode state machine only moves on a confirmed bar, so the zone
does not repaint its end. Touch and break both use the close. A wick
through the zone is not a signal.

The on-chart "held %" is not a backtest. `max_bars_back` is 500, a zone
dropped because the side is already full is deleted without a held or
broken count (that pushes the held rate up), and "held" means the zone
aged out, not that a fade paid. Depth contributes 1 or 2 whenever it is
enabled, so the score floor is 1 and the ceiling is 6. A doji body makes
the wick point easy to earn. Server code keeps those same formation
rules and does not publish the dashboard percentage as an edge.

## API

```bash
GET  /bw/candidates
POST /bw/once?tf=15m&notify=false
```

Alerts use `QMIE-BwBreakout-{tf}` and `QMIE-BwExhMR-{tf}`. Discord
route bucket: `bw_exh`. Desk OPS table: **Exhaustion book**.

```bash
BW_EXH_ENABLED=true
BW_EXH_NOTIFY=true
BW_EXH_TIMEFRAMES=15m,1h
```

OKX public klines cap at 300 bars, which still covers EMA200. Binance
can be raised with `BW_EXH_KLINE_LIMIT` up to the client cap.

Companion plot: `pine/bw_exhaustion_zones.pine`.
