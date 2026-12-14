"""
1H Donchian breakout backtest — validation harness (long + short).

Signal on **closed** 1h bar; fill at **next** 1h open. Channel = prior N-bar
high/low (``rolling(N).max/min().shift(1)``), same as live long-vol 1h features.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
import pandas as pd

from long_vol.donchian_1h.channels import compute_donchian_1h

Side = Literal["LONG", "SHORT"]
HORIZON_BARS = {"4h": 4, "12h": 12, "24h": 24, "48h": 48}


@dataclass
class Donchian1hTrade:
    symbol: str
    side: Side
    signal_ts: pd.Timestamp
    entry_ts: pd.Timestamp
    exit_ts: pd.Timestamp
    entry_px: float
    exit_px: float
    stop_px: float
    exit_reason: str
    bars_held: int
    net_ret_pct: float
    r_multiple: float


@dataclass
class Donchian1hBacktestResult:
    trades: pd.DataFrame
    events: pd.DataFrame
    summary: dict
    summary_by_side: dict


def _fee_pct(fee_taker: float) -> float:
    return 2.0 * fee_taker * 100.0


def forward_returns_1h(
    df: pd.DataFrame,
    events: pd.DataFrame,
    *,
    fee_taker: float = 0.00055,
) -> pd.DataFrame:
    """Forward returns from next open for long and short trigger rows."""
    opens = df["open"]
    idx = df.index
    fee = _fee_pct(fee_taker)
    rows = []
    for _, ev in events.iterrows():
        ts = pd.Timestamp(ev["timestamp"])
        side = ev["side"]
        i = idx.get_loc(ts)
        if i < 0 or i + 1 >= len(idx):
            continue
        ei = i + 1
        entry = float(opens.iloc[ei])
        if entry <= 0:
            continue
        rec = {"timestamp": ts, "side": side, "entry_open": entry}
        for name, hb in HORIZON_BARS.items():
            xi = ei + hb
            if xi >= len(idx):
                rec[f"ret_{name}_pct"] = np.nan
                continue
            exit_px = float(opens.iloc[xi])
            if side == "LONG":
                gross = (exit_px - entry) / entry * 100.0
            else:
                gross = (entry - exit_px) / entry * 100.0
            rec[f"ret_{name}_pct"] = gross - fee
        rows.append(rec)
    return pd.DataFrame(rows)


def _simulate_side(
    symbol: str,
    feat: pd.DataFrame,
    side: Side,
    *,
    stop_atr_mult: float,
    fee_taker: float,
    cooldown_bars: int,
) -> list[Donchian1hTrade]:
    trades: list[Donchian1hTrade] = []
    in_pos = False
    entry_i: int | None = None
    entry_px = stop = risk = 0.0
    signal_ts = entry_ts = None
    cooldown_until: pd.Timestamp | None = None
    fee = 2.0 * fee_taker
    idx = feat.index
    warmup = 25

    break_col = "break_long" if side == "LONG" else "break_short"
    exit_col = "exit_dn" if side == "LONG" else "exit_up"

    for i in range(warmup, len(feat) - 1):
        ts = idx[i]
        row = feat.iloc[i]
        if cooldown_until is not None and ts < cooldown_until:
            continue

        if not in_pos:
            if not bool(row.get(break_col)):
                continue
            if pd.isna(row["don_mid"]) or pd.isna(row["atr"]):
                continue
            atr_v = float(row["atr"])
            close = float(row["close"])
            mid = float(row["don_mid"])
            if side == "LONG":
                stop = max(mid, close - stop_atr_mult * atr_v)
            else:
                stop = min(mid, close + stop_atr_mult * atr_v)
            entry_i = i + 1
            entry_px = float(feat["open"].iloc[entry_i])
            if side == "LONG" and (entry_px <= stop):
                continue
            if side == "SHORT" and (entry_px >= stop):
                continue
            risk = abs(entry_px - stop)
            signal_ts = ts
            entry_ts = idx[entry_i]
            in_pos = True
            continue

        hi = float(feat["high"].iloc[i])
        lo = float(feat["low"].iloc[i])
        op = float(feat["open"].iloc[i])
        exit_px: float | None = None
        reason = ""

        if side == "LONG":
            if lo <= stop:
                exit_px = min(stop, op)
                reason = "stop"
            elif float(row["close"]) < float(row[exit_col]):
                exit_px = op
                reason = "don_exit"
        else:
            if hi >= stop:
                exit_px = max(stop, op)
                reason = "stop"
            elif float(row["close"]) > float(row[exit_col]):
                exit_px = op
                reason = "don_exit"

        if exit_px is not None and entry_i is not None and signal_ts is not None:
            if side == "LONG":
                gross = (exit_px - entry_px) / entry_px
            else:
                gross = (entry_px - exit_px) / entry_px
            net = gross - fee
            r_mult = (exit_px - entry_px) / risk if side == "LONG" else (entry_px - exit_px) / risk
            if risk <= 0:
                r_mult = 0.0
            trades.append(
                Donchian1hTrade(
                    symbol=symbol,
                    side=side,
                    signal_ts=signal_ts,
                    entry_ts=entry_ts,
                    exit_ts=ts,
                    entry_px=entry_px,
                    exit_px=exit_px,
                    stop_px=stop,
                    exit_reason=reason,
                    bars_held=i - entry_i + 1,
                    net_ret_pct=net * 100,
                    r_multiple=r_mult,
                )
            )
            in_pos = False
            entry_i = None
            cooldown_until = ts + pd.Timedelta(hours=cooldown_bars)

    return trades


def _summarize(trades: pd.DataFrame) -> dict:
    if trades.empty:
        return {"n": 0}
    r = trades["r_multiple"]
    net = trades["net_ret_pct"]
    wins = r > 0
    loss_sum = abs(r[r <= 0].sum())
    return {
        "n": int(len(trades)),
        "win_rate_pct": float(wins.mean() * 100),
        "mean_net_pct": float(net.mean()),
        "median_net_pct": float(net.median()),
        "mean_r": float(r.mean()),
        "median_r": float(r.median()),
        "sum_r": float(r.sum()),
        "profit_factor": float(r[r > 0].sum() / loss_sum) if loss_sum > 0 else float("nan"),
    }


def run_donchian_1h_backtest(
    panels: dict[str, pd.DataFrame],
    *,
    entry_n: int = 20,
    exit_n: int = 10,
    stop_atr_mult: float = 2.0,
    fee_taker: float = 0.00055,
    cooldown_bars: int = 6,
    lockbox_frac: float = 0.2,
) -> Donchian1hBacktestResult:
    all_events: list[pd.DataFrame] = []
    all_trades: list[Donchian1hTrade] = []

    for sym, raw in panels.items():
        ch = compute_donchian_1h(raw, entry_n=entry_n, exit_n=exit_n)
        feat = ch.df
        long_ev = feat.loc[feat["break_long"]].copy()
        short_ev = feat.loc[feat["break_short"]].copy()
        for side, ev in (("LONG", long_ev), ("SHORT", short_ev)):
            if ev.empty:
                continue
            ev = ev.reset_index().rename(columns={"index": "timestamp"})
            ev["symbol"] = sym
            ev["side"] = side
            all_events.append(ev[["timestamp", "symbol", "side", "close", "don_up", "don_dn"]])
        all_trades.extend(
            _simulate_side(sym, feat, "LONG", stop_atr_mult=stop_atr_mult, fee_taker=fee_taker, cooldown_bars=cooldown_bars)
        )
        all_trades.extend(
            _simulate_side(sym, feat, "SHORT", stop_atr_mult=stop_atr_mult, fee_taker=fee_taker, cooldown_bars=cooldown_bars)
        )

    events = pd.concat(all_events, ignore_index=True) if all_events else pd.DataFrame()
    trades = pd.DataFrame([t.__dict__ for t in all_trades]) if all_trades else pd.DataFrame()

    fwd_rows = []
    for sym, raw in panels.items():
        ch = compute_donchian_1h(raw, entry_n=entry_n, exit_n=exit_n)
        feat = ch.df
        for side, mask in (("LONG", feat["break_long"]), ("SHORT", feat["break_short"])):
            sub = feat.loc[mask].reset_index().rename(columns={"index": "timestamp"})
            if sub.empty:
                continue
            sub["side"] = side
            fr = forward_returns_1h(feat, sub, fee_taker=fee_taker)
            fr["symbol"] = sym
            fwd_rows.append(fr)
    fwd = pd.concat(fwd_rows, ignore_index=True) if fwd_rows else pd.DataFrame()

    summary = _summarize(trades)
    summary_by_side = {}
    if not trades.empty:
        for side in ("LONG", "SHORT"):
            summary_by_side[side] = _summarize(trades[trades["side"] == side])

    if not trades.empty:
        trades = trades.sort_values("entry_ts")
        cut = int(len(trades) * (1.0 - lockbox_frac))
        if cut > 0:
            summary["dev"] = _summarize(trades.iloc[:cut])
            summary["lockbox"] = _summarize(trades.iloc[cut:])
        if not fwd.empty and "ret_24h_pct" in fwd.columns:
            summary["event_study_24h_mean_pct"] = float(fwd["ret_24h_pct"].mean())
            summary["event_study_24h_median_pct"] = float(fwd["ret_24h_pct"].median())
            for side in ("LONG", "SHORT"):
                s = fwd[fwd["side"] == side]["ret_24h_pct"].dropna()
                if len(s):
                    summary_by_side.setdefault(side, {})["event_24h_mean_pct"] = float(s.mean())

    return Donchian1hBacktestResult(
        trades=trades,
        events=events,
        summary=summary,
        summary_by_side=summary_by_side,
    )