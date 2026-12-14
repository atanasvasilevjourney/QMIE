from __future__ import annotations

from typing import Any

import pandas as pd

from rule_engine.features import bar_close_ms, closed_bar_index, session_vwap
from rule_engine.models import RuleSignal, RuleStage
from rule_engine.protocol import RuleStrategy
from scanner.indicators import adx, atr, ema


class TrendPullbackRule(RuleStrategy):
    rule_id = "trend_pullback"
    name = "Trend pullback resume"
    timeframes = ("4h", "1h")

    def catalog(self) -> dict[str, str]:
        return {
            "what": "Buy the dip in an established uptrend after a shallow pullback.",
            "why": "Pullback to fast EMA / VWAP in trend offers better R than chase entries.",
            "when": "Stack bullish; low tags EMA21 or VWAP within ATR depth; resume candle.",
            "exit": "Stop below pullback low; partial at 1R (target uses 2×ATR).",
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
        ep = int(params.get("ema_pullback", 21))
        min_adx = float(params.get("min_adx", 20.0))
        max_pb = float(params.get("max_pullback_atr", 1.5))

        e_fast = ema(df["close"], ef)
        e_mid = ema(df["close"], em)
        e_slow = ema(df["close"], es)
        e_pull = ema(df["close"], ep)
        if e_fast.iloc[i] <= e_mid.iloc[i] or e_mid.iloc[i] <= e_slow.iloc[i]:
            return None

        _, _, adx_s = adx(df, 14)
        if float(adx_s.iloc[i]) < min_adx:
            return None

        atr_s = atr(df, 14)
        atr_val = float(atr_s.iloc[i])
        vwap = session_vwap(df)
        low = float(df["low"].iloc[i])
        close = float(df["close"].iloc[i])
        open_ = float(df["open"].iloc[i])
        pull_ref = min(float(e_pull.iloc[i]), float(vwap.iloc[i]))
        if low > pull_ref + max_pb * atr_val:
            return None
        if close <= open_ or close <= e_pull.iloc[i]:
            return None

        swing_low = float(df["low"].iloc[max(0, i - 5) : i + 1].min())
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
                "adx": round(float(adx_s.iloc[i]), 2),
                "pullback_to": round(pull_ref, 8),
            },
        )