"""Multi-stage universe filter, regime gate, and signal evaluation."""

from __future__ import annotations

from datetime import datetime, timezone
import numpy as np
import pandas as pd

from crypto_vol_scanner.config import ScannerSettings, settings as default_settings
from crypto_vol_scanner.indicators import compute_indicator_frame
from crypto_vol_scanner.models import (
    IndicatorSnapshot,
    ScannerSignal,
    SignalType,
    TradePlan,
    VolRegime,
)


def _is_excluded_symbol(symbol: str, cfg: ScannerSettings) -> bool:
    """Drop stablecoin / peg duplicates (e.g. BTC/USDC:USDC)."""
    upper = symbol.upper()
    for alias in cfg.excluded_quote_aliases:
        if alias in upper and alias != cfg.quote_currency:
            return True
    base = upper.split("/")[0] if "/" in upper else upper.replace(":USDT", "")
    for alias in cfg.excluded_quote_aliases:
        if base == alias or base.endswith(alias):
            return True
    return False


def filter_universe_by_volume(
    tickers: dict[str, dict],
    cfg: ScannerSettings | None = None,
) -> list[str]:
    cfg = cfg or default_settings
    out: list[str] = []
    for symbol, t in tickers.items():
        if _is_excluded_symbol(symbol, cfg):
            continue
        if not symbol.endswith(f":{cfg.quote_currency}") and f"/{cfg.quote_currency}" not in symbol:
            continue
        qv = t.get("quoteVolume") or t.get("info", {}).get("quoteVolume")
        if qv is None:
            base_vol = float(t.get("baseVolume") or 0)
            last = float(t.get("last") or t.get("close") or 0)
            qv = base_vol * last
        else:
            qv = float(qv)
        if qv >= cfg.min_quote_volume_usd:
            out.append(symbol)
    return sorted(out)


def classify_regime(row: pd.Series, cfg: ScannerSettings) -> VolRegime:
    vol_ratio = float(row.get("vol_ratio", np.nan))
    adr_used = float(row.get("adr_used_pct", np.nan))
    adx_d = float(row.get("adx_14_daily", row.get("adx_14", np.nan)))

    if (
        np.isfinite(vol_ratio)
        and np.isfinite(adr_used)
        and vol_ratio > cfg.vol_ratio_long_min
        and adr_used < cfg.adr_used_long_vol_max
    ):
        return VolRegime.LONG_VOL_REGIME

    short_vol = (np.isfinite(vol_ratio) and vol_ratio < cfg.vol_ratio_short_max) or (
        np.isfinite(adr_used) and adr_used > cfg.adr_used_short_vol_min
    )
    if short_vol and np.isfinite(adx_d) and adx_d < cfg.adx_short_vol_max:
        return VolRegime.SHORT_VOL_REGIME

    return VolRegime.NEUTRAL


def _row_snapshot(row: pd.Series) -> IndicatorSnapshot:
    return IndicatorSnapshot(
        close=float(row["close"]),
        high=float(row["high"]),
        low=float(row["low"]),
        volume=float(row["volume"]),
        dc_upper=float(row["dc_upper"]),
        dc_lower=float(row["dc_lower"]),
        dc_mid=float(row["dc_mid"]),
        dc_width_norm=float(row["dc_width_norm"]),
        vwap=float(row["vwap"]),
        vwap_upper_1=float(row["vwap_upper_1"]),
        vwap_lower_1=float(row["vwap_lower_1"]),
        vwap_upper_2=float(row["vwap_upper_2"]),
        vwap_lower_2=float(row["vwap_lower_2"]),
        vwap_zscore=float(row["vwap_zscore"]),
        atr_14=float(row["atr_14"]),
        adx_14=float(row.get("adx_14_daily", row["adx_14"])),
        vol_ratio=float(row["vol_ratio"]),
        adr_used_pct=float(row["adr_used_pct"]),
        rvol=float(row["rvol"]),
        clv=float(row["clv"]),
    )


