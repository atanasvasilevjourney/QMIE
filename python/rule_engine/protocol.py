from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

import pandas as pd

from rule_engine.models import RuleSignal


class RuleStrategy(ABC):
    """Pluggable rule. Never calls TEMA ``compute_signal``."""

    rule_id: str
    name: str
    timeframes: tuple[str, ...]
    htf_timeframe: str | None = None

    @abstractmethod
    def catalog(self) -> dict[str, str]:
        """Tickdeck-style: what / why / when / exit (human copy)."""

    @abstractmethod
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
        """Evaluate the last closed bar only."""