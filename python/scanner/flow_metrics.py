"""
Bar-close flow context for the desk Flow module (OI + bar-CVD).

Read-only public REST. Does not feed ``compute_signal`` or ``W_*``.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import numpy as np
import pandas as pd

from .exchange_clients import BybitClient, ExchangeClient, OkxClient, _okx_inst
from .market_data_cache import as_binance_client
from .flow_ideas import flow_ideas
from .flow_profile import tpo_profile, volume_profile

VIEWS = ("combo", "oi", "cvd", "vp", "tpo", "funding")

logger = logging.getLogger(__name__)


def _ohlc_proxy_delta(df: pd.DataFrame) -> pd.Series:
    hl = (df["high"] - df["low"]).replace(0, np.nan)
    buy = df["volume"] * (df["close"] - df["low"]) / hl
    return buy - (df["volume"] - buy)


def _cvd_slope(delta: pd.Series, lookback: int = 6) -> float | None:
    if delta.empty:
        return None
    cvd = delta.cumsum()
    if len(cvd) < 2:
        return None
    n = min(lookback, len(cvd))
    return float(cvd.iloc[-1] - cvd.iloc[-n])


async def _binance_oi(client: BinanceClient, symbol: str) -> tuple[float | None, float | None]:
    sym = symbol.upper().replace(".P", "")
    s = await client._s()
    oi_now: float | None = None
    url = f"{client.BASE}/fapi/v1/openInterest"
    async with s.get(url, params={"symbol": sym}) as resp:
        if resp.status == 200:
            row = await resp.json()
            try:
                oi_now = float(row.get("openInterest") or 0)
            except (TypeError, ValueError):
                oi_now = None
    oi_chg: float | None = None
    hist_url = f"{client.BASE}/futures/data/openInterestHist"
    async with s.get(hist_url, params={"symbol": sym, "period": "4h", "limit": 2}) as resp:
        if resp.status == 200:
            rows = await resp.json()
            if isinstance(rows, list) and len(rows) >= 2:
                try:
                    a = float(rows[-2].get("sumOpenInterest") or 0)
                    b = float(rows[-1].get("sumOpenInterest") or 0)
                    if a > 0:
                        oi_chg = (b - a) / a * 100.0
                except (TypeError, ValueError, KeyError):
                    pass
    return oi_now, oi_chg


async def _okx_oi(client: OkxClient, symbol: str) -> tuple[float | None, float | None]:
    inst = _okx_inst(symbol)
    s = await client._s()
    url = f"{client.BASE}/api/v5/public/open-interest"
    params = {"instType": "SWAP", "instId": inst}
    async with s.get(url, params=params) as resp:
        if resp.status >= 400:
            return None, None
        payload = await resp.json()
    if str(payload.get("code")) != "0":
        return None, None
    rows = payload.get("data") or []
    if not rows:
        return None, None
    try:
        oi_now = float(rows[0].get("oi") or 0)
    except (TypeError, ValueError):
        return None, None
    return oi_now, None


async def _bybit_oi(client: BybitClient, symbol: str) -> tuple[float | None, float | None]:
    sym = symbol.upper().replace(".P", "")
    s = await client._s()
    url = f"{client.BASE}/v5/market/open-interest"
    params = {"category": "linear", "symbol": sym, "intervalTime": "4h", "limit": 2}
    async with s.get(url, params=params) as resp:
        if resp.status >= 400:
            return None, None
        payload = await resp.json()
    if payload.get("retCode") != 0:
        return None, None
    rows = list(reversed(payload.get("result", {}).get("list", []) or []))
    if not rows:
        return None, None
    try:
        oi_now = float(rows[-1].get("openInterest") or 0)
    except (TypeError, ValueError):
        return None, None
    oi_chg = None
    if len(rows) >= 2:
        try:
            a = float(rows[-2].get("openInterest") or 0)
            b = float(rows[-1].get("openInterest") or 0)
            if a > 0:
                oi_chg = (b - a) / a * 100.0
        except (TypeError, ValueError):
            pass
    return oi_now, oi_chg


async def _load_bars(
    client: ExchangeClient,
    symbol: str,
    timeframe: str,
    limit: int,
) -> tuple[pd.DataFrame, pd.Series, str]:
    """Closed bars plus a delta series. ``delta_source`` is taker or proxy."""
    sym = symbol.upper().replace(".P", "")
    binance = as_binance_client(client)
    if binance is not None and not binance.is_rate_limited():
        from . import exchange_clients as ec

        tf = ec._BINANCE_TF.get(timeframe.lower())
        if tf is None:
            return pd.DataFrame(), pd.Series(dtype=float), "taker"
        url = f"{binance.BASE}/fapi/v1/klines"
        params = {"symbol": sym, "interval": tf, "limit": min(limit, 1500)}
        s = await binance._s()
        async with s.get(url, params=params) as resp:
            if resp.status >= 400:
                return pd.DataFrame(), pd.Series(dtype=float), "taker"
            data = await resp.json()
        if not data:
            return pd.DataFrame(), pd.Series(dtype=float), "taker"
        df = pd.DataFrame(data, columns=[
            "openTime", "open", "high", "low", "close", "volume", "closeTime",
            "quoteVolume", "trades", "takerBuyBase", "takerBuyQuote", "_ignore",
        ])
        df["openTime"] = pd.to_datetime(df["openTime"], unit="ms", utc=True)
        df.set_index("openTime", inplace=True)
        for c in ("open", "high", "low", "close", "volume", "takerBuyBase"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
        if len(df) > 0:
            df = df.iloc[:-1]
        df = df.dropna(subset=["open", "high", "low", "close", "volume"])
        delta = (2.0 * df["takerBuyBase"] - df["volume"]).dropna()
        return df, delta, "taker"

    df = await client.fetch_klines(sym, timeframe, limit=limit)
    if df.empty:
        return df, pd.Series(dtype=float), "proxy"
    return df, _ohlc_proxy_delta(df).dropna(), "proxy"


def _price_change_pct(df: pd.DataFrame, lookback: int = 6) -> float | None:
    if df.empty or len(df) < 2:
        return None
    n = min(lookback, len(df) - 1)
    prev = float(df["close"].iloc[-1 - n])
    last = float(df["close"].iloc[-1])
    if prev == 0:
        return None
    return (last - prev) / prev * 100.0


def _attach_scores(rows: list[dict[str, Any]]) -> None:
    def z(key: str) -> list[float]:
        vals = np.array([float(r.get(key) or 0.0) for r in rows], dtype=float)
        std = float(vals.std())
        if std < 1e-12:
            return [0.0] * len(rows)
        return list((vals - float(vals.mean())) / std)

    z_oi = z("oi_change_pct")
    z_cvd = z("cvd_slope")
    z_fund = z("funding_rate")
    z_poc = z("dist_to_poc_pct")
    for i, row in enumerate(rows):
        row["flow_score"] = abs(z_oi[i]) + abs(z_cvd[i]) + abs(z_fund[i]) + abs(z_poc[i])


def _sort_rows(rows: list[dict[str, Any]], view: str) -> None:
    key_map = {
        "oi": "oi_change_pct",
        "cvd": "cvd_slope",
        "vp": "dist_to_poc_pct",
        "tpo": "dist_to_tpo_poc_pct",
        "funding": "funding_rate",
    }
    if view == "combo" or view not in key_map:
        rows.sort(key=lambda r: float(r.get("flow_score") or 0), reverse=True)
        return
    key = key_map[view]
    rows.sort(key=lambda r: abs(float(r.get(key) or 0)), reverse=True)


async def flow_row_for_symbol(
    client: ExchangeClient,
    symbol: str,
    *,
    timeframe: str = "4h",
    limit: int = 24,
) -> dict[str, Any]:
    sym = symbol.upper().replace(".P", "")
    binance = as_binance_client(client)
    delta_src = "proxy"
    bar_delta: float | None = None
    cvd_slope: float | None = None
    close: float | None = None
    price_change: float | None = None
    profile: dict[str, Any] = {}
    tpo: dict[str, Any] = {}

    try:
        df, delta, delta_src = await _load_bars(client, sym, timeframe, limit)
        if not df.empty:
            close = float(df["close"].iloc[-1])
            price_change = _price_change_pct(df)
            vp = volume_profile(df)
            if vp:
                profile = vp
            tp = tpo_profile(df)
            if tp:
                tpo = tp
        if not delta.empty:
            bar_delta = float(delta.iloc[-1])
            cvd_slope = _cvd_slope(delta)
    except Exception as exc:
        logger.warning("flow bars %s: %s", sym, exc)

    oi_now: float | None = None
    oi_chg: float | None = None
    try:
        if binance is not None and not binance.is_rate_limited():
            oi_now, oi_chg = await _binance_oi(binance, sym)
        elif binance is not None and binance.has_okx_fallback():
            fallback = binance.okx_fallback_client()
            if fallback is not None:
                oi_now, oi_chg = await _okx_oi(fallback, sym)
        elif isinstance(client, OkxClient):
            oi_now, oi_chg = await _okx_oi(client, sym)
        elif isinstance(client, BybitClient):
            oi_now, oi_chg = await _bybit_oi(client, sym)
    except Exception as exc:
        logger.warning("flow oi %s: %s", sym, exc)

    funding: float | None = None
    try:
        prem = await client.fetch_premium_index(sym)
        funding = float(prem.get("lastFundingRate") or 0)
    except Exception:
        funding = None

    row: dict[str, Any] = {
        "symbol": sym,
        "timeframe": timeframe,
        "close": close,
        "price_change_pct": price_change,
        "open_interest": oi_now,
        "oi_change_pct": oi_chg,
        "bar_delta": bar_delta,
        "cvd_slope": cvd_slope,
        "delta_source": delta_src,
        "funding_rate": funding,
        **profile,
        **tpo,
    }
    row["ideas"] = flow_ideas(row)
    return row


async def build_flow_screener(
    client: ExchangeClient,
    symbols: list[str],
    *,
    timeframe: str = "4h",
    view: str = "combo",
    max_symbols: int = 18,
    concurrency: int = 4,
) -> dict[str, Any]:
    v = (view or "combo").strip().lower()
    if v not in VIEWS:
        v = "combo"
    syms = [s.upper().replace(".P", "") for s in symbols[:max_symbols]]
    sem = asyncio.Semaphore(concurrency)
    rows: list[dict[str, Any]] = []

    async def one(sym: str) -> None:
        async with sem:
            rows.append(await flow_row_for_symbol(client, sym, timeframe=timeframe))

    await asyncio.gather(*(one(s) for s in syms))
    _attach_scores(rows)
    _sort_rows(rows, v)
    return {
        "places_orders": False,
        "data_source": client.name,
        "timeframe": timeframe,
        "view": v,
        "views": list(VIEWS),
        "rows": rows,
        "note": (
            "Pure flow screeners (OI, CVD, volume profile, TPO-lite, funding). "
            "Ideas are manual suggestions. Taker delta on Binance; proxy elsewhere. Never orders."
        ),
    }
