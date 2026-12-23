"""
Orderflow payloads for the desk Flow module: bar delta, CVD series, liquidation bands.

Read-only public REST. Does not feed ``compute_signal`` or ``W_*``.
Liquidation **heatmap** bands are either realized (Binance force orders) or
model-estimated (OI + leverage assumptions) — label clearly in payloads.
"""
from __future__ import annotations

import logging
from typing import Any

import pandas as pd

from .exchange_clients import ExchangeClient
from .market_data_cache import as_binance_client
from .flow_metrics import _load_bars, flow_row_for_symbol

logger = logging.getLogger(__name__)

DEFAULT_LEVERAGES = (5, 10, 20, 50)


def cvd_series(delta: pd.Series) -> pd.Series:
    return delta.cumsum()


def _series_from_delta(df: pd.DataFrame, delta: pd.Series) -> list[dict[str, Any]]:
    if df.empty or delta.empty:
        return []
    cvd = cvd_series(delta)
    out: list[dict[str, Any]] = []
    for ts in df.index:
        if ts not in delta.index:
            continue
        out.append({
            "t": int(ts.timestamp() * 1000),
            "close": float(df.at[ts, "close"]),
            "delta": float(delta.at[ts]),
            "cvd": float(cvd.at[ts]),
        })
    return out


async def _binance_force_orders(client: BinanceClient, symbol: str, limit: int = 100) -> list[dict[str, Any]]:
    sym = symbol.upper().replace(".P", "")
    url = f"{client.BASE}/fapi/v1/forceOrders"
    params = {"symbol": sym, "limit": min(limit, 100)}
    s = await client._s()
    async with s.get(url, params=params) as resp:
        if resp.status >= 400:
            return []
        rows = await resp.json()
    if not isinstance(rows, list):
        return []
    events: list[dict[str, Any]] = []
    for row in rows:
        try:
            side = str(row.get("side") or "")
            px = float(row.get("averagePrice") or row.get("price") or 0)
            qty = float(row.get("executedQty") or row.get("origQty") or 0)
            if px <= 0 or qty <= 0:
                continue
            events.append({
                "price": px,
                "qty": qty,
                "notional_usd": px * qty,
                "side": side,
                "time_ms": int(row.get("time") or 0),
            })
        except (TypeError, ValueError):
            continue
    return events


def bucket_liquidations(
    events: list[dict[str, Any]],
    mark: float,
    *,
    bin_pct: float = 0.35,
    max_bins: int = 24,
) -> list[dict[str, Any]]:
    """Aggregate realized liquidations into price bins around *mark*."""
    if not events or mark <= 0:
        return []
    step = mark * (bin_pct / 100.0)
    if step <= 0:
        return []
    buckets: dict[int, dict[str, Any]] = {}
    for ev in events:
        px = float(ev["price"])
        idx = int(round((px - mark) / step))
        rec = buckets.setdefault(idx, {
            "price_mid": mark + idx * step,
            "long_liq_usd": 0.0,
            "short_liq_usd": 0.0,
            "count": 0,
            "source": "realized",
        })
        usd = float(ev.get("notional_usd") or 0)
        side = str(ev.get("side") or "").upper()
        # Force order side is the **taker** closing direction; SELL often = long liquidated.
        if side == "SELL":
            rec["long_liq_usd"] += usd
        elif side == "BUY":
            rec["short_liq_usd"] += usd
        else:
            rec["long_liq_usd"] += usd * 0.5
            rec["short_liq_usd"] += usd * 0.5
        rec["count"] += 1
    keys = sorted(buckets.keys(), key=lambda k: abs(k))[:max_bins]
    keys.sort()
    return [buckets[k] for k in keys]


