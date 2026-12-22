from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from rule_engine.features import (
    bar_close_ms,
    closed_bar_index,
    session_vwap,
    volume_median,
)
from rule_engine.models import RuleSignal, RuleStage
from rule_engine.protocol import RuleStrategy
from scanner.indicators import adx, atr


class VwapLongRule(RuleStrategy):
    rule_id = "vwap_long"
    name = "Long VWAP reclaim"
    timeframes = ("4h", "1h")

    def catalog(self) -> dict[str, str]:
        return {
            "what": "Buyers reclaim session VWAP after holding below it.",
            "why": "Volume-weighted reclaim often marks control shift intraday.",
            "when": "Closed bar closes above UTC session VWAP after N closes below; volume > median.",
            "exit": "Stop below reclaim swing low or 1.5×ATR; target 2×ATR (research default).",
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
        if len(df) < min_bars:
            return None
        i = closed_bar_index(df)
        if i < 5:
            return None

        min_below = int(params.get("min_bars_below_vwap", 3))
        lookback = int(params.get("lookback_below", 12))
        vol_bars = int(params.get("vol_median_bars", 20))
        min_adx = float(params.get("min_adx", 12.0))

        vwap = session_vwap(df)
        close = float(df["close"].iloc[i])
        v = float(vwap.iloc[i])
        if not np.isfinite(v) or v <= 0:
            return None
        if close <= v:
            return None

        start = max(0, i - lookback)
        below_count = sum(
            1 for j in range(start, i) if float(df["close"].iloc[j]) < float(vwap.iloc[j])
        )
        if below_count < min_below:
            return None

        vol_med = volume_median(df.iloc[: i + 1], vol_bars)
        if not np.isfinite(vol_med) or float(df["volume"].iloc[i]) < vol_med:
            return None

        _, _, adx_s = adx(df, 14)
        adx_val = float(adx_s.iloc[i])
        if adx_val < min_adx:
            return None

        atr_s = atr(df, 14)
        atr_val = float(atr_s.iloc[i])
        swing_low = float(df["low"].iloc[max(0, i - lookback) : i + 1].min())
        stop = min(swing_low, close - 1.5 * atr_val)
        tp = close + 2.0 * atr_val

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
                "vwap": round(v, 8),
                "dist_pct": round((close / v - 1) * 100, 3),
                "adx": round(adx_val, 2),
                "vol_ratio": round(float(df["volume"].iloc[i]) / vol_med, 3),
            },
        )