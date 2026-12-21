"""Defaults for the exhaustion-zone book.

RSI episode levels match the BW EXH study on the LTC 15m charts
(RSI 14, 70/30, deep 80, fade 5, wick pad 0.25 ATR, height cap 3 ATR).
Donchian 20 and the 1.5 z-score are the breakout and RMR numbers printed
on that same chart. The 1.83 reward multiple is the filled short's
target distance divided by its stop distance (1.21 / 0.66).
"""
from __future__ import annotations

from pydantic import BaseModel


class BwConfig(BaseModel):
    rsi_len: int = 14
    ob_level: float = 70.0
    os_level: float = 30.0
    deep_level: float = 80.0
    fade_bars: int = 5
    min_thick_atr: float = 0.25
    max_zone_atr: float = 3.0
    zone_max_age: int = 400
    extreme_lookback: int = 400
    atr_len: int = 14
    volume_len: int = 20
    max_zones: int = 10
    min_score: int = 3
    use_depth: bool = True
    use_volume: bool = True
    use_fade: bool = True
    use_div: bool = True
    use_wick: bool = True
    donchian_len: int = 20
    ema_len: int = 200
    z_len: int = 20
    z_entry: float = 1.5
    min_rr: float = 1.2
    fallback_rr: float = 1.83
    max_breakout_atr: float = 2.0
    min_stop_atr: float = 0.25
    overhead_atr: float = 0.25

    @property
    def min_bars(self) -> int:
        return max(
            self.ema_len,
            self.rsi_len,
            self.atr_len,
            self.z_len,
            self.donchian_len,
            self.volume_len,
        ) + 5