def estimate_liquidation_bands(
    mark: float,
    oi_notional_usd: float | None,
    *,
    leverages: tuple[int, ...] = DEFAULT_LEVERAGES,
    oi_share: float = 0.25,
) -> list[dict[str, Any]]:
    """Model v0: spread a fraction of OI notional at inverse-leverage distances.

    This is **not** exchange truth — same class as CoinGlass model-1 maps.
    """
    if mark <= 0 or not oi_notional_usd or oi_notional_usd <= 0:
        return []
    slice_usd = oi_notional_usd * oi_share / max(len(leverages), 1)
    bands: list[dict[str, Any]] = []
    for lev in leverages:
        if lev < 2:
            continue
        move = 1.0 / lev
        long_px = mark * (1.0 - move)
        short_px = mark * (1.0 + move)
        bands.append({
            "price_mid": long_px,
            "long_liq_usd": slice_usd,
            "short_liq_usd": 0.0,
            "leverage_assumed": lev,
            "source": "model_v0",
        })
        bands.append({
            "price_mid": short_px,
            "long_liq_usd": 0.0,
            "short_liq_usd": slice_usd,
            "leverage_assumed": lev,
            "source": "model_v0",
        })
    bands.sort(key=lambda b: float(b["price_mid"]))
    return bands


async def build_orderflow_payload(
    client: ExchangeClient,
    symbol: str,
    *,
    timeframe: str = "4h",
    limit: int = 48,
    mark: float | None = None,
) -> dict[str, Any]:
    """Bar delta + cumulative CVD + OI context + liquidation band layer."""
    sym = symbol.upper().replace(".P", "")
    row = await flow_row_for_symbol(client, sym, timeframe=timeframe, limit=limit)
    df, delta, delta_src = await _load_bars(client, sym, timeframe, limit)
    series = _series_from_delta(df, delta)
    last_mark = mark
    if last_mark is None and not df.empty:
        last_mark = float(df["close"].iloc[-1])
    elif last_mark is None:
        last_mark = float(row.get("close") or 0)

    realized: list[dict[str, Any]] = []
    liq_source = "unavailable"
    binance = as_binance_client(client)
    if (
        binance is not None
        and not binance.is_rate_limited()
        and last_mark
        and last_mark > 0
    ):
        try:
            realized = await _binance_force_orders(binance, sym)
            liq_source = "binance_force_orders"
        except Exception as exc:
            logger.warning("forceOrders %s: %s", sym, exc)

    bands = bucket_liquidations(realized, last_mark) if realized else []
    if not bands and last_mark and last_mark > 0:
        oi = row.get("open_interest")
        # OI is in contracts; rough USD = contracts * mark
        oi_usd = float(oi) * last_mark if oi is not None else None
        bands = estimate_liquidation_bands(last_mark, oi_usd)
        liq_source = "model_v0" if bands else liq_source

    realized_usd = sum(float(e.get("notional_usd") or 0) for e in realized)

    return {
        "places_orders": False,
        "symbol": sym,
        "timeframe": timeframe,
        "data_source": client.name,
        "delta_source": delta_src,
        "mark_price": last_mark,
        "open_interest": row.get("open_interest"),
        "oi_change_pct": row.get("oi_change_pct"),
        "bar_delta": row.get("bar_delta"),
        "cvd_slope": row.get("cvd_slope"),
        "funding_rate": row.get("funding_rate"),
        "series": series,
        "liquidation_map": {
            "bands": bands,
            "realized_event_count": len(realized),
            "realized_notional_usd": realized_usd,
            "source": liq_source,
            "disclaimer": (
                "Bands are realized force-liquidations (Binance) or model_v0 (OI/leverage). "
                "Not tick-accurate heatmaps. Manual context only."
            ),
        },
        "glossary": {
            "delta": "Per-bar aggressive buy minus sell (taker on Binance; OHLC proxy elsewhere).",
            "cvd": "Cumulative volume delta over returned closed bars.",
            "open_interest": "Outstanding contracts from venue REST.",
            "liquidation_map": "Price bins of liq notional — realized and/or estimated clusters.",
        },
    }