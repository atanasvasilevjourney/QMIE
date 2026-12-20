"""Backtest Keltner envelope mean reversion with 50% @ mid, 50% @ upper/lower."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

import pandas as pd

from channel.config import ChannelConfig, load_channel_config
from channel.features import build_feature_frame
from channel.signals import eval_envelope_reversion
from backtest.runner import MAX_LOOKAHEAD

logger = logging.getLogger(__name__)

WARMUP_EXTRA = 5
MID_SCALE = 0.5


@dataclass
class EnvelopeBacktestRow:
    symbol: str
    timeframe: str
    timestamp: pd.Timestamp
    side: str
    reason: str
    entry: float
    stop_loss: float
    tp_mid: float
    tp_runner: float
    atr_pct: float
    adx: float
    outcome: str
    bars_to_outcome: Optional[int]
    realized_r: Optional[float]
    mid_hit: bool
    runner_hit: bool


def _evaluate_scaled(
    df: pd.DataFrame,
    signal_idx: int,
    side: str,
    entry: float,
    stop: float,
    tp_mid: float,
    tp_runner: float,
    *,
    max_lookahead: int = MAX_LOOKAHEAD,
    mid_scale: float = MID_SCALE,
) -> tuple[str, Optional[int], Optional[float], bool, bool]:
    """50% at Keltner mid, remainder at opposite band. Same-bar SL+touch = LOSS."""
    risk = abs(entry - stop)
    if risk <= 0:
        return "OPEN", None, None, False, False

    scaled = False
    locked_r = 0.0
    mid_hit = False
    runner_hit = False

    for offset in range(1, max_lookahead + 1):
        i = signal_idx + offset
        if i >= len(df):
            break
        hi = float(df["high"].iloc[i])
        lo = float(df["low"].iloc[i])

        if side == "BUY":
            sl_hit = lo <= stop
            m_hit = hi >= tp_mid
            r_hit = hi >= tp_runner
        else:
            sl_hit = hi >= stop
            m_hit = lo <= tp_mid
            r_hit = lo <= tp_runner

        if not scaled:
            if sl_hit and m_hit:
                return "LOSS", offset, -1.0, False, False
            if sl_hit:
                return "LOSS", offset, -1.0, False, False
            if m_hit:
                scaled = True
                mid_hit = True
                r_mid = (tp_mid - entry) / risk if side == "BUY" else (entry - tp_mid) / risk
                locked_r = mid_scale * r_mid
                continue
        else:
            if sl_hit and r_hit:
                return "LOSS", offset, locked_r + mid_scale * (-1.0), True, False
            if sl_hit:
                return "LOSS", offset, locked_r + mid_scale * (-1.0), True, False
            if r_hit:
                runner_hit = True
                r_run = (tp_runner - entry) / risk if side == "BUY" else (entry - tp_runner) / risk
                total = locked_r + mid_scale * r_run
                tag = "WIN" if total > 0 else "LOSS"
                return tag, offset, total, True, True

    if scaled:
        return "OPEN", None, locked_r, mid_hit, runner_hit
    return "OPEN", None, None, mid_hit, runner_hit


def run_envelope_backtest(
    symbol: str,
    timeframe: str,
    df: pd.DataFrame,
    *,
    cfg: ChannelConfig | None = None,
    max_lookahead: int = MAX_LOOKAHEAD,
) -> list[EnvelopeBacktestRow]:
    cfg = cfg or ChannelConfig()
    tf = timeframe.lower()
    if len(df) < cfg.min_bars + WARMUP_EXTRA:
        return []

    feats = build_feature_frame(df, cfg)
    rows: list[EnvelopeBacktestRow] = []
    start = cfg.min_bars

    for i in range(start, len(feats)):
        setup = eval_envelope_reversion(symbol, tf, feats, i, cfg)
        if setup is None:
            continue
        side_s = setup.side.value
        entry = setup.signal_price
        sl = setup.stop_loss
        kc_mid = float(setup.features["kc_mid"])
        if side_s == "BUY":
            tp_mid = kc_mid
            tp_runner = float(setup.features["kc_upper"])
        else:
            tp_mid = kc_mid
            tp_runner = float(setup.features["kc_lower"])

        outcome, bars, realized, mid_hit, runner_hit = _evaluate_scaled(
            df,
            i,
            side_s,
            entry,
            sl,
            tp_mid,
            tp_runner,
            max_lookahead=max_lookahead,
        )

        rows.append(
            EnvelopeBacktestRow(
                symbol=symbol,
                timeframe=tf,
                timestamp=feats.index[i],
                side=side_s,
                reason=setup.reason,
                entry=entry,
                stop_loss=sl,
                tp_mid=tp_mid,
                tp_runner=tp_runner,
                atr_pct=float(feats.iloc[i].get("atr_pct") or 0),
                adx=float(setup.features.get("adx") or 0),
                outcome=outcome,
                bars_to_outcome=bars,
                realized_r=realized,
                mid_hit=mid_hit,
                runner_hit=runner_hit,
            )
        )
    return rows


def rows_to_dataframe(rows: list[EnvelopeBacktestRow]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame([r.__dict__ for r in rows])


def summarize(df: pd.DataFrame, label: str = "All") -> str:
    if df.empty:
        return f"{label}: no signals"
    closed = df[df["realized_r"].notna() & (df["outcome"] != "OPEN")]
    partial_open = df[df["outcome"] == "OPEN"]
    lines = [
        f"\n=== {label} ===",
        f"{label}: {len(df)} signals, {len(closed)} resolved, {len(partial_open)} open/partial",
    ]
    if closed.empty:
        return "\n".join(lines)

    exp = closed["realized_r"].mean()
    wins = closed[closed["realized_r"] > 0]
    losses = closed[closed["realized_r"] <= 0]
    wr = len(wins) / len(closed)
    gross_w = wins["realized_r"].sum()
    gross_l = abs(losses["realized_r"].sum())
    pf = gross_w / gross_l if gross_l else float("inf")
    mid_rate = df["mid_hit"].mean()
    run_rate = df["runner_hit"].mean()
    lines.append(
        f"  E[R]={exp:+.3f} win%={100*wr:.1f} PF={pf:.2f} "
        f"mid_hit%={100*mid_rate:.1f} runner_hit%={100*run_rate:.1f}"
    )
    for tf, g in df.groupby("timeframe"):
        c = g[g["realized_r"].notna() & (g["outcome"] != "OPEN")]
        if c.empty:
            continue
        lines.append(
            f"  tf={tf}: n={len(g)} E[R]={c['realized_r'].mean():+.3f} "
            f"win%={100*(c['realized_r'] > 0).mean():.1f}"
        )
    return "\n".join(lines)


def default_config() -> ChannelConfig:
    from pathlib import Path

    p = Path(__file__).resolve().parents[1] / "configs" / "channel_v1.yaml"
    return load_channel_config(p) if p.exists() else ChannelConfig()