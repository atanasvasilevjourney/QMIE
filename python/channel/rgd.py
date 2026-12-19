"""Regime-Gated Donchian v2 — closed-bar signals (Pine: pine/regime_gated_donchian_v2.pine)."""
from __future__ import annotations

from typing import Literal, Optional

import numpy as np
import pandas as pd

from channel.config import ChannelConfig, RgdConfig
from channel.signals import ChannelSetup
from models import Side
from scanner.indicators import atr as atr_series
from scanner.indicators import ema as ema_series

_TF_TO_PANDAS = {
    "15m": "15min",
    "1h": "1h",
    "4h": "4h",
    "1d": "1D",
}


def auto_htf_rule(timeframe: str) -> str:
    """Match Pine autoTF() pandas resample rules."""
    tf = timeframe.lower()
    secs = {"15m": 900, "1h": 3600, "4h": 14_400, "1d": 86_400}.get(tf, 3600)
    if secs < 900:
        return "1h"
    if secs < 3600:
        return "4h"
    if secs < 86_400:
        return "1D"
    if secs < 604_800:
        return "1W"
    return "1ME"


def _rolling_percentrank(series: pd.Series, length: int) -> pd.Series:
    def _pr(window: np.ndarray) -> float:
        if len(window) < length or np.isnan(window[-1]):
            return np.nan
        return float(np.sum(window[:-1] < window[-1]) + np.sum(window[:-1] == window[-1]) * 0.5) / length * 100.0

    return series.rolling(length, min_periods=length).apply(_pr, raw=True)


def _tension_step(prev: float, tgt: float, build: int, release: int, cap: float) -> float:
    same = prev == 0 or tgt == 0 or np.sign(prev) == np.sign(tgt)
    building = same and abs(tgt) > abs(prev)
    alpha = 2.0 / (build + 1.0) if building else 2.0 / (release + 1.0)
    nxt = prev + alpha * (tgt - prev)
    return float(max(-cap, min(cap, nxt)))


def _htf_hl_prev(df: pd.DataFrame, rule: str) -> tuple[pd.Series, pd.Series]:
    agg = df.resample(rule).agg(high=("high", "max"), low=("low", "min"))
    hh = agg["high"].shift(1)
    ll = agg["low"].shift(1)
    hh = hh.reindex(df.index, method="ffill")
    ll = ll.reindex(df.index, method="ffill")
    return hh, ll


