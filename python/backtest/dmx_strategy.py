"""
BTC DMX-style long system: Triple EMA crossovers + MACD (OR combine).

Matches TradingView \"BTC DMX\" inputs from operator screenshot:
  EMA 9 / 70 / 120, MACD 16 / 34 / signal 70, long only, source=close.

Triple-EMA logic follows TEMA-TEMPLATE notebook (vectorbt): buy on ANY pairwise
cross up, sell on ANY pairwise cross down. MACD: classic EMA MACD with entries
on MACD line cross above signal. Combined entries/exits OR across both blocks.

Signals are shifted +1 bar (trade next bar; closed-bar discipline).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
import pandas as pd

from scanner.indicators import ema

CombineMode = Literal["or", "and"]


@dataclass(frozen=True)
class DmxParams:
    ema1: int = 9
    ema2: int = 70
    ema3: int = 120
    macd_fast: int = 16
    macd_slow: int = 34
    macd_signal: int = 70
    combine: CombineMode = "or"
    direction: Literal["long", "short", "both"] = "long"
    fee_bps: float = 5.0
    slippage_bps: float = 5.0


def macd_lines(close: pd.Series, fast: int, slow: int, signal: int) -> tuple[pd.Series, pd.Series, pd.Series]:
    ef = ema(close, fast)
    es = ema(close, slow)
    line = ef - es
    sig = ema(line, signal)
    hist = line - sig
    return line, sig, hist


def _cross_above(a: pd.Series, b: pd.Series) -> pd.Series:
    return (a > b) & (a.shift(1) <= b.shift(1))


def _cross_below(a: pd.Series, b: pd.Series) -> pd.Series:
    return (a < b) & (a.shift(1) >= b.shift(1))


def triple_ema_cross_signals(close: pd.Series, p1: int, p2: int, p3: int) -> tuple[pd.Series, pd.Series]:
    e1 = ema(close, p1)
    e2 = ema(close, p2)
    e3 = ema(close, p3)
    entries = (
        _cross_above(e1, e2) | _cross_above(e1, e3) | _cross_above(e2, e3)
    ).fillna(False)
    exits = (
        _cross_below(e1, e2) | _cross_below(e1, e3) | _cross_below(e2, e3)
    ).fillna(False)
    return entries, exits


def macd_cross_signals(close: pd.Series, fast: int, slow: int, signal: int) -> tuple[pd.Series, pd.Series]:
    line, sig, _ = macd_lines(close, fast, slow, signal)
    entries = _cross_above(line, sig).fillna(False)
    exits = _cross_below(line, sig).fillna(False)
    return entries, exits


def combine_signals(
    tema_e: pd.Series,
    tema_x: pd.Series,
    macd_e: pd.Series,
    macd_x: pd.Series,
    *,
    mode: CombineMode,
) -> tuple[pd.Series, pd.Series]:
    if mode == "or":
        return (tema_e | macd_e).astype(bool), (tema_x | macd_x).astype(bool)
    return (tema_e & macd_e).astype(bool), (tema_x & macd_x).astype(bool)


def signals_from_ohlcv(df: pd.DataFrame, params: DmxParams) -> pd.DataFrame:
    close = df["close"]
    te, tx = triple_ema_cross_signals(close, params.ema1, params.ema2, params.ema3)
    me, mx = macd_cross_signals(close, params.macd_fast, params.macd_slow, params.macd_signal)
    entries, exits = combine_signals(te, tx, me, mx, mode=params.combine)
    # Notebook / TV discipline: act on next bar
    entries = pd.Series(entries.shift(1).to_numpy(dtype=object), index=close.index).fillna(False).astype(bool)
    exits = pd.Series(exits.shift(1).to_numpy(dtype=object), index=close.index).fillna(False).astype(bool)
    line, sig, hist = macd_lines(close, params.macd_fast, params.macd_slow, params.macd_signal)
    return pd.DataFrame(
        {
            "close": close,
            "entry": entries,
            "exit": exits,
            "macd": line,
            "macd_signal": sig,
            "macd_hist": hist,
        },
        index=df.index,
    )


@dataclass
class TradeRow:
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    entry_px: float
    exit_px: float
    bars: int
    pnl_pct: float
    win: bool


def simulate_long_from_signals(
    df: pd.DataFrame,
    sig: pd.DataFrame,
    *,
    fee_bps: float = 5.0,
    slippage_bps: float = 5.0,
) -> tuple[list[TradeRow], pd.Series]:
    """Enter at signal bar close; exit at exit signal close (long only)."""
    fee = (fee_bps + slippage_bps) / 10_000.0
    close = df["close"].to_numpy()
    idx = df.index
    entries = sig["entry"].to_numpy()
    exits = sig["exit"].to_numpy()
    position = 0
    entry_i: int | None = None
    trades: list[TradeRow] = []
    daily_ret = np.zeros(len(df))

    for i in range(1, len(df)):
        if position == 0 and entries[i]:
            position = 1
            entry_i = i
        elif position == 1 and exits[i] and entry_i is not None:
            entry_px = float(close[entry_i])
            exit_px = float(close[i])
            gross = (exit_px - entry_px) / entry_px
            net = gross - 2 * fee
            bars = i - entry_i
            trades.append(
                TradeRow(
                    entry_time=idx[entry_i],
                    exit_time=idx[i],
                    entry_px=entry_px,
                    exit_px=exit_px,
                    bars=bars,
                    pnl_pct=net * 100.0,
                    win=net > 0,
                )
            )
            position = 0
            entry_i = None

        if position == 1 and entry_i is not None and i > entry_i:
            r = close[i] / close[i - 1] - 1.0
            daily_ret[i] = r

    # Mark open trade to last close
    if position == 1 and entry_i is not None:
        entry_px = float(close[entry_i])
        exit_px = float(close[-1])
        gross = (exit_px - entry_px) / entry_px
        net = gross - fee
        trades.append(
            TradeRow(
                entry_time=idx[entry_i],
                exit_time=idx[-1],
                entry_px=entry_px,
                exit_px=exit_px,
                bars=len(df) - 1 - entry_i,
                pnl_pct=net * 100.0,
                win=net > 0,
            )
        )

    equity = pd.Series((1 + pd.Series(daily_ret, index=idx).fillna(0)).cumprod(), index=idx)
    return trades, equity


def summarize_trades(trades: list[TradeRow], equity: pd.Series) -> dict[str, float]:
    if not trades:
        return {
            "trades": 0,
            "win_pct": float("nan"),
            "profit_factor": float("nan"),
            "sharpe": float("nan"),
            "sortino": float("nan"),
            "max_dd_pct": float("nan"),
            "avg_bars": float("nan"),
        }
    wins = [t for t in trades if t.win]
    losses = [t for t in trades if not t.win]
    win_pct = len(wins) / len(trades) * 100.0
    gross_win = sum(t.pnl_pct for t in wins)
    gross_loss = abs(sum(t.pnl_pct for t in losses)) or 1e-9
    pf = gross_win / gross_loss if losses else float("inf")
    rets = equity.pct_change().dropna()
    sharpe = float("nan")
    sortino = float("nan")
    if len(rets) > 30 and rets.std() > 0:
        sharpe = float(np.sqrt(252) * rets.mean() / rets.std())
        down = rets[rets < 0]
        if len(down) and down.std() > 0:
            sortino = float(np.sqrt(252) * rets.mean() / down.std())
    dd = (equity / equity.cummax() - 1).min() * 100.0
    return {
        "trades": len(trades),
        "win_pct": win_pct,
        "profit_factor": pf,
        "sharpe": sharpe,
        "sortino": sortino,
        "max_dd_pct": dd,
        "avg_bars": sum(t.bars for t in trades) / len(trades),
    }