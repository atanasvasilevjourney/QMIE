"""Typed config for channel strategies (YAML baseline)."""
from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field


class FeaturesConfig(BaseModel):
    donchian_len: int = 20
    ema_len: int = 50
    atr_len: int = 14
    adx_len: int = 14


class BreakoutConfig(BaseModel):
    ma_filter: bool = True
    cross_only: bool = True
    require_compression: bool = False
    max_width_atr: float = 4.0


class MeanReversionConfig(BaseModel):
    stretch_atr: float = 2.0


class GatesConfig(BaseModel):
    min_atr_pct: float = 0.15
    max_atr_pct: float = 6.0
    min_adx: float = 0.0


class RiskConfig(BaseModel):
    stop_atr_mult: float = 1.5
    tp_atr_mult: float = 2.0


class ChannelConfig(BaseModel):
    features: FeaturesConfig = Field(default_factory=FeaturesConfig)
    breakout: BreakoutConfig = Field(default_factory=BreakoutConfig)
    mean_reversion: MeanReversionConfig = Field(default_factory=MeanReversionConfig)
    gates: GatesConfig = Field(default_factory=GatesConfig)
    risk: RiskConfig = Field(default_factory=RiskConfig)

    @property
    def min_bars(self) -> int:
        f = self.features
        return max(f.donchian_len, f.ema_len, f.atr_len, f.adx_len) + 5


def load_channel_config(path: Path) -> ChannelConfig:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return ChannelConfig.model_validate(data or {})