def build_rgd_frame(df: pd.DataFrame, timeframe: str, cfg: RgdConfig) -> pd.DataFrame:
    """Bar-aligned features + entry flags (sequential state, causal)."""
    h = df.copy()
    n = len(h)
    if n < cfg.warmup_bars:
        return pd.DataFrame(index=h.index)

    atr_s = atr_series(h, cfg.atr_len)
    atr_pct = (atr_s / h["close"].replace(0, pd.NA)) * 100.0
    vol_rank = _rolling_percentrank(atr_s / h["close"].replace(0, pd.NA), cfg.rank_len)
    high_vol = vol_rank > cfg.rank_cut

    hi = h["high"].shift(1)
    lo = h["low"].shift(1)
    up_fast = hi.rolling(cfg.brk_fast, min_periods=cfg.brk_fast).max()
    lo_fast = lo.rolling(cfg.brk_fast, min_periods=cfg.brk_fast).min()
    up_slow = hi.rolling(cfg.brk_slow, min_periods=cfg.brk_slow).max()
    lo_slow = lo.rolling(cfg.brk_slow, min_periods=cfg.brk_slow).min()

    ent_up = np.where(high_vol, up_slow, up_fast)
    ent_lo = np.where(high_vol, lo_slow, lo_fast)
    ent_up = pd.Series(ent_up, index=h.index)
    ent_lo = pd.Series(ent_lo, index=h.index)
    mid = (ent_up + ent_lo) * 0.5
    chan_w = (ent_up - ent_lo).clip(lower=1e-12)

    chg = h["close"].diff().abs()
    noise = chg.rolling(cfg.er_len, min_periods=cfg.er_len).sum()
    er_raw = (h["close"] - h["close"].shift(cfg.er_len)).abs() / noise.replace(0, pd.NA)
    er = ema_series(er_raw.fillna(0.0), 3)

    htf_rule = cfg.htf if cfg.htf else auto_htf_rule(timeframe)
    panda_rule = _TF_TO_PANDAS.get(htf_rule, htf_rule)
    hh, ll = _htf_hl_prev(h, panda_rule)
    hr = (hh - ll).replace(0, pd.NA)
    hm = (hh + ll) * 0.5
    np_pos = 2.0 * (h["close"] - hm) / hr
    tg = (np_pos.fillna(0.0) * er).clip(-cfg.max_tension, cfg.max_tension)

    bar_ix = pd.Series(np.arange(n), index=h.index, dtype=float)
    corr = h["close"].rolling(cfg.corr_len, min_periods=cfg.corr_len).corr(bar_ix)

    vol = h["volume"] if "volume" in h.columns else pd.Series(1.0, index=h.index)
    rel_vol = vol / vol.rolling(20, min_periods=1).mean().replace(0, pd.NA)
    has_vol = vol.fillna(0) > 0

    f_h = hi.rolling(cfg.def_fast, min_periods=cfg.def_fast).max()
    f_l = lo.rolling(cfg.def_fast, min_periods=cfg.def_fast).min()
    s_h = hi.rolling(cfg.def_slow, min_periods=cfg.def_slow).max()
    s_l = lo.rolling(cfg.def_slow, min_periods=cfg.def_slow).min()

    pos = ((h["close"] - ent_lo) / chan_w).clip(0.0, 1.0)
    acceptance = ema_series(pos, cfg.acc_len)
    bull_q = ((acceptance - 0.35) / 0.55).clip(0.0, 1.0)
    bear_q = ((0.65 - acceptance) / 0.55).clip(0.0, 1.0)
    def_l = np.maximum(f_l, s_l) * (1 - cfg.max_depth * bull_q) + np.minimum(f_l, s_l) * (
        cfg.max_depth * bull_q
    )
    def_s = np.minimum(f_h, s_h) * (1 - cfg.max_depth * bear_q) + np.maximum(f_h, s_h) * (
        cfg.max_depth * bear_q
    )
    def_l = pd.Series(def_l, index=h.index)
    def_s = pd.Series(def_s, index=h.index)

    long_brk = np.zeros(n, dtype=bool)
    short_brk = np.zeros(n, dtype=bool)
    long_pull = np.zeros(n, dtype=bool)
    short_pull = np.zeros(n, dtype=bool)
    trend_state = np.zeros(n, dtype=np.int8)

    tension = 0.0
    state = 0
    last_exit_ix = -10_000
    in_position = False

    closes = h["close"].to_numpy()
    opens = h["open"].to_numpy()
    highs = h["high"].to_numpy()
    lows = h["low"].to_numpy()
    ent_up_v = ent_up.to_numpy()
    ent_lo_v = ent_lo.to_numpy()
    mid_v = mid.to_numpy()
    atr_v = atr_s.to_numpy()
    er_v = er.to_numpy()
    corr_v = corr.to_numpy()
    rel_vol_v = rel_vol.to_numpy()
    def_l_v = def_l.to_numpy()
    def_s_v = def_s.to_numpy()
    tg_v = tg.to_numpy()

    for i in range(n):
        tension = _tension_step(tension, float(tg_v[i]) if not np.isnan(tg_v[i]) else 0.0, cfg.build_len, cfg.rel_len, cfg.max_tension)
        rg = 1 if tension >= cfg.ten_th else (-1 if tension <= -cfg.ten_th else 0)

        if not np.isnan(corr_v[i]):
            bull_ok = (not cfg.use_tension or rg == 1) and (not cfg.use_corr or corr_v[i] >= cfg.corr_min)
            bear_ok = (not cfg.use_tension or rg == -1) and (not cfg.use_corr or corr_v[i] <= -cfg.corr_min)
        else:
            bull_ok = bear_ok = False

        vol_ok = (
            not cfg.use_vol
            or not bool(has_vol.iloc[i])
            or (not np.isnan(rel_vol_v[i]) and rel_vol_v[i] >= cfg.vol_min)
        )
        er_ok = not np.isnan(er_v[i]) and er_v[i] >= cfg.er_min
        ready = (
            not any(np.isnan(x) for x in (ent_up_v[i], ent_lo_v[i], def_l_v[i], def_s_v[i], er_v[i], atr_v[i]))
        )

        prev_state = state
        flat = not in_position
        cool_ok = i - last_exit_ix > cfg.cooldown

        if ready and closes[i] > ent_up_v[i] + cfg.brk_buf * atr_v[i] and er_ok and bull_ok and vol_ok and prev_state != 1:
            long_brk[i] = True
        if ready and closes[i] < ent_lo_v[i] - cfg.brk_buf * atr_v[i] and er_ok and bear_ok and vol_ok and prev_state != -1:
            short_brk[i] = True
        if (
            cfg.use_pull
            and ready
            and prev_state == 1
            and flat
            and cool_ok
            and bull_ok
            and er_ok
            and lows[i] <= mid_v[i]
            and closes[i] > mid_v[i]
            and closes[i] > opens[i]
        ):
            long_pull[i] = True
        if (
            cfg.use_pull
            and ready
            and prev_state == -1
            and flat
            and cool_ok
            and bear_ok
            and er_ok
            and highs[i] >= mid_v[i]
            and closes[i] < mid_v[i]
            and closes[i] < opens[i]
        ):
            short_pull[i] = True

        if long_brk[i]:
            state = 1
            in_position = True
        elif short_brk[i]:
            state = -1
            in_position = True
        elif long_pull[i] or short_pull[i]:
            in_position = True
        elif state == 1 and closes[i] < def_l_v[i]:
            state = 0
            in_position = False
            last_exit_ix = i
        elif state == -1 and closes[i] > def_s_v[i]:
            state = 0
            in_position = False
            last_exit_ix = i

        trend_state[i] = state

    out = pd.DataFrame(
        {
            "close": h["close"],
            "open": h["open"],
            "high": h["high"],
            "low": h["low"],
            "atr": atr_s,
            "atr_pct": atr_pct,
            "ent_up": ent_up,
            "ent_lo": ent_lo,
            "mid": mid,
            "er": er,
            "def_l": def_l,
            "def_s": def_s,
            "corr": corr,
            "rel_vol": rel_vol,
            "long_brk": long_brk,
            "short_brk": short_brk,
            "long_pull": long_pull,
            "short_pull": short_pull,
            "trend_state": trend_state,
        },
        index=h.index,
    )
    return out


