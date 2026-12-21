"""S/D exhaustion + liquidity sweep on the same closed bar (confluence test lane)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pandas as pd

from iskrel_liq.scan import LiqSetup, scan_liq_setup
from iskrel_sd.exhaustion import ExhaustionConfig
from iskrel_sd.scan import SDSetup, scan_sd_setup


@dataclass
class SDLiqComboSetup:
    symbol: str
    timeframe: str
    side: str
    bar_ts: pd.Timestamp
    signal_price: float
    stop_loss: float
    take_profit: float
    sd: SDSetup
    liq: LiqSetup
    reason: str

    @property
    def lane_label(self) -> str:
        return f"Iskrel-SD-Liq-{self.timeframe}"


def _merge_levels(sd: SDSetup, liq: LiqSetup) -> tuple[float, float]:
    """Protective stop from both engines; TP prefers liq wick/pool target."""
    if sd.side == "BUY":
        sl = min(sd.stop_loss, liq.stop_loss)
        tp = liq.take_profit
        if tp <= sd.signal_price:
            tp = sd.take_profit
    else:
        sl = max(sd.stop_loss, liq.stop_loss)
        tp = liq.take_profit
        if tp >= sd.signal_price:
            tp = sd.take_profit
    return round(sl, 8), round(tp, 8)


def scan_sd_liq_combo(
    df: pd.DataFrame,
    *,
    symbol: str,
    timeframe: str,
    htf_df: pd.DataFrame | None = None,
    daily_df: pd.DataFrame | None = None,
    require_sd_exhaustion: bool = True,
    exhaustion_cfg: ExhaustionConfig | None = None,
    sd_tp_rr: float = 2.0,
    liq_require_tema: bool = False,
    **liq_kw,
) -> Optional[SDLiqComboSetup]:
    """Last closed bar must pass Iskrel S/D (exhaustion) and liq sweep, same side."""
    sd = scan_sd_setup(
        df,
        symbol=symbol,
        timeframe=timeframe,
        htf_df=htf_df,
        daily_df=daily_df,
        lane="exhaustion",
        require_exhaustion=require_sd_exhaustion,
        exhaustion_cfg=exhaustion_cfg,
        require_tema=False,
        tp_rr=sd_tp_rr,
    )
    if sd is None:
        return None
    liq = scan_liq_setup(
        df,
        symbol=symbol,
        timeframe=timeframe,
        htf_df=htf_df,
        daily_df=daily_df,
        require_tema=liq_require_tema,
        **liq_kw,
    )
    if liq is None or liq.side != sd.side:
        return None
    sl, tp = _merge_levels(sd, liq)
    reason = (
        f"Combo S/D+liq · {sd.exhaustion_summary or 'zone'} · "
        f"{liq.reason.split('·')[0].strip()} · manual entry only"
    )
    return SDLiqComboSetup(
        symbol=symbol,
        timeframe=timeframe.lower(),
        side=sd.side,
        bar_ts=sd.bar_ts,
        signal_price=sd.signal_price,
        stop_loss=sl,
        take_profit=tp,
        sd=sd,
        liq=liq,
        reason=reason,
    )


def combo_setup_at_bar(
    df: pd.DataFrame,
    bar_i: int,
    *,
    symbol: str,
    timeframe: str,
    htf_df: pd.DataFrame | None = None,
    daily_df: pd.DataFrame | None = None,
    require_sd_exhaustion: bool = True,
    exhaustion_cfg: ExhaustionConfig | None = None,
    sd_tp_rr: float = 2.0,
    liq_window_bars: int = 0,
    **liq_kw,
) -> Optional[SDLiqComboSetup]:
    if bar_i < 100 or bar_i >= len(df):
        return None
    end = min(bar_i + 2, len(df))
    window = df.iloc[:end]
    if len(window) < 2:
        return None
    bar_ts = df.index[bar_i]
    htf_slice = htf_df.loc[:bar_ts] if htf_df is not None and len(htf_df) else None
    daily_slice = daily_df.loc[:bar_ts] if daily_df is not None and len(daily_df) else None

    from iskrel_sd.backtest import sd_setup_at_bar
    from iskrel_liq.scan import liq_setup_at_bar

    sd = sd_setup_at_bar(
        df,
        bar_i,
        symbol=symbol,
        timeframe=timeframe,
        htf_df=htf_df,
        daily_df=daily_df,
        lane="exhaustion",
        require_exhaustion=require_sd_exhaustion,
        exhaustion_cfg=exhaustion_cfg,
        require_tema=False,
        tp_rr=sd_tp_rr,
    )
    if sd is None:
        return None
    from iskrel_liq.scan import liq_setup_at_bar as _liq_at

    liq = None
    lo = max(120, bar_i - max(0, liq_window_bars))
    for j in range(bar_i, lo - 1, -1):
        cand = _liq_at(
            df,
            j,
            symbol=symbol,
            timeframe=timeframe,
            htf_df=htf_slice,
            daily_df=daily_slice,
            require_tema=False,
            **liq_kw,
        )
        if cand is not None and cand.side == sd.side:
            liq = cand
            break
    if liq is None:
        return None
    sl, tp = _merge_levels(sd, liq)
    reason = f"Combo S/D+liq backtest · {sd.side}"
    return SDLiqComboSetup(
        symbol=symbol,
        timeframe=timeframe.lower(),
        side=sd.side,
        bar_ts=bar_ts,
        signal_price=float(sd.signal_price),
        stop_loss=sl,
        take_profit=tp,
        sd=sd,
        liq=liq,
        reason=reason,
    )