"""Load YAML strategy specs for TEMA walk-forward backtests."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass
class SymbolWindow:
    symbol: str
    start: date
    split: date
    group: str = "default"


@dataclass
class StrategySpec:
    source_path: Path
    name: str
    engine: str
    description: str
    timeframes: list[str]
    gates: dict[str, float]
    report_grades: list[str]
    parquet_name: str
    doc_path: Path
    symbol_windows: list[SymbolWindow] = field(default_factory=list)

    def start_for(self, symbol: str) -> date:
        sym = symbol.upper()
        for sw in self.symbol_windows:
            if sw.symbol == sym:
                return sw.start
        return self.symbol_windows[0].start

    def split_for(self, symbol: str) -> date:
        sym = symbol.upper()
        for sw in self.symbol_windows:
            if sw.symbol == sym:
                return sw.split
        return self.symbol_windows[0].split

    def symbols(self) -> list[str]:
        return list(dict.fromkeys(sw.symbol for sw in self.symbol_windows))


def _parse_date(v: Any) -> date:
    return date.fromisoformat(str(v))


def load_strategy_spec(path: str | Path) -> StrategySpec:
    p = Path(path)
    if not p.is_absolute():
        for candidate in (REPO_ROOT / p, Path.cwd() / p, REPO_ROOT / "strategy" / p.name):
            if candidate.exists():
                p = candidate
                break
        else:
            p = REPO_ROOT / p
    raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"invalid strategy spec: {p}")

    uni = raw.get("universe") or {}
    windows: list[SymbolWindow] = []
    utype = uni.get("type", "flat")
    default_w = (raw.get("windows") or {}).get("default") or {}

    if utype == "flat":
        syms = uni.get("symbols") or []
        start = _parse_date(default_w.get("start", "2024-01-01"))
        split = _parse_date(default_w.get("split", "2025-01-01"))
        for s in syms:
            windows.append(SymbolWindow(str(s).upper(), start, split, "default"))
    elif utype == "grouped":
        for grp in uni.get("groups") or []:
            gid = str(grp.get("id", "group"))
            start = _parse_date(grp.get("start", default_w.get("start", "2024-01-01")))
            split = _parse_date(grp.get("split", default_w.get("split", "2025-01-01")))
            for s in grp.get("symbols") or []:
                windows.append(SymbolWindow(str(s).upper(), start, split, gid))
    else:
        raise ValueError(f"unknown universe.type {utype!r}")

    if not windows:
        raise ValueError(f"no symbols in strategy spec {p}")

    outputs = raw.get("outputs") or {}
    doc = outputs.get("doc", "docs/backtest-strategy.md")
    parquet = outputs.get("parquet", "strategy_latest.parquet")

    return StrategySpec(
        source_path=p,
        name=str(raw.get("name", p.stem)),
        engine=str(raw.get("engine", "qmie-7component-tema")),
        description=str(raw.get("description", "")).strip(),
        timeframes=[str(t).lower() for t in (raw.get("timeframes") or ["4h"])],
        gates={
            "min_adx": float((raw.get("gates") or {}).get("min_adx", 0)),
            "min_atr_pct": float((raw.get("gates") or {}).get("min_atr_pct", 0)),
            "max_atr_pct": float((raw.get("gates") or {}).get("max_atr_pct", 99)),
        },
        report_grades=[str(g) for g in (raw.get("report_grades") or ["A+", "A"])],
        parquet_name=str(parquet),
        doc_path=REPO_ROOT / doc,
        symbol_windows=windows,
    )


def default_end() -> date:
    return date.today() - timedelta(days=1)