"""Live-style scan: latest closed 1h Donchian break per symbol."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import pandas as pd

from long_vol.donchian_1h.channels import compute_donchian_1h
from long_vol.scan.vol_rank import VolRankRow, rank_by_atr_pct


@dataclass
class Donchian1hScanRow:
    symbol: str
    timestamp: pd.Timestamp
    side: str  # LONG | SHORT | NONE
    close: float
    don_up: float
    don_dn: float
    don_mid: float
    atr_pct: float | None = None
    alert: bool = False


def scan_symbol_1h(df1h: pd.DataFrame, symbol: str) -> Donchian1hScanRow:
    ch = compute_donchian_1h(df1h)
    row = ch.df.iloc[-1]
    ts = ch.df.index[-1]
    side = "NONE"
    alert = False
    if bool(row.get("break_long")):
        side, alert = "LONG", True
    elif bool(row.get("break_short")):
        side, alert = "SHORT", True
    return Donchian1hScanRow(
        symbol=symbol,
        timestamp=ts,
        side=side,
        close=float(row["close"]),
        don_up=float(row["don_up"]) if pd.notna(row["don_up"]) else float("nan"),
        don_dn=float(row["don_dn"]) if pd.notna(row["don_dn"]) else float("nan"),
        don_mid=float(row["don_mid"]) if pd.notna(row["don_mid"]) else float("nan"),
        alert=alert,
    )


def scan_donchian_1h_universe(
    panels_1h: dict[str, pd.DataFrame],
    daily_panels: dict[str, pd.DataFrame] | None = None,
    *,
    top_n_atr: int = 0,
) -> list[dict[str, Any]]:
    rank_map: dict[str, VolRankRow] = {}
    if daily_panels:
        for r in rank_by_atr_pct(daily_panels, top_n=top_n_atr or len(daily_panels)):
            rank_map[r.symbol] = r

    out: list[dict[str, Any]] = []
    for sym, df in panels_1h.items():
        if len(df) < 30:
            continue
        hit = scan_symbol_1h(df, sym)
        d = asdict(hit)
        d["timestamp"] = hit.timestamp.isoformat()
        if sym in rank_map:
            d["atr_pct_daily"] = rank_map[sym].atr_pct
            d["atr_expansion_14d_pct"] = rank_map[sym].atr_expansion_pct
        out.append(d)

    out.sort(
        key=lambda x: (
            0 if x["alert"] else 1,
            -(x.get("atr_pct_daily") or 0),
        ),
    )
    return out