def _stops_rgd(side: Side, close: float, def_l: float, def_s: float, atr_v: float, cfg: RgdConfig) -> tuple[float, float]:
    if side is Side.BUY:
        raw = max(def_l, close - cfg.max_stop_atr * atr_v)
        stp = min(raw, close - cfg.min_stop_atr * atr_v)
        rd = close - stp
        tp = close + cfg.tp1_r * rd if rd > 0 else close + cfg.tp1_r * atr_v
        return float(stp), float(tp)
    raw = min(def_s, close + cfg.max_stop_atr * atr_v)
    stp = max(raw, close + cfg.min_stop_atr * atr_v)
    rd = stp - close
    tp = close - cfg.tp1_r * rd if rd > 0 else close - cfg.tp1_r * atr_v
    return float(stp), float(tp)


def eval_rgd(
    symbol: str,
    timeframe: str,
    rgd: pd.DataFrame,
    i: int,
    cfg: ChannelConfig,
) -> Optional[ChannelSetup]:
    if i < 1 or rgd.empty or i >= len(rgd):
        return None
    row = rgd.iloc[i]
    rc = cfg.rgd
    gates = cfg.gates
    atr_pct = float(row.get("atr_pct") or 0)
    if atr_pct < gates.min_atr_pct or atr_pct > gates.max_atr_pct:
        return None

    side: Optional[Side] = None
    reason: Literal[
        "rgd_breakout_long",
        "rgd_breakout_short",
        "rgd_pullback_long",
        "rgd_pullback_short",
    ] | None = None
    if bool(row.get("long_brk")):
        side, reason = Side.BUY, "rgd_breakout_long"
    elif bool(row.get("short_brk")):
        side, reason = Side.SELL, "rgd_breakout_short"
    elif bool(row.get("long_pull")):
        side, reason = Side.BUY, "rgd_pullback_long"
    elif bool(row.get("short_pull")):
        side, reason = Side.SELL, "rgd_pullback_short"
    else:
        return None

    close = float(row["close"])
    atr_v = float(row["atr"])
    def_l = float(row["def_l"])
    def_s = float(row["def_s"])
    stop, tp = _stops_rgd(side, close, def_l, def_s, atr_v, rc)

    return ChannelSetup(
        symbol=symbol,
        timeframe=timeframe,
        mode="rgd",
        side=side,
        bar_ts=rgd.index[i],
        signal_price=close,
        stop_loss=stop,
        take_profit=tp,
        reason=reason,
        features={
            "ent_up": float(row["ent_up"]),
            "ent_lo": float(row["ent_lo"]),
            "er": float(row["er"]),
            "corr": float(row["corr"]) if not pd.isna(row["corr"]) else None,
            "rel_vol": float(row["rel_vol"]) if not pd.isna(row["rel_vol"]) else None,
            "atr": atr_v,
            "atr_pct": atr_pct,
            "def_l": def_l,
            "def_s": def_s,
            "trend_state": int(row["trend_state"]),
        },
    )