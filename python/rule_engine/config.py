from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


class ScanConfig(BaseModel):
    timeframes: list[str] = Field(default_factory=lambda: ["4h"])
    kline_limit: int = 220
    min_bars: int = 80


class UniverseConfig(BaseModel):
    max_symbols_per_pass: int = 48
    min_quote_vol_24h_usdt: float = 2_000_000.0


class RuleEngineConfig(BaseModel):
    version: int = 1
    name: str = "rule_engine_v1"
    scan: ScanConfig = Field(default_factory=ScanConfig)
    universe: UniverseConfig = Field(default_factory=UniverseConfig)
    rules_enabled: list[str] = Field(default_factory=list)
    params: dict[str, Any] = Field(default_factory=dict)


def load_rule_engine_config(path: Path | str) -> RuleEngineConfig:
    p = Path(path)
    raw = yaml.safe_load(p.read_text())
    return RuleEngineConfig.model_validate(raw)