"""Walk-forward uses the same evaluate() path as live scans."""
from __future__ import annotations

import pandas as pd

from rule_engine.models import RuleSignal, RuleStage
from rule_engine.protocol import RuleStrategy
from rule_engine.walkforward import walk_rule


class _OnceLong(RuleStrategy):
    rule_id = "once_long"
    name = "test"
    timeframes = ("4h",)

    def catalog(self) -> dict[str, str]:
        return {"what": "t", "why": "t", "when": "t", "exit": "t"}

    def evaluate(self, df, *, symbol, timeframe, params, min_bars, htf_df=None):
        if len(df) != min_bars + 1:
            return None
        px = float(df["close"].iloc[-1])
        return RuleSignal(
            rule_id=self.rule_id,
            symbol=symbol,
            timeframe=timeframe,
            side="BUY",
            stage=RuleStage.TRIGGERED,
            bar_close_ts=1,
            signal_price=px,
            stop_loss=px - 1.0,
            take_profit=px + 2.0,
        )


def test_walk_rule_hits_take_profit():
    idx = pd.date_range("2024-01-01", periods=12, freq="4h", tz="UTC")
    close = [100.0] * 12
    close[6] = 103.0
    df = pd.DataFrame({
        "open": close,
        "high": [c + 0.2 for c in close],
        "low": [c - 0.2 for c in close],
        "close": close,
        "volume": [10.0] * 12,
    }, index=idx)
    df.loc[idx[6], "high"] = 104.0
    report = walk_rule(df, _OnceLong(), symbol="BTCUSDT", timeframe="4h", min_bars=5)
    assert report["wins"] == 1
    assert report["expectancy_r"] is not None
    assert report["places_orders"] is False
