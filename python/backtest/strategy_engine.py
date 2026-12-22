"""Execute a :class:`~backtest.strategy_spec.StrategySpec` walk-forward."""
from __future__ import annotations

import logging
from datetime import date

import pandas as pd

from .data_loader import load_klines_merged
from .runner import run_backtest, results_to_dataframe
from .strategy_spec import StrategySpec

logger = logging.getLogger(__name__)

_HTF_MAP = {"1m": "5m", "3m": "15m", "5m": "15m", "15m": "1h", "1h": "4h", "4h": "1D", "1d": "1W"}
_WARMUP_MIN = 350


def apply_gates(df: pd.DataFrame, gates: dict[str, float]) -> pd.DataFrame:
    out = df
    min_atr = gates.get("min_atr_pct", 0)
    max_atr = gates.get("max_atr_pct", 99)
    if min_atr > 0 or max_atr < 99:
        out = out[(out["atr_pct"] >= min_atr) & (out["atr_pct"] <= max_atr)].copy()
    min_adx = gates.get("min_adx", 0)
    if min_adx > 0 and "adx_value" in out.columns:
        out = out[out["adx_value"] >= min_adx].copy()
    return out


def fetch_strategy_data(
    spec: StrategySpec,
    end: date,
    *,
    min_bars: int = _WARMUP_MIN,
) -> dict[str, int]:
    """Download/cache klines for every symbol×TF. Returns bar counts."""
    counts: dict[str, int] = {}
    for sw in spec.symbol_windows:
        for tf in spec.timeframes:
            key = f"{sw.symbol}/{tf}"
            df = load_klines_merged(sw.symbol, tf, sw.start, end, min_bars=min_bars)
            counts[key] = len(df)
            logger.info("Data %s: %d bars (%s → %s)", key, len(df), sw.start, end)
    return counts


def run_strategy_spec(
    spec: StrategySpec,
    end: date,
    *,
    min_bars: int = _WARMUP_MIN,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, int]]:
    """Run backtest. Returns (raw_signals, gated_signals, bar_counts)."""
    all_results = []
    bar_counts: dict[str, int] = {}
    for sw in spec.symbol_windows:
        for tf in spec.timeframes:
            key = f"{sw.symbol}/{tf}"
            htf_rule = _HTF_MAP.get(tf.lower(), "1D")
            df = load_klines_merged(sw.symbol, tf, sw.start, end, min_bars=min_bars)
            bar_counts[key] = len(df)
            if len(df) < min_bars:
                logger.warning("Skip %s: only %d bars", key, len(df))
                continue
            all_results.extend(run_backtest(sw.symbol, tf, df, htf_rule=htf_rule))

    raw = results_to_dataframe(all_results)
    gated = apply_gates(raw, spec.gates)
    return raw, gated, bar_counts