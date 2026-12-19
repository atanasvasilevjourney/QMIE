"""Walk-forward backtest for channel strategies (breakout + mean reversion)."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

import pandas as pd

from channel.config import ChannelConfig, load_channel_config
from channel.features import build_feature_frame
from channel.signals import ChannelMode, ChannelSetup, pick_setup
from models import Side

from .runner import MAX_LOOKAHEAD, _evaluate_outcome

logger = logging.getLogger(__name__)

WARMUP_EXTRA = 5


@dataclass
class ChannelBacktestRow:
    symbol: str
    timeframe: str
    timestamp: pd.Timestamp
    mode: str
    side: str
    reason: str
    entry: float
    stop_loss: float
    take_profit: float
    atr_pct: float
    adx: float
    dist_atr: float
    outcome: str
    bars_to_outcome: Optional[int]
    realized_r: Optional[float]
    mae_r: Optional[float]
    mfe_r: Optional[float]
    rr_ratio: float


def run_channel_backtest(
    symbol: str,
    timeframe: str,
    df: pd.DataFrame,
    *,
    cfg: ChannelConfig | None = None,
    modes: tuple[ChannelMode, ...] = ("breakout", "mean_reversion"),
    max_lookahead: int = MAX_LOOKAHEAD,
) -> list[ChannelBacktestRow]:
    """Evaluate channel rules on every closed bar after warmup."""
    cfg = cfg or ChannelConfig()
    tf = timeframe.lower()
    warmup = cfg.min_bars_for_modes(modes) + WARMUP_EXTRA
    if len(df) < warmup:
        return []

    feats = build_feature_frame(df, cfg)
    rgd_feats = None
    if "rgd" in modes:
        from channel.rgd import build_rgd_frame

        rgd_feats = build_rgd_frame(df, tf, cfg.rgd)
    rows: list[ChannelBacktestRow] = []
    start = cfg.min_bars_for_modes(modes)

    for i in range(start, len(feats)):
        setup: ChannelSetup | None = pick_setup(symbol, tf, feats, i, cfg, modes, rgd_feats=rgd_feats)
        if setup is None:
            continue
        side_s = setup.side.value
        entry = setup.signal_price
        sl = setup.stop_loss
        tp = setup.take_profit
        risk = abs(entry - sl)
        if risk <= 0:
            continue
        rr = abs(tp - entry) / risk

        outcome, bars, mae, mfe = _evaluate_outcome(
            df,
            i,
            side_s,
            entry,
            tp,
            sl,
            max_lookahead=max_lookahead,
        )
        if outcome == "WIN":
            realized = rr
        elif outcome == "LOSS":
            realized = -1.0
        else:
            realized = None

        f = setup.features
        rows.append(
            ChannelBacktestRow(
                symbol=symbol,
                timeframe=tf,
                timestamp=feats.index[i],
                mode=setup.mode,
                side=side_s,
                reason=setup.reason,
                entry=entry,
                stop_loss=sl,
                take_profit=tp,
                atr_pct=float(feats.iloc[i].get("atr_pct") or 0),
                adx=float(f.get("adx") or feats.iloc[i].get("adx") or 0),
                dist_atr=float(f.get("dist_atr") or 0),
                outcome=outcome,
                bars_to_outcome=bars,
                realized_r=realized,
                mae_r=mae,
                mfe_r=mfe,
                rr_ratio=round(rr, 4),
            )
        )
    return rows


def rows_to_dataframe(rows: list[ChannelBacktestRow]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame([r.__dict__ for r in rows])


def summarize(df: pd.DataFrame, label: str = "All") -> str:
    if df.empty:
        return f"{label}: no signals"
    closed = df[df["outcome"].isin(["WIN", "LOSS"])]
    if closed.empty:
        return f"{label}: {len(df)} signals, none closed in lookahead"

    def _block(sub: pd.DataFrame, name: str) -> list[str]:
        c_all = sub[sub["outcome"].isin(["WIN", "LOSS"])]
        lines = [f"\n{name} ({len(sub)} signals, {len(c_all)} closed in window)"]
        for key in ["mode", "timeframe"]:
            if key not in sub.columns:
                continue
            for val, g in sub.groupby(key):
                c = g[g["outcome"].isin(["WIN", "LOSS"])]
                if c.empty:
                    continue
                wr = (c["outcome"] == "WIN").mean()
                exp = c["realized_r"].mean()
                wins = c.loc[c["outcome"] == "WIN", "realized_r"].sum()
                losses = float(len(c[c["outcome"] == "LOSS"]))
                pf = wins / losses if losses else float("inf")
                lines.append(
                    f"  {key}={val}: n={len(g)} closed={len(c)} "
                    f"win%={100*wr:.1f} E[R]={exp:+.3f} PF={pf:.2f}"
                )
        wr = (c_all["outcome"] == "WIN").mean()
        exp = c_all["realized_r"].mean()
        wins = c_all.loc[c_all["outcome"] == "WIN", "realized_r"].sum()
        losses = float(len(c_all[c_all["outcome"] == "LOSS"]))
        pf = wins / losses if losses else float("inf")
        lines.append(
            f"  TOTAL: closed={len(c_all)} win%={100*wr:.1f} "
            f"E[R]={exp:+.3f} PF={pf:.2f} avg_RR={c_all['rr_ratio'].mean():.2f}"
        )
        return lines

    out = [f"\n=== {label} ==="]
    out.extend(_block(df, label))
    return "\n".join(out)


def default_config() -> ChannelConfig:
    from pathlib import Path

    p = Path(__file__).resolve().parents[1] / "configs" / "channel_v1.yaml"
    return load_channel_config(p) if p.exists() else ChannelConfig()