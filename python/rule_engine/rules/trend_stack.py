from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from rule_engine.features import bar_close_ms, closed_bar_index, donchian_high
from rule_engine.models import RuleSignal, RuleStage
from rule_engine.protocol import RuleStrategy
from scanner.indicators import adx, atr, ema


class TrendStackRule(RuleStrategy):
    rule_id = "trend_stack"
    name = "Trend stack break"
    timeframes = ("4h", "1h")

    def catalog(self) -> dict[str, str]:
        return {
            "what": "Aligned EMA stack + Donchian high break (not TEMA 9/90/199).",
            "why": "Persistence trends often continue after range break with stack support.",
            "when": "Fast > mid > slow EMA, ADX ≥ threshold, close breaks prior Donchian high.",
            "exit": "ATR trail; research default 2×ATR target.",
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
        ef = int(params.get("ema_fast", 12))
        em = int(params.get("ema_mid", 26))
        es = int(params.get("ema_slow", 50))
        min_adx = float(params.get("min_adx", 22.0))
        don_len = int(params.get("donchian", 20))

        e_fast = ema(df["close"], ef)
        e_mid = ema(df["close"], em)
        e_slow = ema(df["close"], es)
        if e_fast.iloc[i] <= e_mid.iloc[i] or e_mid.iloc[i] <= e_slow.iloc[i]:
            return None

        _, _, adx_s = adx(df, 14)
        if float(adx_s.iloc[i]) < min_adx:
            return None

        close = float(df["close"].iloc[i])
        prior_high = donchian_high(df, don_len, i)
        if not np.isfinite(prior_high) or close <= prior_high:
            return None

        atr_s = atr(df, 14)
        atr_val = float(atr_s.iloc[i])
        stop = close - 2.0 * atr_val
        tp = close + 2.5 * atr_val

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
                "adx": round(float(adx_s.iloc[i]), 2),
                "donchian_break": round(prior_high, 8),
            },
        )