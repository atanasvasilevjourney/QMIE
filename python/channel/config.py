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


class RgdConfig(BaseModel):
    """Defaults mirror pine/regime_gated_donchian_v2.pine inputs."""

    brk_fast: int = 14
    brk_slow: int = 34
    atr_len: int = 14
    rank_len: int = 100
    rank_cut: float = 50.0
    er_len: int = 10
    er_min: float = 0.30
    brk_buf: float = 0.10
    use_tension: bool = True
    htf: str = ""  # empty = auto from chart TF
    build_len: int = 6
    rel_len: int = 20
    max_tension: float = 8.25
    ten_th: float = 0.20
    use_corr: bool = True
    corr_len: int = 30
    corr_min: float = 0.25
    use_vol: bool = True
    vol_min: float = 1.0
    def_fast: int = 8
    def_slow: int = 21
    acc_len: int = 6
    max_depth: float = 0.70
    use_pull: bool = True
    cooldown: int = 5
    max_stop_atr: float = 2.5
    min_stop_atr: float = 0.5
    tp1_r: float = 2.0

    @property
    def warmup_bars(self) -> int:
        return max(self.brk_slow, self.rank_len, self.corr_len, self.def_slow, self.er_len) + 10


class ChannelConfig(BaseModel):
    features: FeaturesConfig = Field(default_factory=FeaturesConfig)
    breakout: BreakoutConfig = Field(default_factory=BreakoutConfig)
    mean_reversion: MeanReversionConfig = Field(default_factory=MeanReversionConfig)
    gates: GatesConfig = Field(default_factory=GatesConfig)
    risk: RiskConfig = Field(default_factory=RiskConfig)
    rgd: RgdConfig = Field(default_factory=RgdConfig)

    @property
    def min_bars(self) -> int:
        f = self.features
        return max(f.donchian_len, f.ema_len, f.atr_len, f.adx_len) + 5

    def min_bars_for_modes(self, modes: tuple[str, ...] | list[str]) -> int:
        base = self.min_bars
        if "rgd" in modes:
            return max(base, self.rgd.warmup_bars)
        return base


def load_channel_config(path: Path) -> ChannelConfig:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return ChannelConfig.model_validate(data or {})