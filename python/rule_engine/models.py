from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal, Optional


class RuleStage(str, Enum):
    TRIGGERED = "triggered"
    WATCH = "watch"
    INVALIDATED = "invalidated"


Side = Literal["BUY", "SELL"]


@dataclass
class RuleSignal:
    """One rule evaluation on a symbol at a closed bar."""

    rule_id: str
    symbol: str
    timeframe: str
    side: Side
    stage: RuleStage
    bar_close_ts: int  # ms UTC
    signal_price: float
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    features: dict[str, Any] = field(default_factory=dict)

    def as_row(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "side": self.side,
            "stage": self.stage.value,
            "bar_close_ts": self.bar_close_ts,
            "signal_price": self.signal_price,
            "stop_loss": self.stop_loss,
            "take_profit": self.take_profit,
            "features": self.features,
            "places_orders": False,
        }