"""5m EMA trend pullback — 1h bias, 20/50 execution, RSI pullback zone."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from rule_engine.features import bar_close_ms, volume_median
from rule_engine.htf_bias import htf_long_bias, htf_short_bias
from rule_engine.models import RuleSignal, RuleStage
from rule_engine.patterns import (
    bearish_engulfing,
    bullish_engulfing,
    hammer,
    shooting_star,
    strong_close_above,
    strong_close_below,
)
from rule_engine.protocol import RuleStrategy
from scanner.indicators import ema, rsi


def _ema_sloping(series: pd.Series, i: int, *, bars: int, up: bool) -> bool:
    if i < bars:
        return False
    a = float(series.iloc[i])
    b = float(series.iloc[i - bars])
    return a > b if up else a < b


def _impulse_pullback_long(
    df: pd.DataFrame,
    i: int,
    e20: pd.Series,
    e50: pd.Series,
    params: dict[str, Any],
) -> bool:
    micro = int(params.get("micro_swing", 10))
    lookback = int(params.get("impulse_lookback", 24))
    pb_max = int(params.get("pullback_max_bars", 12))
    vol_mult = float(params.get("impulse_vol_mult", 1.2))
    pb_vol_ratio = float(params.get("pullback_vol_ratio", 0.7))

    start = max(micro + 1, i - lookback)
    vol_med = volume_median(df.iloc[: i + 1], int(params.get("vol_median_bars", 20)))
    if not np.isfinite(vol_med):
        return False

    impulse_idx = None
    for j in range(i - pb_max, start, -1):
        if j < micro:
            continue
        swing_hi = float(df["high"].iloc[j - micro : j].max())
        broke = float(df["high"].iloc[j]) > swing_hi
        vol_ok = float(df["volume"].iloc[j]) >= vol_mult * vol_med
        if broke and vol_ok:
            impulse_idx = j
            break
    if impulse_idx is None:
        return False

    pullback_ok = False
    impulse_vol = float(df["volume"].iloc[impulse_idx])
    for j in range(impulse_idx + 1, i + 1):
        lo = min(float(e20.iloc[j]), float(e50.iloc[j]))
        hi = max(float(e20.iloc[j]), float(e50.iloc[j]))
        in_zone = lo <= float(df["close"].iloc[j]) <= hi or (
            float(df["low"].iloc[j]) <= hi and float(df["high"].iloc[j]) >= lo
        )
        quiet = float(df["volume"].iloc[j]) <= impulse_vol * pb_vol_ratio
        if in_zone and quiet:
            pullback_ok = True
    return pullback_ok


class Ema5TrendPullbackRule(RuleStrategy):
    rule_id = "ema5_trend_pullback"
    name = "5m EMA trend pullback"
    timeframes = ("5m",)
    htf_timeframe = "1h"

    def catalog(self) -> dict[str, str]:
        return {
            "what": "5m continuation after impulse + quiet pullback in 20/50 EMA zone.",
            "why": "HTF trend filters chop; declining pullback volume flags healthy pause.",
            "when": "1h long: HH/HL above EMA200. 5m: separated sloping EMA20>50, RSI 40–50, trigger candle.",
            "exit": "SL below pullback low / 50 EMA; target 2R (scale 1.5R optional off-desk).",
        }

    def evaluate(
        self,
        df: pd.DataFrame,
        *,
        symbol: str,
        timeframe: str,
        params: dict[str, Any],
        min_bars: int,
        htf_df: pd.DataFrame | None = None,
    ) -> RuleSignal | None:
        allowed = params.get("allowed_symbols") or []
        if allowed:
            sym = symbol.upper().replace(".P", "")
            if sym not in {s.upper() for s in allowed}:
                return None

        if htf_df is None or len(htf_df) < 80:
            return None
        need = max(min_bars, int(params.get("min_bars", 120)))
        if len(df) < need:
            return None
        df = df.sort_index()
        i = len(df) - 1

        ef = int(params.get("ema_fast", 20))
        es = int(params.get("ema_slow", 50))
        ema_htf = int(params.get("ema_htf", 200))
        sep_pct = float(params.get("ema_sep_pct", 0.03))
        slope_bars = int(params.get("ema_slope_bars", 3))

        e20 = ema(df["close"], ef)
        e50 = ema(df["close"], es)
        rsi_s = rsi(df["close"], 14)
        close = float(df["close"].iloc[i])

        sep = (float(e20.iloc[i]) - float(e50.iloc[i])) / close if close else 0.0

        # ── Long path ───────────────────────────────────────────────────
        if htf_long_bias(htf_df, ema_len=ema_htf):
            if (
                float(e20.iloc[i]) > float(e50.iloc[i])
                and sep >= sep_pct
                and _ema_sloping(e20, i, bars=slope_bars, up=True)
                and _ema_sloping(e50, i, bars=slope_bars, up=True)
            ):
                rsi_val = float(rsi_s.iloc[i])
                rlo = float(params.get("rsi_low", 40))
                rhi = float(params.get("rsi_high", 52))
                if rlo <= rsi_val <= rhi and _impulse_pullback_long(df, i, e20, e50, params):
                    e20_lvl = float(e20.iloc[i])
                    trigger = (
                        bullish_engulfing(df, i)
                        or hammer(df, i)
                        or strong_close_above(df, i, e20_lvl)
                    )
                    if trigger:
                        swing_low = float(df["low"].iloc[max(0, i - 12) : i + 1].min())
                        stop = min(swing_low, float(e50.iloc[i]) * 0.998)
                        risk = close - stop
                        if risk <= 0:
                            return None
                        tp = close + 2.0 * risk
                        return RuleSignal(
                            rule_id=self.rule_id,
                            symbol=symbol,
                            timeframe=timeframe,
                            side="BUY",
                            stage=RuleStage.TRIGGERED,
                            bar_close_ts=bar_close_ms(df, i),
                            signal_price=close,
                            stop_loss=round(stop, 8),
                            take_profit=round(tp, 8),
                            features={
                                "rsi": round(rsi_val, 1),
                                "ema_sep_pct": round(sep * 100, 3),
                                "htf": self.htf_timeframe,
                                "trigger": "long_reversal",
                            },
                        )

        # ── Short path ──────────────────────────────────────────────────
        if htf_short_bias(htf_df, ema_len=ema_htf):
            if (
                float(e20.iloc[i]) < float(e50.iloc[i])
                and sep <= -sep_pct
                and _ema_sloping(e20, i, bars=slope_bars, up=False)
                and _ema_sloping(e50, i, bars=slope_bars, up=False)
            ):
                rsi_val = float(rsi_s.iloc[i])
                rlo = float(params.get("rsi_short_low", 48))
                rhi = float(params.get("rsi_short_high", 60))
                if rlo <= rsi_val <= rhi:
                    # Mirror impulse: break micro swing low with volume
                    if not _impulse_pullback_short(df, i, e20, e50, params):
                        return None
                    e20_lvl = float(e20.iloc[i])
                    trigger = (
                        bearish_engulfing(df, i)
                        or shooting_star(df, i)
                        or strong_close_below(df, i, e20_lvl)
                    )
                    if trigger:
                        swing_hi = float(df["high"].iloc[max(0, i - 12) : i + 1].max())
                        stop = max(swing_hi, float(e50.iloc[i]) * 1.002)
                        risk = stop - close
                        if risk <= 0:
                            return None
                        tp = close - 2.0 * risk
                        return RuleSignal(
                            rule_id=self.rule_id,
                            symbol=symbol,
                            timeframe=timeframe,
                            side="SELL",
                            stage=RuleStage.TRIGGERED,
                            bar_close_ts=bar_close_ms(df, i),
                            signal_price=close,
                            stop_loss=round(stop, 8),
                            take_profit=round(tp, 8),
                            features={
                                "rsi": round(rsi_val, 1),
                                "ema_sep_pct": round(sep * 100, 3),
                                "htf": self.htf_timeframe,
                                "trigger": "short_reversal",
                            },
                        )
        return None


def _impulse_pullback_short(
    df: pd.DataFrame,
    i: int,
    e20: pd.Series,
    e50: pd.Series,
    params: dict[str, Any],
) -> bool:
    micro = int(params.get("micro_swing", 10))
    lookback = int(params.get("impulse_lookback", 24))
    pb_max = int(params.get("pullback_max_bars", 12))
    vol_mult = float(params.get("impulse_vol_mult", 1.2))
    pb_vol_ratio = float(params.get("pullback_vol_ratio", 0.7))

    start = max(micro + 1, i - lookback)
    vol_med = volume_median(df.iloc[: i + 1], int(params.get("vol_median_bars", 20)))
    if not np.isfinite(vol_med):
        return False

    impulse_idx = None
    for j in range(i - pb_max, start, -1):
        if j < micro:
            continue
        swing_lo = float(df["low"].iloc[j - micro : j].min())
        broke = float(df["low"].iloc[j]) < swing_lo
        vol_ok = float(df["volume"].iloc[j]) >= vol_mult * vol_med
        if broke and vol_ok:
            impulse_idx = j
            break
    if impulse_idx is None:
        return False

    impulse_vol = float(df["volume"].iloc[impulse_idx])
    for j in range(impulse_idx + 1, i + 1):
        lo = min(float(e20.iloc[j]), float(e50.iloc[j]))
        hi = max(float(e20.iloc[j]), float(e50.iloc[j]))
        in_zone = lo <= float(df["close"].iloc[j]) <= hi or (
            float(df["low"].iloc[j]) <= hi and float(df["high"].iloc[j]) >= lo
        )
        quiet = float(df["volume"].iloc[j]) <= impulse_vol * pb_vol_ratio
        if in_zone and quiet:
            return True
    return False