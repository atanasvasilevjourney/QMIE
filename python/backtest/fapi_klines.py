"""
REST kline loader for backtests when Binance Vision is missing or partial.
"""
from __future__ import annotations

import logging
import os
from datetime import date, datetime, timezone

import pandas as pd
import requests

logger = logging.getLogger(__name__)

_BINANCE_TF = {
    "1m": "1m", "3m": "3m", "5m": "5m", "15m": "15m", "30m": "30m",
    "1h": "1h", "2h": "2h", "4h": "4h", "6h": "6h", "8h": "8h",
    "12h": "12h", "1d": "1d", "3d": "3d", "1w": "1w",
}

_DEFAULT_FAPI = os.environ.get(
    "BACKTEST_FAPI_BASE", "https://fapi.binance.com"
).rstrip("/")


def _to_ms(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000)


def load_klines_fapi(
    symbol: str,
    tf: str,
    start: date,
    end: date,
    *,
    base_url: str | None = None,
) -> pd.DataFrame:
    """Paginated USDT-M futures klines (closed bars only; drops live candle)."""
    interval = _BINANCE_TF.get(tf.lower())
    if interval is None:
        raise ValueError(f"unsupported tf {tf}")
    root = (base_url or _DEFAULT_FAPI).rstrip("/")
    url = f"{root}/fapi/v1/klines"
    sym = symbol.upper().replace(".P", "")
    start_ms = _to_ms(start)
    end_ms = _to_ms(end) + 86_400_000 - 1

    rows: list[list] = []
    cursor_end = end_ms
    while cursor_end > start_ms:
        params = {
            "symbol": sym,
            "interval": interval,
            "limit": 1500,
            "endTime": cursor_end,
        }
        try:
            resp = requests.get(url, params=params, timeout=30)
            if resp.status_code >= 400:
                logger.warning("fapi klines %s HTTP %s", sym, resp.status_code)
                break
            chunk = resp.json()
        except requests.RequestException as e:
            logger.warning("fapi klines %s failed: %s", sym, e)
            break
        if not chunk:
            break
        rows = chunk + rows
        first_open = int(chunk[0][0])
        if first_open <= start_ms:
            break
        cursor_end = first_open - 1

    if not rows:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])

    df = pd.DataFrame(rows, columns=[
        "openTime", "open", "high", "low", "close", "volume",
        "closeTime", "quoteVolume", "trades", "takerBuyBase",
        "takerBuyQuote", "_ignore",
    ])
    df["openTime"] = pd.to_datetime(df["openTime"].astype("int64"), unit="ms", utc=True)
    df = df.set_index("openTime")
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df[["open", "high", "low", "close", "volume"]].dropna()
    df = df[~df.index.duplicated(keep="first")].sort_index()
    if len(df) > 0:
        df = df.iloc[:-1]
    start_ts = pd.Timestamp(start, tz="UTC")
    end_ts = pd.Timestamp(end, tz="UTC") + pd.Timedelta(days=1) - pd.Timedelta(milliseconds=1)
    return df.loc[start_ts:end_ts]