def _build_trade_plan(
    signal_type: SignalType,
    row: pd.Series,
    cfg: ScannerSettings,
) -> TradePlan:
    entry = float(row["close"])
    atr_v = float(row["atr_14"])
    risk_usd = cfg.risk_per_trade_usd

    if signal_type in (SignalType.LONG_VOL_LONG, SignalType.SHORT_VOL_FADE_LONG):
        direction = "long"
    else:
        direction = "short"

    if signal_type == SignalType.LONG_VOL_LONG:
        stop = entry - cfg.long_vol_stop_atr_mult * atr_v
        risk_per = entry - stop
        tp1 = entry + cfg.long_vol_target_r * risk_per
        tp2 = None
        trail = float(row["dc_mid"])
    elif signal_type == SignalType.LONG_VOL_SHORT:
        stop = entry + cfg.long_vol_stop_atr_mult * atr_v
        risk_per = stop - entry
        tp1 = entry - cfg.long_vol_target_r * risk_per
        tp2 = None
        trail = float(row["dc_mid"])
    elif signal_type == SignalType.SHORT_VOL_FADE_SHORT:
        wick = float(row["high"])
        stop = wick + cfg.short_vol_stop_atr_mult * atr_v
        risk_per = stop - entry
        tp1 = float(row["vwap"])
        tp2 = float(row["vwap_lower_1"])
        trail = None
    else:  # SHORT_VOL_FADE_LONG
        wick = float(row["low"])
        stop = wick - cfg.short_vol_stop_atr_mult * atr_v
        risk_per = entry - stop
        tp1 = float(row["vwap"])
        tp2 = float(row["vwap_upper_1"])
        trail = None

    risk_per = max(risk_per, 1e-12)
    units = risk_usd / risk_per
    return TradePlan(
        direction=direction,
        entry_price=entry,
        stop_loss=stop,
        take_profit_1=tp1,
        take_profit_2=tp2,
        trail_reference=trail,
        risk_per_share=risk_per,
        reward_r_multiple=cfg.long_vol_target_r
        if signal_type in (SignalType.LONG_VOL_LONG, SignalType.LONG_VOL_SHORT)
        else 1.0,
        position_size_units=units,
        notional_usd=units * entry,
        risk_usd=risk_usd,
    )


def evaluate_bar_signals(
    row: pd.Series,
    regime: VolRegime,
    cfg: ScannerSettings,
) -> list[SignalType]:
    if regime == VolRegime.NEUTRAL:
        return []

    c = float(row["close"])
    h = float(row["high"])
    l = float(row["low"])
    rvol = float(row["rvol"])
    clv = float(row["clv"])
    dc_u, dc_l = float(row["dc_upper"]), float(row["dc_lower"])
    v_u1, v_l1 = float(row["vwap_upper_1"]), float(row["vwap_lower_1"])
    v_u2, v_l2 = float(row["vwap_upper_2"]), float(row["vwap_lower_2"])

    hits: list[SignalType] = []
    if regime == VolRegime.LONG_VOL_REGIME:
        if c > dc_u and c > v_u1 and rvol >= cfg.long_vol_rvol_min and clv >= cfg.long_vol_clv_long_min:
            hits.append(SignalType.LONG_VOL_LONG)
        if c < dc_l and c < v_l1 and rvol >= cfg.long_vol_rvol_min and clv <= cfg.long_vol_clv_short_max:
            hits.append(SignalType.LONG_VOL_SHORT)
    elif regime == VolRegime.SHORT_VOL_REGIME:
        if (
            h >= dc_u
            and h >= v_u2
            and c < dc_u
            and rvol < cfg.short_vol_rvol_max
        ):
            hits.append(SignalType.SHORT_VOL_FADE_SHORT)
        if (
            l <= dc_l
            and l <= v_l2
            and c > dc_l
            and rvol < cfg.short_vol_rvol_max
        ):
            hits.append(SignalType.SHORT_VOL_FADE_LONG)
    return hits


