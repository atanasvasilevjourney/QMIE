"""Async scheduler: sleep until next UTC candle close + buffer, then scan."""

from __future__ import annotations

import argparse
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from crypto_vol_scanner.config import ScannerSettings, settings as default_settings
from crypto_vol_scanner.data_fetcher import DataFetcher
from crypto_vol_scanner.scanner_engine import filter_universe_by_volume, scan_universe_frames

logger = logging.getLogger(__name__)

TIMEFRAME_SECONDS: dict[str, int] = {
    "1m": 60,
    "3m": 180,
    "5m": 300,
    "15m": 900,
    "30m": 1800,
    "1h": 3600,
    "2h": 7200,
    "4h": 14400,
    "6h": 21600,
    "12h": 43200,
    "1d": 86400,
}


def timeframe_to_seconds(tf: str) -> int:
    if tf in TIMEFRAME_SECONDS:
        return TIMEFRAME_SECONDS[tf]
    if tf.endswith("m"):
        return int(tf[:-1]) * 60
    if tf.endswith("h"):
        return int(tf[:-1]) * 3600
    if tf.endswith("d"):
        return int(tf[:-1]) * 86400
    raise ValueError(f"unsupported timeframe: {tf}")


def seconds_until_next_boundary(tf: str, buffer_seconds: float, now: datetime | None = None) -> float:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    period = timeframe_to_seconds(tf)
    epoch = int(now.timestamp())
    next_close = ((epoch // period) + 1) * period
    sleep_s = next_close - epoch + buffer_seconds
    return max(sleep_s, buffer_seconds)


async def run_scan_once(cfg: ScannerSettings | None = None) -> list:
    cfg = cfg or default_settings
    async with DataFetcher(cfg) as fetcher:
        tickers = await fetcher.fetch_tickers()
        symbols = filter_universe_by_volume(tickers, cfg)
        logger.info("universe %s symbols after volume filter", len(symbols))
        scan_frames = await fetcher.fetch_many_ohlcv(symbols, cfg.scan_timeframe)
        daily_frames = await fetcher.fetch_many_ohlcv(symbols, cfg.daily_timeframe)
        signals = scan_universe_frames(
            scan_frames,
            timeframe=cfg.scan_timeframe,
            daily_frames=daily_frames,
            cfg=cfg,
        )
        for sig in signals:
            logger.info(
                "SIGNAL %s %s %s regime=%s warning=%s",
                sig.symbol,
                sig.signal_type.value,
                sig.timestamp_utc.isoformat(),
                sig.regime.value,
                sig.correlated_market_warning,
            )
        return signals


async def scheduler_loop(cfg: ScannerSettings | None = None) -> None:
    cfg = cfg or default_settings
    while True:
        sleep_s = seconds_until_next_boundary(
            cfg.scan_timeframe,
            cfg.scheduler_boundary_buffer_seconds,
        )
        logger.info("sleeping %.2fs until post-close scan", sleep_s)
        await asyncio.sleep(sleep_s)
        try:
            await run_scan_once(cfg)
        except Exception:
            logger.exception("scan cycle failed")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description="crypto_vol_scanner")
    parser.add_argument("--once", action="store_true", help="run a single scan and exit")
    args = parser.parse_args()
    if args.once:
        asyncio.run(run_scan_once())
    else:
        asyncio.run(scheduler_loop())


if __name__ == "__main__":
    main()