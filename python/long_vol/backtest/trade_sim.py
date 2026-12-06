"""
Bar-by-bar long-vol backtest: gated entries, ATR stop, Donchian trail / VWAP / time exit.

Entries fill at the **next 15m open** after a closed bar with all gates true.
Exits use intrabar stop (low vs stop) first, then signal-layer rules on the close.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd

from long_vol.config import LongVolConfig
from long_vol.data.validate import validate_ohlcv
from long_vol.features.long_vol_features import btc_ok_series, compute_long_vol_features
from long_vol.signals.long_vol_breakout import _gate_row


@dataclass
class SimTrade:
    symbol: str
    entry_ts: pd.Timestamp
    exit_ts: pd.Timestamp
    entry_px: float
    exit_px: float
    stop_init: float
    exit_reason: str
    bars_held: int
    gross_ret_pct: float
    net_ret_pct: float
    r_multiple: float


def _fee_round_trip(cfg: LongVolConfig) -> float:
    return 2.0 * cfg.costs.taker_fee


def simulate_long_vol_symbol(
    symbol: str,
    df15: pd.DataFrame,
    cfg: LongVolConfig,
    *,
    btc_ok: pd.Series | None = None,
    gated_only: bool = True,
) -> list[SimTrade]:
    work = df15.sort_index()
    rep = validate_ohlcv(work, timeframe="15m")
    lv = compute_long_vol_features(work, cfg=cfg.features, blocked=rep.blocked_mask)
    feat = lv.df15
    if btc_ok is None:
        btc_ok = pd.Series(True, index=feat.index)
    else:
        btc_ok = btc_ok.reindex(feat.index).fillna(False)

    ready = feat["don_up_1h"].notna() & feat["width_pct"].notna()
    if not ready.any():
        return []
    warmup = max(int(np.argmax(ready.values)), cfg.features.vwap_bars + 20)
    if warmup >= len(feat) - 2:
        return []

    trades: list[SimTrade] = []
    in_pos = False
    entry_i: Optional[int] = None
    entry_px = stop = initial_risk = 0.0
    entry_ts: Optional[pd.Timestamp] = None
    vwap_below = 0
    cooldown_until: Optional[pd.Timestamp] = None
    fee = _fee_round_trip(cfg)

    idx = feat.index
    for i in range(warmup, len(feat) - 1):
        ts = idx[i]
        row = feat.iloc[i]
        if rep.blocked_mask.reindex(feat.index).fillna(True).iloc[i]:
            continue

        if not in_pos:
            if cooldown_until is not None and ts < cooldown_until:
                continue
            gates = _gate_row(row, bool(btc_ok.iloc[i]), ent=cfg.entry)
            gates["liquidity"] = True
            comp_brk = bool(row.get("compression_ok")) and bool(
                row.get("close_1h", 0) > row.get("don_up_1h", float("inf"))
            )
            if gated_only:
                if not comp_brk or not all(gates.values()):
                    continue
            else:
                if not comp_brk:
                    continue
            stop = max(
                float(row.get("don_mid_1h", 0)),
                float(row["close"]) - cfg.exit.stop_atr_mult * float(row.get("atr15", 0)),
            )
            entry_i = i + 1
            entry_px = float(work["open"].iloc[entry_i])
            if entry_px <= 0 or entry_px <= stop:
                entry_i = None
                continue
            initial_risk = entry_px - stop
            entry_ts = idx[entry_i]
            in_pos = True
            vwap_below = 0
            continue

        bar_low = float(work["low"].iloc[i])
        bar_open = float(work["open"].iloc[i])
        exit_px: Optional[float] = None
        reason = ""
        bars_held = i - (entry_i or i) + 1

        if bar_low <= stop:
            exit_px = min(stop, bar_open)
            reason = "stop"
        elif float(row.get("close_1h", 1e9)) < float(row.get("exit_don_dn", -1e9)):
            exit_px = bar_open
            reason = "don_trail"
        else:
            if float(row["close"]) < float(row.get("vwap24", 0)):
                vwap_below += 1
            else:
                vwap_below = 0
            if vwap_below >= cfg.exit.vwap_exit_bars:
                exit_px = bar_open
                reason = "vwap"
            elif bars_held >= cfg.exit.time_stop_bars:
                up1r = entry_px + initial_risk
                if float(row["close"]) < up1r:
                    exit_px = bar_open
                    reason = "time_stop"

        if exit_px is not None and entry_ts is not None and entry_i is not None:
            gross = (exit_px - entry_px) / entry_px
            net = gross - fee
            r_mult = (exit_px - entry_px) / initial_risk if initial_risk > 0 else 0.0
            trades.append(
                SimTrade(
                    symbol=symbol,
                    entry_ts=entry_ts,
                    exit_ts=ts,
                    entry_px=entry_px,
                    exit_px=exit_px,
                    stop_init=stop,
                    exit_reason=reason,
                    bars_held=i - entry_i + 1,
                    gross_ret_pct=gross * 100,
                    net_ret_pct=net * 100,
                    r_multiple=r_mult,
                )
            )
            in_pos = False
            entry_i = None
            vwap_below = 0
            cooldown_until = ts + pd.Timedelta(minutes=15 * cfg.entry.cooldown_bars)

    return trades


def run_trade_backtest(
    panels: dict[str, pd.DataFrame],
    cfg: LongVolConfig,
    *,
    btc15: pd.DataFrame | None = None,
    gated_only: bool = True,
) -> pd.DataFrame:
    if btc15 is not None:
        bok = btc_ok_series(btc15.sort_index(), cfg.features.vwap_bars)
    else:
        bok = None
    all_trades: list[SimTrade] = []
    for sym, df in panels.items():
        if sym == cfg.data.btc_symbol and len(panels) > 1:
            continue
        local_bok = bok if bok is not None else None
        all_trades.extend(
            simulate_long_vol_symbol(sym, df, cfg, btc_ok=local_bok, gated_only=gated_only)
        )
    if not all_trades:
        return pd.DataFrame()
    return pd.DataFrame([t.__dict__ for t in all_trades])


def summarize_trades(trades: pd.DataFrame) -> dict[str, float]:
    if trades.empty:
        return {"n": 0}
    r = trades["r_multiple"]
    net = trades["net_ret_pct"]
    wins = r > 0
    return {
        "n": float(len(trades)),
        "win_rate_pct": float(wins.mean() * 100),
        "mean_r": float(r.mean()),
        "median_r": float(r.median()),
        "mean_net_pct": float(net.mean()),
        "sum_r": float(r.sum()),
        "profit_factor": float(r[r > 0].sum() / abs(r[r <= 0].sum()))
        if (r <= 0).any() and r[r > 0].sum() > 0
        else float("nan"),
    }


def split_dev_lockbox(
    trades: pd.DataFrame,
    lockbox_frac: float,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    if trades.empty:
        return trades, trades
    t = trades.sort_values("entry_ts")
    cut = int(len(t) * (1.0 - lockbox_frac))
    if cut < 1:
        return t, t.iloc[0:0]
    split_ts = t.iloc[cut]["entry_ts"]
    dev = t[t["entry_ts"] < split_ts]
    lock = t[t["entry_ts"] >= split_ts]
    return dev, lock