def scan_symbol_ohlcv(
    symbol: str,
    ohlcv: pd.DataFrame,
    *,
    timeframe: str,
    daily_ohlcv: pd.DataFrame | None = None,
    cfg: ScannerSettings | None = None,
    bar_index: int = -1,
) -> list[ScannerSignal]:
    cfg = cfg or default_settings
    frame = compute_indicator_frame(ohlcv, daily_ohlcv, cfg)
    row = frame.iloc[bar_index]
    needed = (
        "close",
        "high",
        "low",
        "volume",
        "dc_upper",
        "dc_lower",
        "vwap_upper_1",
        "vwap_lower_1",
        "vwap_upper_2",
        "vwap_lower_2",
        "atr_14",
        "vol_ratio",
        "adr_used_pct",
        "adx_14_daily",
        "rvol",
        "clv",
        "vwap",
        "vwap_zscore",
        "dc_mid",
        "dc_width_norm",
        "adx_14",
    )
    if not all(np.isfinite(float(row[c])) for c in needed if c in row.index):
        return []

    regime = classify_regime(row, cfg)
    types = evaluate_bar_signals(row, regime, cfg)
    ts = frame.index[bar_index]
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    else:
        ts = ts.astimezone(timezone.utc)

    snap = _row_snapshot(row)
    return [
        ScannerSignal(
            timestamp_utc=ts.to_pydatetime() if hasattr(ts, "to_pydatetime") else ts,
            symbol=symbol,
            timeframe=timeframe,
            signal_type=st,
            regime=regime,
            indicators=snap,
            trade=_build_trade_plan(st, row, cfg),
        )
        for st in types
    ]


def apply_correlation_warnings(
    signals: list[ScannerSignal],
    cfg: ScannerSettings | None = None,
) -> list[ScannerSignal]:
    """Flag batches with >5 triggers on the same candle timestamp."""
    cfg = cfg or default_settings
    if len(signals) <= cfg.correlated_trigger_threshold:
        return signals

    by_ts: dict[datetime, list[ScannerSignal]] = {}
    for sig in signals:
        by_ts.setdefault(sig.timestamp_utc, []).append(sig)

    updated: list[ScannerSignal] = []
    for ts, batch in by_ts.items():
        if len(batch) <= cfg.correlated_trigger_threshold:
            updated.extend(batch)
            continue

        long_vol = [s for s in batch if s.signal_type in (SignalType.LONG_VOL_LONG, SignalType.LONG_VOL_SHORT)]
        short_vol = [
            s
            for s in batch
            if s.signal_type in (SignalType.SHORT_VOL_FADE_LONG, SignalType.SHORT_VOL_FADE_SHORT)
        ]
        neutral = [s for s in batch if s not in long_vol and s not in short_vol]

        for group, key_fn in (
            (long_vol, lambda s: s.indicators.rvol),
            (short_vol, lambda s: abs(s.indicators.vwap_zscore)),
        ):
            if len(group) <= cfg.correlated_trigger_threshold:
                updated.extend(group)
                continue
            ranked = sorted(group, key=key_fn, reverse=True)
            for rank, sig in enumerate(ranked, start=1):
                updated.append(
                    sig.model_copy(
                        update={
                            "correlated_market_warning": True,
                            "correlated_batch_rank": rank,
                        }
                    )
                )
        updated.extend(neutral)
    return updated


def scan_universe_frames(
    symbol_frames: dict[str, pd.DataFrame],
    *,
    timeframe: str,
    daily_frames: dict[str, pd.DataFrame] | None = None,
    cfg: ScannerSettings | None = None,
) -> list[ScannerSignal]:
    cfg = cfg or default_settings
    daily_frames = daily_frames or {}
    all_sigs: list[ScannerSignal] = []
    for symbol, ohlcv in symbol_frames.items():
        all_sigs.extend(
            scan_symbol_ohlcv(
                symbol,
                ohlcv,
                timeframe=timeframe,
                daily_ohlcv=daily_frames.get(symbol),
                cfg=cfg,
            )
        )
    return apply_correlation_warnings(all_sigs, cfg)