"""
QMIE — Signal Engine
====================
Pine-compatible scoring engine. Given a confirmed-candle DataFrame
for the scan timeframe and (optionally) one for the higher
timeframe, compute a directional signal with grade.

Scoring (sum=100 directional + 5 vol bonus):
   Triple EMA stack (9 / 90 / 199) ............... 20
   EMA199 macro filter (close vs slow EMA) ....... 15
   RSI zone + direction ........................... 15
   ADX trend strength ............................ 15
   HTF alignment (same TMA on HTF) ............... 20
   S/R distance (room to move) ................... 10
   Volatility regime (ATR%) ....................... 5

Letter grades:
   A+   ≥ 90
   A    ≥ 80
   B    ≥ 65
   C    ≥ 50
   REJ  < 50  (or anti-aligned)

Direction:
   Each component independently votes BUY / SELL / NEUTRAL.
   Weighted majority of weighted votes determines side.
   If sides are mixed strongly, score is penalised.

This logic MUST mirror `pine/quant_visualizer.pine`.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

from .indicators import (
    adx, atr, ema, recent_sr_zones, rsi,
    triple_ema_dir, nearest_sr_distance,
)
from .range_measures import adr_metrics_for_target

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════
@dataclass
class ScanResult:
    symbol:        str
    timeframe:     str
    timestamp:     pd.Timestamp
    side:          str                # "BUY" / "SELL" / "NEUTRAL"
    grade:         str                # "A+" / "A" / "B" / "C" / "REJECT"
    score:         float
    price:         float
    stop_loss:     float
    take_profit:   float
    atr_value:     float
    atr_pct:       float
    rsi_value:     float
    adx_value:     float
    htf_aligned:   Optional[bool]
    nearest_res:   float              # ATR-distance to nearest resistance
    nearest_sup:   float              # ATR-distance to nearest support
    components:    dict = field(default_factory=dict)  # per-module raw votes
    reason:        str = ""
    daily_trend:   str = "unknown"     # "bullish" / "bearish" / "unknown"
    funding_rate:  Optional[float] = None  # latest 8h rate, injected by scheduler
    alloc_rank:    Optional[int] = None
    alloc_weight_pct: Optional[float] = None
    alloc_cluster: Optional[str] = None
    alloc_regime:  Optional[str] = None   # LIVE / CASH / PAXG (rotation mode)
    norm_score:    Optional[float] = None  # ARS lookback ROC %
    ma_ok:         Optional[bool] = None
    force_dispatch: bool = False           # rotation switch: bypass min grade
    adr_value:     Optional[float] = None  # daily ADR(14) absolute
    adr_pct:       Optional[float] = None  # ADR / daily close × 100
    sl_adr:        Optional[float] = None  # |entry − SL| / ADR
    tp_adr:        Optional[float] = None  # |entry − TP| / ADR


@dataclass
class Weights:
    supertrend: int = 20
    ema:        int = 15
    rsi:        int = 15
    adx:        int = 15
    htf:        int = 20
    sr:         int = 10
    vol:        int = 5

    @property
    def total(self) -> int:
        return (self.supertrend + self.ema + self.rsi + self.adx + self.htf +
                self.sr + self.vol)


# Two-vote slice: Triple EMA stack + close vs EMA199 only (no RSI/ADX/HTF/SR/vol bonus).
WEIGHTS_TMA_EMA199 = Weights(
    supertrend=20, ema=15, rsi=0, adx=0, htf=0, sr=0, vol=0,
)

# Full directional stack except HTF alignment (RSI, ADX, S/R, vol bonus kept).
WEIGHTS_NO_HTF = Weights(
    supertrend=20, ema=15, rsi=15, adx=15, htf=0, sr=10, vol=5,
)


# Module vote: -1 = sell-side support, 0 = neutral / penalty, +1 = buy-side support
def _component(direction: int, weight: int, contribution_pct: float = 1.0) -> int:
    """Return signed weighted contribution. contribution_pct ∈ [0, 1]."""
    contribution_pct = max(0.0, min(1.0, contribution_pct))
    return int(round(direction * weight * contribution_pct))


# ═══════════════════════════════════════════════════════════════════════
#  Main scoring
# ═══════════════════════════════════════════════════════════════════════
def compute_signal(
    df: pd.DataFrame,
    *,
    symbol: str,
    timeframe: str,
    htf_df: Optional[pd.DataFrame] = None,
    daily_df: Optional[pd.DataFrame] = None,
    weights: Weights = Weights(),
    sl_atr_mult: float = 1.5,
    tp_atr_mult: float = 2.5,
    tma_fast: int = 9,
    tma_mid: int = 90,
    tma_slow: int = 199,
) -> Optional[ScanResult]:
    """
    Returns a ScanResult on every confirmed bar (even REJECT). Returns
    None only when there isn't enough data to compute (warm-up period).
    """
    if df is None or len(df) < 220:
        return None

    close = df["close"]
    last_close = float(close.iloc[-1])
    last_ts = df.index[-1]

    # ─── 1. Triple EMA stack (9 / 90 / 199) ──────────────────────────────
    d1, d2, d3, agreement, e_fast, e_mid, e_slow = triple_ema_dir(
        close, fast=tma_fast, mid=tma_mid, slow=tma_slow,
    )
    if len(e_slow) == 0 or pd.isna(e_slow.iloc[-1]):
        return None
    # Direction = sign(agreement); contribution scales with magnitude.
    # Full stack ±3 → full strength; 2/3 majority ±1 → 1/3 strength.
    if agreement >= 1:
        tma_d, tma_c = +1, abs(agreement) / 3.0
    elif agreement <= -1:
        tma_d, tma_c = -1, abs(agreement) / 3.0
    else:
        tma_d, tma_c = 0, 0.0
    st_score = _component(tma_d, weights.supertrend, tma_c)

    # ─── 2. EMA199 macro filter (close vs slow TMA) ──────────────────────
    e199_last = float(e_slow.iloc[-1])
    if last_close > e199_last:
        ema_d, ema_c = +1, min(1.0, abs(last_close - e199_last) / e199_last * 50)
    elif last_close < e199_last:
        ema_d, ema_c = -1, min(1.0, abs(last_close - e199_last) / e199_last * 50)
    else:
        ema_d, ema_c = 0, 0.0
    ema_score = _component(ema_d, weights.ema, max(0.5, ema_c))

    # ─── 3. RSI zone + direction ────────────────────────────────────────
    rsi_series = rsi(close, 14)
    rsi_now  = float(rsi_series.iloc[-1])
    rsi_prev = float(rsi_series.iloc[-2])
    # Buy zone: 40-65 rising. Sell zone: 35-60 falling. Penalise
    # overbought (>75) longs and oversold (<25) shorts.
    if rsi_now >= 75:
        rsi_d, rsi_c = -1, 0.5         # mean-revert bias / overheated
    elif rsi_now <= 25:
        rsi_d, rsi_c = +1, 0.5
    elif rsi_now > rsi_prev and 45 < rsi_now < 70:
        rsi_d, rsi_c = +1, 1.0
    elif rsi_now < rsi_prev and 30 < rsi_now < 55:
        rsi_d, rsi_c = -1, 1.0
    else:
        rsi_d, rsi_c = 0, 0.0
    rsi_score = _component(rsi_d, weights.rsi, rsi_c)

    # ─── 4. ADX (trend strength) ────────────────────────────────────────
    plus_di, minus_di, adx_series = adx(df, 14)
    adx_now = float(adx_series.iloc[-1])
    pdi_now = float(plus_di.iloc[-1])
    mdi_now = float(minus_di.iloc[-1])
    if adx_now >= 25:
        adx_c = min(1.0, adx_now / 50.0)         # cap at ADX 50 → full
        adx_d = +1 if pdi_now > mdi_now else -1 if mdi_now > pdi_now else 0
    elif adx_now >= 18:
        adx_c = 0.5
        adx_d = +1 if pdi_now > mdi_now else -1 if mdi_now > pdi_now else 0
    else:
        adx_d, adx_c = 0, 0.0                    # no trend → neutral
    adx_score = _component(adx_d, weights.adx, adx_c)

    # ─── 5. HTF alignment ───────────────────────────────────────────────
    htf_aligned: Optional[bool] = None
    htf_d, htf_c = 0, 0.0
    if htf_df is not None and len(htf_df) >= 220:
        # On HTF: TMA stack same direction AND close above/below EMA199.
        _, _, _, htf_agree, _, _, htf_slow = triple_ema_dir(
            htf_df["close"], fast=tma_fast, mid=tma_mid, slow=tma_slow,
        )
        if len(htf_slow) and not pd.isna(htf_slow.iloc[-1]):
            htf_close = float(htf_df["close"].iloc[-1])
            htf_above_ema = htf_close > float(htf_slow.iloc[-1])
            if htf_agree >= 1 and htf_above_ema:
                htf_d, htf_c = +1, abs(htf_agree) / 3.0
                htf_aligned = (tma_d == +1)
            elif htf_agree <= -1 and not htf_above_ema:
                htf_d, htf_c = -1, abs(htf_agree) / 3.0
                htf_aligned = (tma_d == -1)
            else:
                htf_d, htf_c = 0, 0.0
                htf_aligned = False
    htf_score = _component(htf_d, weights.htf, htf_c)

    # ─── 6. Support / resistance room ───────────────────────────────────
    atr_series = atr(df, 14)
    atr_now = float(atr_series.iloc[-1])
    if pd.isna(atr_now) or atr_now <= 0:
        return None

    zones = recent_sr_zones(df, left=8, right=8, keep=6)
    d_res, d_sup = nearest_sr_distance(last_close, zones, atr_now)
    # Long: want lots of room overhead (d_res large), little to nearest support
    # Short: opposite. Score the side that has more room.
    if d_res > d_sup:                           # more room up than down
        sr_d, sr_c = +1, min(1.0, d_res / 4.0)  # ATR>=4 → full
    elif d_sup > d_res:
        sr_d, sr_c = -1, min(1.0, d_sup / 4.0)
    else:
        sr_d, sr_c = 0, 0.0
    # Penalise being right at a wall (<0.3 ATR) on the breakout side
    if d_res < 0.3 and sr_d > 0:
        sr_c *= 0.3
    if d_sup < 0.3 and sr_d < 0:
        sr_c *= 0.3
    sr_score = _component(sr_d, weights.sr, sr_c)

    # ─── 7. Volatility regime ───────────────────────────────────────────
    atr_pct = (atr_now / last_close) * 100.0
    # Sweet spot: 0.4% – 4.0% ATR. Outside → neutral.
    if 0.4 <= atr_pct <= 4.0:
        vol_d, vol_c = 0, 0.0                    # neutral but doesn't penalise
        # Reward via small additive bonus regardless of side
        vol_bonus = weights.vol
    else:
        vol_bonus = 0
    # Vol contributes only as additive; it doesn't push direction
    vol_score = vol_bonus

    # ─── Aggregate ──────────────────────────────────────────────────────
    raw = (st_score + ema_score + rsi_score + adx_score + htf_score + sr_score)
    raw_directional_total = (
        weights.supertrend + weights.ema + weights.rsi + weights.adx +
        weights.htf + weights.sr
    )
    # Side = sign of raw vote sum
    if raw > 0:   side = "BUY"
    elif raw < 0: side = "SELL"
    else:         side = "NEUTRAL"

    # Score = |raw| / max_directional_total * 95   + vol_bonus  (cap 100)
    score = abs(raw) / raw_directional_total * 95.0 + vol_score
    score = max(0.0, min(100.0, score))

    grade = _grade_for(score, side)

    # SL / TP from ATR
    if side == "BUY":
        sl = last_close - sl_atr_mult * atr_now
        tp = last_close + tp_atr_mult * atr_now
    elif side == "SELL":
        sl = last_close + sl_atr_mult * atr_now
        tp = last_close - tp_atr_mult * atr_now
    else:
        sl = tp = last_close

    adr_value: Optional[float] = None
    adr_pct_out: Optional[float] = None
    sl_adr: Optional[float] = None
    tp_adr: Optional[float] = None
    if daily_df is not None and len(daily_df) >= 14:
        adr_m = adr_metrics_for_target(
            entry=last_close,
            stop_loss=sl,
            take_profit=tp,
            side=side,
            daily_df=daily_df,
        )
        if adr_m is not None:
            adr_value = round(adr_m.adr_value, 8)
            adr_pct_out = adr_m.adr_pct
            sl_adr = round(adr_m.sl_adr, 3) if adr_m.sl_adr is not None else None
            tp_adr = round(adr_m.tp_adr, 3) if adr_m.tp_adr is not None else None

    # ─── Daily trend (EMA199 on 1D — same slow TMA) ──────────────────────
    daily_trend = "unknown"
    if daily_df is not None and len(daily_df) >= 199:
        d_ema199 = ema(daily_df["close"], 199)
        d_e199_last = float(d_ema199.iloc[-1])
        d_close_last = float(daily_df["close"].iloc[-1])
        if not pd.isna(d_e199_last):
            if d_close_last > d_e199_last:
                daily_trend = "bullish"
            elif d_close_last < d_e199_last:
                daily_trend = "bearish"

    return ScanResult(
        symbol=symbol,
        timeframe=timeframe,
        timestamp=last_ts,
        side=side,
        grade=grade,
        score=round(score, 1),
        price=last_close,
        stop_loss=round(sl, 8),
        take_profit=round(tp, 8),
        atr_value=atr_now,
        atr_pct=round(atr_pct, 3),
        rsi_value=round(rsi_now, 1),
        adx_value=round(adx_now, 1),
        htf_aligned=htf_aligned,
        nearest_res=round(d_res if d_res != float("inf") else 99.0, 2),
        nearest_sup=round(d_sup if d_sup != float("inf") else 99.0, 2),
        components={
            "tma": st_score, "ema": ema_score, "rsi": rsi_score,
            "adx": adx_score, "htf": htf_score, "sr": sr_score,
            "vol": vol_score, "agreement": agreement,
            "tma_fast": round(float(e_fast.iloc[-1]), 8),
            "tma_mid": round(float(e_mid.iloc[-1]), 8),
            "tma_slow": round(e199_last, 8),
            "rsi_now": round(rsi_now, 1), "adx_now": round(adx_now, 1),
            "atr_pct": round(atr_pct, 3),
            "d_res_atr": round(d_res, 2) if d_res != float("inf") else 99.0,
            "d_sup_atr": round(d_sup, 2) if d_sup != float("inf") else 99.0,
        },
        reason=_explain(side, tma_d, ema_d, rsi_d, adx_d, htf_d, sr_d),
        daily_trend=daily_trend,
        adr_value=adr_value,
        adr_pct=adr_pct_out,
        sl_adr=sl_adr,
        tp_adr=tp_adr,
    )


def _grade_for(score: float, side: str) -> str:
    if side == "NEUTRAL": return "REJECT"
    if score >= 90:       return "A+"
    if score >= 80:       return "A"
    if score >= 65:       return "B"
    if score >= 50:       return "C"
    return "REJECT"


def _explain(side: str, st: int, ema_: int, rsi_: int, adx_: int,
             htf_: int, sr_: int) -> str:
    bits = []
    if st  != 0: bits.append(f"TMA{'+' if st  > 0 else '-'}")
    if ema_!= 0: bits.append(f"EMA199{'+' if ema_> 0 else '-'}")
    if rsi_!= 0: bits.append(f"RSI{'+' if rsi_> 0 else '-'}")
    if adx_!= 0: bits.append(f"ADX{'+' if adx_> 0 else '-'}")
    if htf_!= 0: bits.append(f"HTF{'+' if htf_> 0 else '-'}")
    if sr_ != 0: bits.append(f"SR{'+' if sr_ > 0 else '-'}")
    return f"{side}: " + " ".join(bits) if bits else side
