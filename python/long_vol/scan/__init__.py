"""Multi-timeframe volatility rank + setup labels (signal-only)."""

from .mtf_setups import SetupHit, detect_setups_on_closed_bar
from .vol_rank import VolRankRow, rank_by_atr_pct

__all__ = [
    "SetupHit",
    "VolRankRow",
    "detect_setups_on_closed_bar",
    "rank_by_atr_pct",
]