"""Persist operator scan profile overrides (SQLite)."""
from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from db import Database
from rule_engine.config import RuleEngineConfig


class RuleProfilePatch(BaseModel):
    rules_enabled: list[str] | None = None
    timeframes: list[str] | None = None
    max_symbols_per_pass: int | None = Field(default=None, ge=1, le=300)


def merge_profile(base: RuleEngineConfig, override: dict[str, Any] | None) -> RuleEngineConfig:
    if not override:
        return base
    cfg = base.model_copy(deep=True)
    if override.get("rules_enabled") is not None:
        cfg.rules_enabled = list(override["rules_enabled"])
    if override.get("timeframes") is not None:
        cfg.scan.timeframes = [str(t).lower() for t in override["timeframes"]]
    if override.get("max_symbols_per_pass") is not None:
        cfg.universe.max_symbols_per_pass = int(override["max_symbols_per_pass"])
    return cfg


def profile_to_dict(cfg: RuleEngineConfig) -> dict[str, Any]:
    return {
        "rules_enabled": list(cfg.rules_enabled),
        "timeframes": list(cfg.scan.timeframes),
        "max_symbols_per_pass": cfg.universe.max_symbols_per_pass,
    }


async def load_merged_config(db: Database, yaml_cfg: RuleEngineConfig) -> RuleEngineConfig:
    override = await db.get_rule_scan_profile()
    return merge_profile(yaml_cfg, override)


async def save_patch(db: Database, cfg: RuleEngineConfig, patch: RuleProfilePatch) -> RuleEngineConfig:
    merged = merge_profile(cfg, patch.model_dump(exclude_none=True))
    await db.save_rule_scan_profile(profile_to_dict(merged))
    return merged