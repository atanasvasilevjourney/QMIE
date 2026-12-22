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


class VwapShortRule(RuleStrategy):
    rule_id = "vwap_short"
    name = "Short VWAP rejection"
    timeframes = ("4h", "1h")

    def catalog(self) -> dict[str, str]:
        return {
            "what": "Failed reclaim — wick above session VWAP, close back below.",
            "why": "Supply at VWAP rejects aggressive buyers in weak tape.",
            "when": "Closed bar high > VWAP and close < VWAP; volume > median; ADX floor.",
            "exit": "Stop above rejection high or 1.5×ATR; target 2×ATR below.",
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
        vwap = session_vwap(df)
        high = float(df["high"].iloc[i])
        close = float(df["close"].iloc[i])
        v = float(vwap.iloc[i])
        if not np.isfinite(v) or v <= 0:
            return None
        if high <= v or close >= v:
            return None

        vol_bars = int(params.get("vol_median_bars", 20))
        min_adx = float(params.get("min_adx", 12.0))
        vol_med = volume_median(df.iloc[: i + 1], vol_bars)
        if not np.isfinite(vol_med) or float(df["volume"].iloc[i]) < vol_med:
            return None

        _, _, adx_s = adx(df, 14)
        adx_val = float(adx_s.iloc[i])
        if adx_val < min_adx:
            return None

        atr_s = atr(df, 14)
        atr_val = float(atr_s.iloc[i])
        stop = max(high, close + 1.5 * atr_val)
        tp = close - 2.0 * atr_val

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
                "vwap": round(v, 8),
                "dist_pct": round((close / v - 1) * 100, 3),
                "adx": round(adx_val, 2),
            },
        )