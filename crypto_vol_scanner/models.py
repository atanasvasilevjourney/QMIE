"""Validated signal and trade-plan schemas."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class VolRegime(str, Enum):
    LONG_VOL_REGIME = "LONG_VOL_REGIME"
    SHORT_VOL_REGIME = "SHORT_VOL_REGIME"
    NEUTRAL = "NEUTRAL"


class SignalType(str, Enum):
    LONG_VOL_LONG = "LONG_VOL_LONG"
    LONG_VOL_SHORT = "LONG_VOL_SHORT"
    SHORT_VOL_FADE_SHORT = "SHORT_VOL_FADE_SHORT"
    SHORT_VOL_FADE_LONG = "SHORT_VOL_FADE_LONG"


class TradePlan(BaseModel):
    direction: Literal["long", "short"]
    entry_price: float
    stop_loss: float
    take_profit_1: float
    take_profit_2: float | None = None
    trail_reference: float | None = None
    risk_per_share: float
    reward_r_multiple: float = 2.0
    position_size_units: float
    notional_usd: float
    risk_usd: float


class IndicatorSnapshot(BaseModel):
    close: float
    high: float
    low: float
    volume: float
    dc_upper: float
    dc_lower: float
    dc_mid: float
    dc_width_norm: float
    vwap: float
    vwap_upper_1: float
    vwap_lower_1: float
    vwap_upper_2: float
    vwap_lower_2: float
    vwap_zscore: float
    atr_14: float
    adx_14: float
    vol_ratio: float
    adr_used_pct: float
    rvol: float
    clv: float


class ScannerSignal(BaseModel):
    timestamp_utc: datetime
    symbol: str
    timeframe: str
    signal_type: SignalType
    regime: VolRegime
    indicators: IndicatorSnapshot
    correlated_market_warning: bool = False
    correlated_batch_rank: int | None = None
    trade: TradePlan
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("timestamp_utc")
    @classmethod
    def ensure_utc(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            return v.replace(tzinfo=timezone.utc)
        return v.astimezone(timezone.utc)