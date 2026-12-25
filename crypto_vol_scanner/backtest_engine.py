"""Bar-by-bar backtest: closed-bar signals, next-bar open entries, intrabar stop/TP."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
import pandas as pd

from crypto_vol_scanner.config import ScannerSettings, settings as default_settings
from crypto_vol_scanner.indicators import compute_indicator_frame
from crypto_vol_scanner.models import SignalType
from crypto_vol_scanner.scanner_engine import (
    _build_trade_plan,
    classify_regime,
    evaluate_bar_signals,
)

ExitReason = Literal["stop", "tp1", "tp2", "end_of_data"]

LONG_VOL_BREAKOUT_SIGNALS = frozenset(
    {SignalType.LONG_VOL_LONG, SignalType.LONG_VOL_SHORT},
)


@dataclass
class BacktestTrade:
    symbol: str
    signal_type: SignalType
    signal_ts: pd.Timestamp
    entry_ts: pd.Timestamp
    exit_ts: pd.Timestamp
    entry_price: float
    exit_price: float
    stop_loss: float
    take_profit_1: float
    direction: Literal["long", "short"]
    exit_reason: ExitReason
    bars_held: int
    r_multiple: float
    pnl_usd: float


def _warmup_bars(cfg: ScannerSettings) -> int:
    return max(
        cfg.donchian_period + 2,
        cfg.atr_period * 3,
        cfg.rvol_period + 2,
        cfg.vol_ratio_atr_sma_period + cfg.atr_period + 5,
        cfg.adr_lookback_days + 5,
        80,
    )


def simulate_symbol(
    symbol: str,
    ohlcv: pd.DataFrame,
    *,
    daily_ohlcv: pd.DataFrame | None = None,
    cfg: ScannerSettings | None = None,
    one_position: bool = True,
    signal_types: frozenset[SignalType] | None = None,
) -> list[BacktestTrade]:
    cfg = cfg or default_settings
    frame = compute_indicator_frame(ohlcv, daily_ohlcv, cfg)
    if len(frame) < _warmup_bars(cfg) + 2:
        return []

    trades: list[BacktestTrade] = []
    in_pos = False
    plan = None
    sig_type: SignalType | None = None
    signal_ts: pd.Timestamp | None = None
    entry_i = 0
    entry_px = 0.0
    direction: Literal["long", "short"] = "long"
    stop = tp1 = tp2 = 0.0
    risk_usd = cfg.risk_per_trade_usd

    start = _warmup_bars(cfg)
    idx = frame.index

    for i in range(start, len(frame) - 1):
        row = frame.iloc[i]
        if not in_pos:
            regime = classify_regime(row, cfg)
            hits = evaluate_bar_signals(row, regime, cfg)
            if signal_types is not None:
                hits = [h for h in hits if h in signal_types]
            if not hits:
                continue
            st = hits[0]
            if not np.isfinite(row["atr_14"]):
                continue
            plan = _build_trade_plan(st, row, cfg)
            sig_type = st
            signal_ts = idx[i]
            entry_i = i + 1
            entry_px = float(frame.iloc[entry_i]["open"])
            direction = plan.direction
            stop = plan.stop_loss
            tp1 = plan.take_profit_1
            tp2 = plan.take_profit_2 or plan.take_profit_1
            in_pos = True
            if one_position:
                continue
        else:
            bar = frame.iloc[i]
            hi, lo = float(bar["high"]), float(bar["low"])
            exit_px: float | None = None
            reason: ExitReason | None = None

            if direction == "long":
                if lo <= stop:
                    exit_px, reason = stop, "stop"
                elif hi >= tp1:
                    exit_px, reason = tp1, "tp1"
            else:
                if hi >= stop:
                    exit_px, reason = stop, "stop"
                elif lo <= tp1:
                    exit_px, reason = tp1, "tp1"

            if exit_px is not None and reason is not None:
                risk_per = max(abs(entry_px - stop), 1e-12)
                if direction == "long":
                    r_mult = (exit_px - entry_px) / risk_per
                else:
                    r_mult = (entry_px - exit_px) / risk_per
                pnl = r_mult * risk_usd
                trades.append(
                    BacktestTrade(
                        symbol=symbol,
                        signal_type=sig_type or SignalType.LONG_VOL_LONG,
                        signal_ts=signal_ts or idx[entry_i],
                        entry_ts=idx[entry_i],
                        exit_ts=idx[i],
                        entry_price=entry_px,
                        exit_price=exit_px,
                        stop_loss=stop,
                        take_profit_1=tp1,
                        direction=direction,
                        exit_reason=reason,
                        bars_held=i - entry_i + 1,
                        r_multiple=r_mult,
                        pnl_usd=pnl,
                    )
                )
                in_pos = False
                plan = None
                sig_type = None

    if in_pos and plan is not None:
        last = frame.iloc[-1]
        exit_px = float(last["close"])
        risk_per = max(abs(entry_px - stop), 1e-12)
        if direction == "long":
            r_mult = (exit_px - entry_px) / risk_per
        else:
            r_mult = (entry_px - exit_px) / risk_per
        trades.append(
            BacktestTrade(
                symbol=symbol,
                signal_type=sig_type or SignalType.LONG_VOL_LONG,
                signal_ts=signal_ts or idx[entry_i],
                entry_ts=idx[entry_i],
                exit_ts=idx[-1],
                entry_price=entry_px,
                exit_price=exit_px,
                stop_loss=stop,
                take_profit_1=tp1,
                direction=direction,
                exit_reason="end_of_data",
                bars_held=len(frame) - 1 - entry_i,
                r_multiple=r_mult,
                pnl_usd=r_mult * risk_usd,
            )
        )
    return trades


@dataclass
class BacktestSummary:
    trades: int
    win_rate: float
    total_r: float
    total_pnl_usd: float
    avg_r: float
    max_consecutive_losses: int


def summarize_trades(trades: list[BacktestTrade]) -> BacktestSummary:
    if not trades:
        return BacktestSummary(0, 0.0, 0.0, 0.0, 0.0, 0)
    rs = [t.r_multiple for t in trades]
    wins = sum(1 for r in rs if r > 0)
    streak = max_streak = 0
    for r in rs:
        if r <= 0:
            streak += 1
            max_streak = max(max_streak, streak)
        else:
            streak = 0
    total_r = float(np.sum(rs))
    total_pnl = float(np.sum(t.pnl_usd for t in trades))
    return BacktestSummary(
        trades=len(trades),
        win_rate=wins / len(trades),
        total_r=total_r,
        total_pnl_usd=total_pnl,
        avg_r=total_r / len(trades),
        max_consecutive_losses=max_streak,
    )


def load_ohlcv_csv(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    if "timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        df = df.set_index("timestamp")
    elif "datetime" in df.columns:
        df["datetime"] = pd.to_datetime(df["datetime"], utc=True)
        df = df.set_index("datetime")
    cols = ["open", "high", "low", "close", "volume"]
    return df[cols].astype(float).sort_index()