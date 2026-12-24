"""
QMIE — Scanner Scheduler
========================
Bar-close-aware loop. Per timeframe, fires a scan pass exactly once
per *closed* bar. Avoids the two classic pitfalls:

  1. Re-scanning the same closed bar repeatedly (handled by dispatcher
     dedup, but pointless work).
  2. Scanning mid-bar and getting drift between server and Pine.

Schedule rule:
   For TF with bar size T, the closed-bar boundary is `floor(now / T) * T`.
   We track `last_seen_close[tf]` and only run when it advances.

Concurrency:
   Per pass, we scan all symbols with a Semaphore-bounded asyncio.gather.
   Errors on individual symbols are isolated — one bad ticker does not
   kill the pass.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Optional

from models import Side

from .allocator import AllocConfig, AllocationPlan, allocate
from .dispatcher import SignalDispatcher, trend_start_to_tvsignal
from .exchange_clients import ExchangeClient
from .market_data_cache import as_binance_client
from .radar import (
    RadarConfig,
    RadarSnapshot,
    RadarRow,
    build_snapshot,
    classify_with_recent_setups,
    empty_radar_snapshot,
    format_radar_digest,
    iter_trend_starts,
    unique_trend_starts,
    overlay_recent_expansions,
)
from .signal_engine import ScanResult, Weights, compute_signal
from .symbol_universe import SymbolUniverse

logger = logging.getLogger(__name__)


# Timeframe → seconds
_TF_SECONDS = {
    "1m":60, "3m":180, "5m":300, "15m":900, "30m":1800,
    "1h":3600, "2h":7200, "4h":14400, "6h":21600, "12h":43200,
    "1d":86400, "1w":604800,
}


def _tf_seconds(tf: str) -> int:
    s = _TF_SECONDS.get(tf.lower())
    if s is None:
        raise ValueError(f"Unsupported timeframe {tf}")
    return s


def _last_close_ts(now: float, tf_sec: int) -> int:
    """The unix-second timestamp of the most recent bar boundary at-or-before `now`."""
    return int(now // tf_sec) * tf_sec


# ═══════════════════════════════════════════════════════════════════════
class ScannerScheduler:
    def __init__(
        self,
        *,
        client: ExchangeClient,
        universe: SymbolUniverse,
        dispatcher: SignalDispatcher,
        timeframes: list[str],
        htf_map: dict[str, str],
        weights: Weights = Weights(),
        loop_interval_sec: int = 30,
        max_concurrency: int = 8,
        sig_min_atr_pct: float = 0.10,
        sig_max_atr_pct: float = 8.0,
        sig_min_adx: float = 0.0,
        sig_funding_rate_threshold: float = 0.001,
        alloc_cfg: Optional[AllocConfig] = None,
        radar_cfg: Optional[RadarConfig] = None,
        radar_enabled: bool = True,
        radar_dispatch_trend_start: bool = True,
        radar_max_concurrency: int = 2,
        radar_warmup_delay_sec: int = 45,
        long_vol_enabled: bool = False,
        long_vol_notify: bool = True,
        long_vol_cfg: object | None = None,
        long_vol_kline_limit: int = 400,
        levier_enabled: bool = False,
        levier_notify: bool = True,
        levier_cfg: object | None = None,
        levier_kline_limit: int = 120,
        channel_enabled: bool = False,
        channel_notify: bool = True,
        channel_cfg: object | None = None,
        channel_timeframes: list[str] | None = None,
        channel_modes: tuple[str, ...] = ("breakout", "mean_reversion"),
        channel_kline_limit: int = 300,
        iskrel_sd_enabled: bool = False,
        iskrel_sd_notify: bool = True,
        iskrel_sd_timeframes: list[str] | None = None,
        iskrel_sd_lane: str = "exhaustion",
        iskrel_sd_require_exhaustion: bool = True,
        iskrel_sd_require_tema: bool = False,
        iskrel_sd_min_grade: str = "A",
        iskrel_sd_kline_limit: int = 350,
        iskrel_sd_tp_rr: float = 2.0,
        iskrel_sd_exhaustion_cfg: object | None = None,
        iskrel_liq_enabled: bool = False,
        iskrel_liq_notify: bool = True,
        iskrel_liq_timeframes: list[str] | None = None,
        iskrel_liq_require_tema: bool = False,
        iskrel_liq_min_grade: str = "A",
        iskrel_liq_kline_limit: int = 350,
        iskrel_liq_eq_tol_atr: float = 0.25,
        iskrel_liq_min_touches: int = 2,
        iskrel_liq_penetration_atr: float = 0.12,
        iskrel_liq_impulse_range_atr: float = 0.85,
        iskrel_liq_min_wick_pct: float = 0.30,
        iskrel_liq_min_tp_rr: float = 0.0,
        iskrel_liq_channel_enabled: bool = True,
        iskrel_liq_channel_min_tp_rr: float = 1.0,
        iskrel_liq_channel_compression: bool = True,
        iskrel_liq_channel_max_width_atr: float = 2.5,
        iskrel_liq_channel_structure_lookback: int = 96,
        iskrel_liq_mtf_ema_enabled: bool = True,
        iskrel_liq_mtf_ema_len: int = 200,
        iskrel_liq_mtf_ema_apply_timeframes: list[str] | None = None,
        iskrel_liq_mtf_ema_check_tfs: list[str] | None = None,
        setup_trend_filter_enabled: bool = True,
        setup_trend_filter_tf: str = "15m",
        setup_trend_filter_ema_len: int = 200,
        rule_engine_enabled: bool = False,
        rule_engine_notify: bool = False,
        rule_engine_cfg: object | None = None,
        bw_exh_enabled: bool = False,
        bw_exh_notify: bool = False,
        bw_exh_cfg: object | None = None,
        bw_exh_timeframes: list[str] | None = None,
        bw_exh_kline_limit: int = 300,
    ):
        self.client = client
        self.universe = universe
        self.dispatcher = dispatcher
        self.timeframes = [t.lower() for t in timeframes]
        self.htf_map = {k.lower(): v.lower() for k, v in htf_map.items()}
        self.weights = weights
        self.loop_interval = loop_interval_sec
        self.sem = asyncio.Semaphore(max_concurrency)
        self.radar_sem = asyncio.Semaphore(max(1, radar_max_concurrency))
        self.radar_warmup_delay_sec = max(0, int(radar_warmup_delay_sec))
        self.sig_min_atr_pct = sig_min_atr_pct
        self.sig_max_atr_pct = sig_max_atr_pct
        self.sig_min_adx = sig_min_adx
        self.sig_funding_rate_threshold = sig_funding_rate_threshold
        self.alloc_cfg = alloc_cfg or AllocConfig(mode="all")
        self.last_allocation: Optional[AllocationPlan] = None
        self._last_rotation_key: Optional[tuple] = None

        # Daily Trend Radar (independent of SCAN_TIMEFRAMES)
        self.radar_enabled = radar_enabled
        self.radar_dispatch_trend_start = radar_dispatch_trend_start
        self.radar_cfg = radar_cfg or RadarConfig()
        try:
            self.radar_cfg.validate()
        except ValueError as e:
            logger.warning("RadarConfig invalid at init (%s); disabling radar", e)
            self.radar_enabled = False
        self.last_radar: Optional[RadarSnapshot] = empty_radar_snapshot(
            enabled=self.radar_enabled, note="no_radar_yet",
        )
        # Seed to "today's" boundary so unit tests that tick without start()
        # do not fire a radar pass. start() runs a silent warm-up.
        self._last_radar_seen: int = _last_close_ts(time.time(), _tf_seconds("1d"))
        self._radar_lock = asyncio.Lock()
        self._radar_task: Optional[asyncio.Task] = None
        self._radar_warmup_done = False

        # tf → unix-sec of the most recent bar we've already scanned
        self._last_seen: dict[str, int] = {}
        self._task: Optional[asyncio.Task] = None
        self._stop = asyncio.Event()

        self.long_vol_enabled = long_vol_enabled and long_vol_cfg is not None
        self.long_vol_notify = long_vol_notify
        self.long_vol_cfg = long_vol_cfg
        self.long_vol_kline_limit = max(120, long_vol_kline_limit)
        self._long_vol_runtime: dict[str, object] = {}
        self._last_long_vol_seen: int = 0
        self.last_long_vol: list[dict] = []

        self.levier_enabled = levier_enabled and levier_cfg is not None
        self.levier_notify = levier_notify
        self.levier_cfg = levier_cfg
        self.levier_kline_limit = max(60, levier_kline_limit)
        self._last_levier_seen: int = 0
        self._levier_prev_rsi: dict[str, float] = {}
        self._levier_prev_top: set[str] = set()
        self.last_levier: dict = {}

        self.channel_enabled = channel_enabled and channel_cfg is not None
        self.channel_notify = channel_notify
        self.channel_cfg = channel_cfg
        self.channel_timeframes = [t.lower() for t in (channel_timeframes or [])]
        self.channel_modes = tuple(m.lower() for m in channel_modes)
        self.channel_kline_limit = max(80, channel_kline_limit)
        self._last_channel_seen: dict[str, int] = {}
        self.last_channel: list[dict] = []

        self.iskrel_sd_enabled = iskrel_sd_enabled
        self.iskrel_sd_notify = iskrel_sd_notify
        self.iskrel_sd_timeframes = [t.lower() for t in (iskrel_sd_timeframes or ["4h"])]
        self.iskrel_sd_lane = (iskrel_sd_lane or "exhaustion").lower()
        self.iskrel_sd_require_exhaustion = iskrel_sd_require_exhaustion
        self.iskrel_sd_require_tema = iskrel_sd_require_tema
        self.iskrel_sd_min_grade = iskrel_sd_min_grade
        self.iskrel_sd_kline_limit = max(120, iskrel_sd_kline_limit)
        self.iskrel_sd_tp_rr = iskrel_sd_tp_rr
        self.iskrel_sd_exhaustion_cfg = iskrel_sd_exhaustion_cfg
        self._last_iskrel_sd_seen: dict[str, int] = {}
        self.last_iskrel_sd: list[dict] = []

        self.iskrel_liq_enabled = iskrel_liq_enabled
        self.iskrel_liq_notify = iskrel_liq_notify
        self.iskrel_liq_timeframes = [t.lower() for t in (iskrel_liq_timeframes or ["15m", "1h", "4h"])]
        self.iskrel_liq_require_tema = iskrel_liq_require_tema
        self.iskrel_liq_min_grade = iskrel_liq_min_grade
        self.iskrel_liq_kline_limit = max(120, iskrel_liq_kline_limit)
        self.iskrel_liq_eq_tol_atr = iskrel_liq_eq_tol_atr
        self.iskrel_liq_min_touches = iskrel_liq_min_touches
        self.iskrel_liq_penetration_atr = iskrel_liq_penetration_atr
        self.iskrel_liq_impulse_range_atr = iskrel_liq_impulse_range_atr
        self.iskrel_liq_min_wick_pct = iskrel_liq_min_wick_pct
        self.iskrel_liq_min_tp_rr = iskrel_liq_min_tp_rr
        self.iskrel_liq_channel_enabled = iskrel_liq_channel_enabled
        self.iskrel_liq_channel_min_tp_rr = iskrel_liq_channel_min_tp_rr
        self.iskrel_liq_channel_compression = iskrel_liq_channel_compression
        self.iskrel_liq_channel_max_width_atr = iskrel_liq_channel_max_width_atr
        self.iskrel_liq_channel_structure_lookback = iskrel_liq_channel_structure_lookback
        self.iskrel_liq_mtf_ema_enabled = iskrel_liq_mtf_ema_enabled
        self.iskrel_liq_mtf_ema_len = max(20, int(iskrel_liq_mtf_ema_len))
        self.iskrel_liq_mtf_ema_apply_timeframes = [
            t.lower() for t in (iskrel_liq_mtf_ema_apply_timeframes or ["15m"])
        ]
        self.iskrel_liq_mtf_ema_check_tfs = [
            t.lower() for t in (iskrel_liq_mtf_ema_check_tfs or ["15m", "1h", "4h"])
        ]
        self._last_iskrel_liq_seen: dict[str, int] = {}
        self.last_iskrel_liq: list[dict] = []

        self.setup_trend_filter_enabled = setup_trend_filter_enabled
        self.setup_trend_filter_tf = (setup_trend_filter_tf or "15m").lower()
        self.setup_trend_filter_ema_len = max(10, int(setup_trend_filter_ema_len))

        self.rule_engine_enabled = rule_engine_enabled and rule_engine_cfg is not None
        self.rule_engine_notify = rule_engine_notify
        self.rule_engine_cfg = rule_engine_cfg
        self._last_rule_seen: dict[str, int] = {}
        self.last_rule_scan: dict = {}
        self._last_flow_seen: int = 0

        self.bw_exh_enabled = bw_exh_enabled and bw_exh_cfg is not None
        self.bw_exh_notify = bw_exh_notify
        self.bw_exh_cfg = bw_exh_cfg
        self.bw_exh_timeframes = [t.lower() for t in (bw_exh_timeframes or [])]
        self.bw_exh_kline_limit = max(80, bw_exh_kline_limit)
        self._last_bw_exh_seen: dict[str, int] = {}
        self.last_bw_exh: list[dict] = []

        # Stats exposed via /health
        self.stats = {
            "passes": 0,
            "alerts_dispatched": 0,
            "errors": 0,
            "last_pass_at": None,
            "radar_passes": 0,
            "last_radar_at": None,
            "radar_errors": 0,
            "long_vol_passes": 0,
            "long_vol_alerts": 0,
            "last_long_vol_at": None,
            "levier_passes": 0,
            "levier_alerts": 0,
            "last_levier_at": None,
            "channel_passes": 0,
            "channel_alerts": 0,
            "last_channel_at": None,
            "iskrel_sd_passes": 0,
            "iskrel_sd_alerts": 0,
            "last_iskrel_sd_at": None,
            "iskrel_liq_passes": 0,
            "iskrel_liq_alerts": 0,
            "last_iskrel_liq_at": None,
            "rule_engine_passes": 0,
            "rule_engine_fires": 0,
            "last_rule_engine_at": None,
            "flow_snapshot_passes": 0,
            "last_flow_snapshot_at": None,
            "bw_exh_passes": 0,
            "bw_exh_alerts": 0,
            "last_bw_exh_at": None,
        }

    # ─── Lifecycle ───────────────────────────────────────────────────────
    async def start(self) -> None:
        self._stop.clear()
        # Seed last_seen so the very first launch doesn't replay all of
        # the current bar's history. Wait for the NEXT bar close.
        now = time.time()
        for tf in self.timeframes:
            self._last_seen[tf] = _last_close_ts(now, _tf_seconds(tf))
        self._last_radar_seen = _last_close_ts(now, _tf_seconds("1d"))
        if self.long_vol_enabled:
            self._last_long_vol_seen = _last_close_ts(now, _tf_seconds("15m"))
        if self.levier_enabled:
            self._last_levier_seen = _last_close_ts(now, _tf_seconds("30m"))
        if self.channel_enabled:
            for tf in self.channel_timeframes:
                self._last_channel_seen[tf] = _last_close_ts(now, _tf_seconds(tf))
        if self.bw_exh_enabled:
            for tf in self.bw_exh_timeframes:
                self._last_bw_exh_seen[tf] = _last_close_ts(now, _tf_seconds(tf))
        if self.iskrel_sd_enabled:
            for tf in self.iskrel_sd_timeframes:
                self._last_iskrel_sd_seen[tf] = _last_close_ts(now, _tf_seconds(tf))
        if self.iskrel_liq_enabled:
            for tf in self.iskrel_liq_timeframes:
                self._last_iskrel_liq_seen[tf] = _last_close_ts(now, _tf_seconds(tf))
        if self.rule_engine_enabled and self.rule_engine_cfg is not None:
            for tf in getattr(self.rule_engine_cfg, "scan").timeframes:
                self._last_rule_seen[str(tf).lower()] = _last_close_ts(
                    now, _tf_seconds(str(tf).lower()),
                )
        self._last_flow_seen = _last_close_ts(now, _tf_seconds("4h"))
        self._task = asyncio.create_task(self._run())
        logger.info(
            "Scanner scheduler started: TFs=%s radar=%s symbols=universe",
            self.timeframes, self.radar_enabled,
        )
        # Silent warm-up so GET /radar is useful before the next UTC midnight.
        if self.radar_enabled and not self._radar_warmup_done:
            self._radar_warmup_done = True
            asyncio.create_task(self._radar_warmup_task())

    async def _radar_warmup_task(self) -> None:
        if self.radar_warmup_delay_sec > 0:
            await asyncio.sleep(self.radar_warmup_delay_sec)
        try:
            await self._radar_pass(notify=False, mark_seen=True)
        except Exception:
            logger.exception("Trend Radar warm-up failed (will retry on next close)")
            self.stats["radar_errors"] += 1

    async def stop(self) -> None:
        self._stop.set()
        if self._radar_task and not self._radar_task.done():
            self._radar_task.cancel()
            try:
                await self._radar_task
            except (asyncio.CancelledError, Exception):
                pass
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass

    # ─── Main loop ───────────────────────────────────────────────────────
    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                await self._tick()
            except Exception:
                logger.exception("Scheduler tick crashed (continuing)")
                self.stats["errors"] += 1
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self.loop_interval)
            except asyncio.TimeoutError:
                pass

    async def _tick(self) -> None:
        now = time.time()
        # Find which TFs have a NEW closed bar since we last scanned
        due: list[str] = []
        for tf in self.timeframes:
            tf_sec = _tf_seconds(tf)
            current_close = _last_close_ts(now, tf_sec)
            # We want a small grace window so the exchange has the close ready
            if (current_close > self._last_seen.get(tf, 0)) and \
               (now - current_close >= 5):     # 5s grace
                due.append(tf)
                self._last_seen[tf] = current_close

        # Time-sensitive 1H/4H scans first; radar is latency-insensitive.
        for tf in due:
            try:
                await self._scan_pass(tf)
            except Exception:
                logger.exception("Scan pass failed for tf=%s", tf)
                self.stats["errors"] += 1

        if self.levier_enabled:
            m30 = _tf_seconds("30m")
            cur30 = _last_close_ts(now, m30)
            if (cur30 > self._last_levier_seen) and (now - cur30 >= 5):
                try:
                    await self._levier_pass()
                    self._last_levier_seen = cur30
                except Exception:
                    logger.exception("LevierScan pass failed")
                    self.stats["errors"] += 1

        if self.long_vol_enabled:
            m15 = _tf_seconds("15m")
            cur15 = _last_close_ts(now, m15)
            if (cur15 > self._last_long_vol_seen) and (now - cur15 >= 5):
                try:
                    await self._long_vol_pass()
                    self._last_long_vol_seen = cur15
                except Exception:
                    logger.exception("Long-vol pass failed")
                    self.stats["errors"] += 1

        if self.channel_enabled:
            for tf in self.channel_timeframes:
                tf_sec = _tf_seconds(tf)
                cur = _last_close_ts(now, tf_sec)
                last = self._last_channel_seen.get(tf, 0)
                if (cur > last) and (now - cur >= 5):
                    try:
                        await self._channel_pass(tf)
                        self._last_channel_seen[tf] = cur
                    except Exception:
                        logger.exception("Channel pass failed tf=%s", tf)
                        self.stats["errors"] += 1

        if self.bw_exh_enabled:
            for tf in self.bw_exh_timeframes:
                tf_sec = _tf_seconds(tf)
                cur = _last_close_ts(now, tf_sec)
                last = self._last_bw_exh_seen.get(tf, 0)
                if (cur > last) and (now - cur >= 5):
                    try:
                        await self._bw_exh_pass(tf)
                        self._last_bw_exh_seen[tf] = cur
                    except Exception:
                        logger.exception("Exhaustion-zone pass failed tf=%s", tf)
                        self.stats["errors"] += 1

        if self.iskrel_sd_enabled:
            for tf in self.iskrel_sd_timeframes:
                tf_sec = _tf_seconds(tf)
                cur = _last_close_ts(now, tf_sec)
                last = self._last_iskrel_sd_seen.get(tf, 0)
                if (cur > last) and (now - cur >= 5):
                    try:
                        await self._iskrel_sd_pass(tf)
                        self._last_iskrel_sd_seen[tf] = cur
                    except Exception:
                        logger.exception("Iskrel S/D pass failed tf=%s", tf)
                        self.stats["errors"] += 1

        if self.iskrel_liq_enabled:
            for tf in self.iskrel_liq_timeframes:
                tf_sec = _tf_seconds(tf)
                cur = _last_close_ts(now, tf_sec)
                last = self._last_iskrel_liq_seen.get(tf, 0)
                if (cur > last) and (now - cur >= 5):
                    try:
                        await self._iskrel_liq_pass(tf)
                        self._last_iskrel_liq_seen[tf] = cur
                    except Exception:
                        logger.exception("Iskrel liq pass failed tf=%s", tf)
                        self.stats["errors"] += 1

        if self.rule_engine_enabled and self.rule_engine_cfg is not None:
            for tf in self.rule_engine_cfg.scan.timeframes:
                tf_l = str(tf).lower()
                tf_sec = _tf_seconds(tf_l)
                cur = _last_close_ts(now, tf_sec)
                last = self._last_rule_seen.get(tf_l, 0)
                if (cur > last) and (now - cur >= 5):
                    try:
                        await self._rule_engine_pass(tf_l)
                        self._last_rule_seen[tf_l] = cur
                    except Exception:
                        logger.exception("Rule engine pass failed tf=%s", tf_l)
                        self.stats["errors"] += 1

        h4 = _tf_seconds("4h")
        cur4 = _last_close_ts(now, h4)
        if (cur4 > self._last_flow_seen) and (now - cur4 >= 5):
            try:
                await self._flow_snapshot_pass(cur4)
                self._last_flow_seen = cur4
            except Exception:
                logger.exception("Flow snapshot pass failed")
                self.stats["errors"] += 1
        # Daily Trend Radar — once per closed 1D bar. Advance _last_radar_seen
        # only after a successful publish so transient failures retry.
        if self.radar_enabled:
            day_sec = _tf_seconds("1d")
            current_day = _last_close_ts(now, day_sec)
            if (current_day > self._last_radar_seen) and (now - current_day >= 5):
                try:
                    ok = await self._radar_pass(notify=None, mark_seen=False)
                    if ok:
                        self._last_radar_seen = current_day
                except Exception:
                    logger.exception("Trend Radar pass failed")
                    self.stats["radar_errors"] += 1
                    self.stats["errors"] += 1

    async def request_radar_once(self, *, notify: bool = False) -> dict[str, Any]:
        """Coalesced manual/admin radar pass. Returns status for the HTTP layer."""
        if not self.radar_enabled:
            return {"ok": False, "queued": False, "reason": "radar_disabled"}
        if self._radar_lock.locked() or (
            self._radar_task is not None and not self._radar_task.done()
        ):
            return {"ok": True, "queued": False, "already_running": True}
        self._radar_task = asyncio.create_task(
            self._radar_pass(notify=notify, mark_seen=False)
        )
        return {"ok": True, "queued": True, "notify": notify}
    # ─── One scan pass at one timeframe ──────────────────────────────────
    async def _scan_pass(self, tf: str) -> None:
        symbols = await self.universe.get()
        if not symbols:
            logger.warning("Universe empty — nothing to scan")
            return

        htf = self.htf_map.get(tf)
        logger.info("Scan pass: tf=%s htf=%s symbols=%d", tf, htf, len(symbols))
        t0 = time.time()

        async def scan_one(sym: str) -> Optional[ScanResult]:
            async with self.sem:
                try:
                    is_rotation = (self.alloc_cfg.mode or "").lower() == "rotation"
                    min_bars = 220
                    if is_rotation:
                        min_bars = max(
                            self.alloc_cfg.norm_length + 2,
                            self.alloc_cfg.ma_length,
                            2,
                        )
                    df = await self.client.fetch_klines(sym, tf, limit=300)
                    if df is None or len(df) < min_bars:
                        return None
                    htf_df = None
                    if htf:
                        try:
                            htf_df = await self.client.fetch_klines(sym, htf, limit=300)
                        except Exception:
                            htf_df = None
                    # Daily trend filter: supply 1D klines to compute_signal.
                    # If HTF is already "1d" (4H scans), reuse htf_df — no extra call.
                    # Otherwise fetch "1d" separately (e.g. for 1H scans where HTF=4H).
                    daily_df = None
                    if htf == "1d":
                        daily_df = htf_df
                    elif htf is not None:
                        try:
                            daily_df = await self.client.fetch_klines(sym, "1d", limit=250)
                        except Exception:
                            daily_df = None
                    res = None
                    if len(df) >= 220:
                        res = compute_signal(
                            df, symbol=sym, timeframe=tf,
                            htf_df=htf_df, daily_df=daily_df, weights=self.weights,
                        )
                    gated = False
                    if res is None:
                        gated = True
                    else:
                        if not (self.sig_min_atr_pct <= res.atr_pct <= self.sig_max_atr_pct):
                            gated = True
                        if self.sig_min_adx > 0 and res.adx_value < self.sig_min_adx:
                            logger.debug(
                                "ADX gate suppressed %s %s (adx=%.1f < %.1f)",
                                sym, res.side, res.adx_value, self.sig_min_adx,
                            )
                            gated = True
                    try:
                        premium = await self.client.fetch_premium_index(sym)
                        fr = float(premium.get("lastFundingRate", 0) or 0)
                        if res is not None:
                            res.funding_rate = fr
                        threshold = self.sig_funding_rate_threshold
                        if res is not None:
                            if res.side == "BUY" and fr > threshold:
                                logger.info(
                                    "Funding filter suppressed BUY %s (rate=%.4f%%)",
                                    sym, fr * 100,
                                )
                                gated = True
                            if res.side == "SELL" and fr < -threshold:
                                logger.info(
                                    "Funding filter suppressed SELL %s (rate=%.4f%%)",
                                    sym, fr * 100,
                                )
                                gated = True
                    except Exception as exc:
                        logger.warning("Could not fetch funding rate for %s: %s", sym, exc)
                    if is_rotation:
                        from .rotation import attach_rotation_metrics, stub_scan
                        if res is None:
                            res = stub_scan(sym, tf, df)
                        attach_rotation_metrics(
                            res, df["close"],
                            norm_length=self.alloc_cfg.norm_length,
                            ma_length=self.alloc_cfg.ma_length,
                            ma_type=self.alloc_cfg.ma_type,
                        )
                        return res
                    if gated or res is None:
                        return None
                    return res
                except Exception as e:
                    logger.warning("scan %s/%s failed: %s", sym, tf, e)
                    return None

        gathered = await asyncio.gather(*(scan_one(s) for s in symbols),
                                        return_exceptions=True)
        results: list[ScanResult] = []
        for item in gathered:
            if isinstance(item, ScanResult):
                results.append(item)
            elif isinstance(item, Exception):
                logger.warning("scan gather error: %s", item)
                self.stats["errors"] += 1

        to_dispatch: list[ScanResult]
        mode = (self.alloc_cfg.mode or "all").lower()
        if mode == "ranked":
            plan = allocate(results, self.alloc_cfg, timeframe=tf)
            self.last_allocation = plan
            to_dispatch = [s.result for s in plan.slots]
            logger.info(
                "Allocation tf=%s slots=%d considered=%d",
                tf, len(plan.slots), plan.considered,
            )
        elif mode == "rotation":
            plan = allocate(results, self.alloc_cfg, timeframe=tf)
            self.last_allocation = plan
            key = (plan.regime, tuple(
                (s.result.symbol, round(s.weight_pct, 2)) for s in plan.slots
            ))
            if key == self._last_rotation_key:
                to_dispatch = []
                logger.info(
                    "ARS tf=%s regime=%s unchanged (no alert)",
                    tf, plan.regime,
                )
            else:
                self._last_rotation_key = key
                to_dispatch = [s.result for s in plan.slots]
                logger.info(
                    "ARS tf=%s regime=%s defensive=%s slots=%d",
                    tf, plan.regime, plan.defensive, len(plan.slots),
                )
                if plan.regime in ("CASH", "PAXG") and not plan.slots:
                    await self._notify_rotation_text(plan)
        else:
            to_dispatch = results
            self.last_allocation = allocate(
                results,
                AllocConfig(
                    mode="all",
                    top_long=999,
                    top_short=999,
                    min_grade="C",
                    weighting="equal",
                    cluster_max=0,
                ),
                timeframe=tf,
            )

        for res in to_dispatch:
            try:
                if await self.dispatcher.dispatch(res):
                    self.stats["alerts_dispatched"] += 1
            except Exception as e:
                logger.warning("dispatch %s/%s failed: %s", res.symbol, tf, e)

        paper = getattr(self.dispatcher, "paper", None)
        if paper is not None and getattr(paper, "enabled", False):
            try:
                await paper.mark_with_client(self.client)
            except Exception:
                logger.exception("paper mark after scan failed (non-fatal)")

        elapsed = time.time() - t0
        self.stats["passes"] += 1
        self.stats["last_pass_at"] = int(time.time())
        logger.info("Scan pass tf=%s completed in %.2fs (symbols=%d)",
                    tf, elapsed, len(symbols))

    async def _levier_pass(self) -> None:
        """30m LeveriScan-style tape leaderboard (~48×/day)."""
        from levier.alert import leaderboard_to_tvsignal, pick_alert_rows
        from levier.live_scan import scan_universe

        cfg = self.levier_cfg
        symbols = await self.universe.get()
        if not symbols or cfg is None:
            return
        limit = self.levier_kline_limit
        tf = getattr(cfg.scan, "timeframe", "30m")

        async def fetch(sym: str):
            async with self.sem:
                try:
                    return sym, await self.client.fetch_klines(sym, tf, limit=limit)
                except Exception as exc:
                    logger.debug("levier fetch %s: %s", sym, exc)
                    return sym, None

        gathered = await asyncio.gather(*(fetch(s) for s in symbols))
        panels: dict = {}
        for sym, df in gathered:
            if df is not None and len(df) >= cfg.scan.min_bars:
                panels[sym] = df

        result = scan_universe(panels, cfg, prev_rsi=self._levier_prev_rsi)
        board = result.get("leaderboard") or []
        self.last_levier = result

        db = getattr(self.dispatcher, "db", None)
        if db is not None:
            try:
                from levier.gainers_persist import persist_snapshot, sync_gainer_stats

                await persist_snapshot(db, result)
                await sync_gainer_stats(
                    db, panels, top_n=getattr(cfg.gainers, "top_n_yesterday", 20),
                )
            except Exception:
                logger.exception("LevierScan DB persist failed (non-fatal)")

        for row in board:
            sym = str(row.get("symbol"))
            if sym and row.get("rsi") is not None:
                self._levier_prev_rsi[sym] = float(row["rsi"])

        alerts = 0
        if self.levier_notify:
            to_alert = pick_alert_rows(board, cfg, prev_top_symbols=self._levier_prev_top)
            for row in to_alert:
                sig = leaderboard_to_tvsignal(row, int(row.get("rank") or 0))
                try:
                    if await self.dispatcher.dispatch_inbound(sig):
                        alerts += 1
                        self.stats["alerts_dispatched"] += 1
                except Exception:
                    logger.exception("levier dispatch failed for %s", row.get("symbol"))

        self._levier_prev_top = {str(r.get("symbol")) for r in board[: cfg.alerts.notify_top_n]}
        self.stats["levier_passes"] += 1
        self.stats["levier_alerts"] += alerts
        self.stats["last_levier_at"] = int(time.time())
        logger.info(
            "LevierScan pass: symbols=%d board=%d alerts=%d",
            len(panels), len(board), alerts,
        )

    async def _setup_trend_filter_allows(
        self,
        sym: str,
        side: str,
        scan_tf: str,
        scan_df: Any,
    ) -> bool:
        """15m 200 EMA gate for channel / Iskrel lanes only (not TEMA)."""
        if not self.setup_trend_filter_enabled:
            return True
        from setup_trend_filter import passes_setup_trend_filter

        filt_tf = self.setup_trend_filter_tf
        ema_len = self.setup_trend_filter_ema_len
        df = scan_df
        if scan_tf.lower() != filt_tf:
            try:
                limit = max(250, ema_len + 10)
                df = await self.client.fetch_klines(sym, filt_tf, limit=limit)
            except Exception:
                logger.warning(
                    "setup trend filter klines failed %s %s", sym, filt_tf,
                )
                return False
        if df is None:
            return False
        ok = passes_setup_trend_filter(df, side=side, ema_len=ema_len)
        if not ok:
            logger.debug(
                "setup trend filter blocked %s %s (need %s vs %s EMA%d on %s)",
                sym,
                side,
                "close below" if (side or "").upper() == "SELL" else "close above",
                filt_tf,
                ema_len,
                filt_tf,
            )
        return ok

    async def _channel_pass(self, tf: str) -> None:
        """Donchian + ATR channel scan on one timeframe; closed bar only."""
        from channel.alert import setup_to_tvsignal
        from channel.scan import scan_symbol, setup_to_row

        cfg = self.channel_cfg
        if cfg is None:
            return
        symbols = await self.universe.get()
        if not symbols:
            return
        limit = self.channel_kline_limit

        async def one(sym: str):
            async with self.sem:
                try:
                    df = await self.client.fetch_klines(sym, tf, limit=limit)
                    if df is None or len(df) < cfg.min_bars:
                        return None
                    setup = scan_symbol(
                        sym,
                        tf,
                        df,
                        cfg=cfg,
                        modes=self.channel_modes,
                        drop_forming=True,
                    )
                    if setup is None:
                        return None
                    side_s = (
                        setup.side.value
                        if isinstance(setup.side, Side)
                        else str(setup.side)
                    )
                    if not await self._setup_trend_filter_allows(sym, side_s, tf, df):
                        return None
                    return setup
                except Exception as exc:
                    logger.warning("channel scan %s %s: %s", sym, tf, exc)
                    return None

        gathered = await asyncio.gather(*(one(s) for s in symbols))
        rows: list[dict] = []
        alerts = 0
        for setup in gathered:
            if setup is None:
                continue
            row = setup_to_row(setup, alert=True)
            rows.append(row)
            if self.channel_notify:
                sig = setup_to_tvsignal(setup)
                try:
                    if await self.dispatcher.dispatch_inbound(sig):
                        alerts += 1
                        self.stats["alerts_dispatched"] += 1
                        self.stats["channel_alerts"] += 1
                except Exception:
                    logger.exception("channel dispatch failed for %s", setup.symbol)

        self.last_channel = sorted(
            rows,
            key=lambda r: (
                r.get("timeframe", ""),
                r.get("symbol", ""),
                r.get("mode", ""),
            ),
        )
        self.stats["channel_passes"] += 1
        self.stats["last_channel_at"] = int(time.time())
        logger.info(
            "Channel pass tf=%s: symbols=%d setups=%d alerts=%d",
            tf,
            len(symbols),
            len(rows),
            alerts,
        )

    async def _bw_exh_pass(self, tf: str) -> None:
        """Donchian breakout + exhaustion-zone mean reversion. Closed bar only.

        The mean-reversion short is taken while price is still extended, so
        this pass does not use the 15m EMA200 trend filter. That filter would
        veto the fade the zone is there to mark.
        """
        from bw_exh.alert import setup_to_tvsignal
        from bw_exh.scan import scan_symbol, setup_to_row

        cfg = self.bw_exh_cfg
        if cfg is None:
            return
        symbols = await self.universe.get()
        if not symbols:
            return
        limit = self.bw_exh_kline_limit

        async def one(sym: str):
            async with self.sem:
                try:
                    df = await self.client.fetch_klines(sym, tf, limit=limit)
                    if df is None or len(df) < cfg.min_bars:
                        return []
                    return scan_symbol(sym, tf, df, cfg=cfg, drop_forming=True)
                except Exception as exc:
                    logger.warning("bw exhaustion scan %s %s: %s", sym, tf, exc)
                    return []

        gathered = await asyncio.gather(*(one(s) for s in symbols))
        rows: list[dict] = []
        alerts = 0
        for setups in gathered:
            for setup in setups or []:
                rows.append(setup_to_row(setup, alert=True))
                if not self.bw_exh_notify:
                    continue
                sig = setup_to_tvsignal(setup)
                try:
                    if await self.dispatcher.dispatch_inbound(sig):
                        alerts += 1
                        self.stats["alerts_dispatched"] += 1
                        self.stats["bw_exh_alerts"] += 1
                except Exception:
                    logger.exception("bw exhaustion dispatch failed for %s", setup.symbol)

        kept = [r for r in self.last_bw_exh if (r.get("timeframe") or "").lower() != tf.lower()]
        self.last_bw_exh = sorted(
            kept + rows,
            key=lambda r: (r.get("timeframe", ""), r.get("symbol", ""), r.get("mode", "")),
        )
        self.stats["bw_exh_passes"] += 1
        self.stats["last_bw_exh_at"] = int(time.time())
        logger.info(
            "Exhaustion-zone pass tf=%s: symbols=%d setups=%d alerts=%d",
            tf,
            len(symbols),
            len(rows),
            alerts,
        )

    async def _iskrel_sd_pass(self, tf: str) -> None:
        from iskrel_sd.alert import setup_to_tvsignal
        from iskrel_sd.scan import scan_sd_setup

        symbols = await self.universe.get()
        if not symbols:
            return
        htf = self.htf_map.get(tf)
        limit = self.iskrel_sd_kline_limit
        rows: list[dict] = []
        alerts = 0

        async def one(sym: str):
            async with self.sem:
                try:
                    df = await self.client.fetch_klines(sym, tf, limit=limit)
                    if df is None or len(df) < 120:
                        return None
                    htf_df = None
                    daily_df = None
                    if htf:
                        try:
                            htf_df = await self.client.fetch_klines(sym, htf, limit=limit)
                        except Exception:
                            htf_df = None
                    if htf == "1d":
                        daily_df = htf_df
                    elif htf:
                        try:
                            daily_df = await self.client.fetch_klines(sym, "1d", limit=250)
                        except Exception:
                            daily_df = None
                    setup = scan_sd_setup(
                        df,
                        symbol=sym,
                        timeframe=tf,
                        htf_df=htf_df,
                        daily_df=daily_df,
                        lane=self.iskrel_sd_lane,
                        require_exhaustion=self.iskrel_sd_require_exhaustion,
                        exhaustion_cfg=self.iskrel_sd_exhaustion_cfg,
                        require_tema=self.iskrel_sd_require_tema,
                        min_tema_grade=self.iskrel_sd_min_grade,
                        min_adx=self.sig_min_adx if self.iskrel_sd_require_tema else 0.0,
                        tp_rr=self.iskrel_sd_tp_rr,
                    )
                    if setup is None:
                        return None
                    if not await self._setup_trend_filter_allows(
                        sym, setup.side, tf, df
                    ):
                        return None
                    return setup
                except Exception as exc:
                    logger.warning("iskrel_sd %s %s: %s", sym, tf, exc)
                    return None

        gathered = await asyncio.gather(*(one(s) for s in symbols))
        for setup in gathered:
            if setup is None:
                continue
            z = setup.zone
            rows.append(
                {
                    "symbol": setup.symbol,
                    "timeframe": setup.timeframe,
                    "side": setup.side,
                    "zone_kind": z.kind,
                    "zone_top": z.top,
                    "zone_bottom": z.bottom,
                    "price": setup.signal_price,
                    "stop_loss": setup.stop_loss,
                    "take_profit": setup.take_profit,
                    "tema_grade": setup.tema_grade,
                    "lane": setup.lane,
                    "rsi": setup.rsi_value,
                    "adx": setup.adx_value,
                    "exhaustion": setup.exhaustion_summary,
                    "bar_time": setup.bar_ts.isoformat(),
                    "reason": setup.reason,
                }
            )
            if self.iskrel_sd_notify:
                sig = setup_to_tvsignal(setup)
                try:
                    if await self.dispatcher.dispatch_inbound(sig):
                        alerts += 1
                        self.stats["alerts_dispatched"] += 1
                        self.stats["iskrel_sd_alerts"] += 1
                except Exception:
                    logger.exception("iskrel_sd dispatch failed %s", setup.symbol)

        self.last_iskrel_sd = sorted(rows, key=lambda r: (r["timeframe"], r["symbol"]))
        self.stats["iskrel_sd_passes"] += 1
        self.stats["last_iskrel_sd_at"] = int(time.time())
        logger.info(
            "Iskrel S/D pass tf=%s: symbols=%d setups=%d alerts=%d",
            tf,
            len(symbols),
            len(rows),
            alerts,
        )

    def _iskrel_liq_mtf_ema_applies(self, tf: str) -> bool:
        return (
            self.iskrel_liq_mtf_ema_enabled
            and tf.lower() in self.iskrel_liq_mtf_ema_apply_timeframes
            and bool(self.iskrel_liq_mtf_ema_check_tfs)
        )

    async def _iskrel_liq_pass(self, tf: str) -> None:
        from iskrel_liq.alert import setup_to_tvsignal
        from iskrel_liq.channel_breakout import scan_channel_liq_setup
        from iskrel_liq.mtf_ema import mtf_ema200_aligned, mtf_ema_label
        from iskrel_liq.scan import LiqSetup, scan_liq_setup

        symbols = await self.universe.get()
        if not symbols:
            return
        htf = self.htf_map.get(tf)
        limit = max(self.iskrel_liq_kline_limit, self.iskrel_liq_mtf_ema_len + 80)
        mtf_gate = self._iskrel_liq_mtf_ema_applies(tf)
        mtf_label = mtf_ema_label(
            self.iskrel_liq_mtf_ema_check_tfs, self.iskrel_liq_mtf_ema_len
        )
        rows: list[dict] = []
        alerts = 0

        async def one(sym: str) -> list[LiqSetup]:
            async with self.sem:
                try:
                    df = await self.client.fetch_klines(sym, tf, limit=limit)
                    if df is None or len(df) < 120:
                        return []
                    htf_df = None
                    daily_df = None
                    if htf:
                        try:
                            htf_df = await self.client.fetch_klines(sym, htf, limit=limit)
                        except Exception:
                            htf_df = None
                    if htf == "1d":
                        daily_df = htf_df
                    elif htf:
                        try:
                            daily_df = await self.client.fetch_klines(sym, "1d", limit=250)
                        except Exception:
                            daily_df = None
                    mtf_frames: dict[str, object] = {tf.lower(): df}
                    if mtf_gate:

                        async def _mtf_frame(mtf: str):
                            mtf = mtf.lower()
                            if mtf in mtf_frames:
                                return mtf_frames[mtf]
                            if mtf == tf.lower():
                                mtf_frames[mtf] = df
                                return df
                            if htf and mtf == htf.lower() and htf_df is not None:
                                mtf_frames[mtf] = htf_df
                                return htf_df
                            if mtf == "1d" and daily_df is not None:
                                mtf_frames[mtf] = daily_df
                                return daily_df
                            extra = await self.client.fetch_klines(sym, mtf, limit=limit)
                            mtf_frames[mtf] = extra
                            return extra

                        for mtf in self.iskrel_liq_mtf_ema_check_tfs:
                            await _mtf_frame(mtf)

                    out: list[LiqSetup] = []
                    sweep = scan_liq_setup(
                        df,
                        symbol=sym,
                        timeframe=tf,
                        htf_df=htf_df,
                        daily_df=daily_df,
                        require_tema=self.iskrel_liq_require_tema,
                        min_tema_grade=self.iskrel_liq_min_grade,
                        min_adx=self.sig_min_adx if self.iskrel_liq_require_tema else 0.0,
                        eq_tol_atr=self.iskrel_liq_eq_tol_atr,
                        min_touches=self.iskrel_liq_min_touches,
                        penetration_atr=self.iskrel_liq_penetration_atr,
                        impulse_range_atr=self.iskrel_liq_impulse_range_atr,
                        min_wick_pct=self.iskrel_liq_min_wick_pct,
                        min_tp_rr=self.iskrel_liq_min_tp_rr,
                    )
                    if sweep is not None:
                        if await self._setup_trend_filter_allows(
                            sym, sweep.side, tf, df
                        ):
                            out.append(sweep)
                    if (
                        self.iskrel_liq_channel_enabled
                        and self.channel_cfg is not None
                    ):
                        ch = scan_channel_liq_setup(
                            df,
                            symbol=sym,
                            timeframe=tf,
                            cfg=self.channel_cfg,
                            min_tp_rr=self.iskrel_liq_channel_min_tp_rr,
                            structure_lookback=self.iskrel_liq_channel_structure_lookback,
                            require_compression=self.iskrel_liq_channel_compression,
                            max_width_atr=self.iskrel_liq_channel_max_width_atr,
                        )
                        if ch is not None and await self._setup_trend_filter_allows(
                            sym, ch.side, tf, df
                        ):
                            out.append(ch)
                    if mtf_gate and out:
                        kept: list[LiqSetup] = []
                        for setup in out:
                            if mtf_ema200_aligned(
                                setup.side,
                                mtf_frames,  # type: ignore[arg-type]
                                self.iskrel_liq_mtf_ema_check_tfs,
                                ema_len=self.iskrel_liq_mtf_ema_len,
                            ):
                                tag = f" · {mtf_label}"
                                if tag not in setup.reason:
                                    setup.reason = setup.reason.rstrip() + tag
                                kept.append(setup)
                        out = kept
                    return out
                except Exception as exc:
                    logger.warning("iskrel_liq %s %s: %s", sym, tf, exc)
                    return []

        gathered = await asyncio.gather(*(one(s) for s in symbols))
        for batch in gathered:
            for setup in batch:
                if setup is None:
                    continue
                rows.append(
                    {
                        "symbol": setup.symbol,
                        "timeframe": setup.timeframe,
                        "side": setup.side,
                        "pool_kind": setup.pool_kind,
                        "pool_level": setup.pool_level,
                        "pool_touches": setup.pool_touches,
                        "price": setup.signal_price,
                        "stop_loss": setup.stop_loss,
                        "take_profit": setup.take_profit,
                        "sweep_low": setup.sweep_low,
                        "sweep_high": setup.sweep_high,
                        "tema_grade": setup.tema_grade,
                        "bar_time": setup.bar_ts.isoformat(),
                        "reason": setup.reason,
                    }
                )
                if self.iskrel_liq_notify:
                    sig = setup_to_tvsignal(setup)
                    try:
                        if await self.dispatcher.dispatch_inbound(sig):
                            alerts += 1
                            self.stats["alerts_dispatched"] += 1
                            self.stats["iskrel_liq_alerts"] += 1
                    except Exception:
                        logger.exception("iskrel_liq dispatch failed %s", setup.symbol)

        self.last_iskrel_liq = sorted(rows, key=lambda r: (r["timeframe"], r["symbol"]))
        self.stats["iskrel_liq_passes"] += 1
        self.stats["last_iskrel_liq_at"] = int(time.time())
        logger.info(
            "Iskrel liq pass tf=%s: symbols=%d setups=%d alerts=%d",
            tf,
            len(symbols),
            len(rows),
            alerts,
        )

    async def _rule_engine_pass(self, timeframe: str) -> None:
        from rule_engine.live_scan import build_rule_screener
        from rule_engine.persist import ingest_screener_rows

        cfg = self.rule_engine_cfg
        if cfg is None:
            return
        symbols = await self.universe.get()
        if not symbols:
            return
        cap = int(getattr(cfg.universe, "max_symbols_per_pass", 48))
        body = await build_rule_screener(
            self.client,
            symbols,
            timeframe=timeframe,
            cfg=cfg,
            max_symbols=cap,
        )
        self.last_rule_scan = body
        rows = body.get("rows") or []
        db = getattr(self.dispatcher, "db", None)
        ing = {"inserted": 0, "notified": 0}
        if db is not None and rows:
            ing = await ingest_screener_rows(
                db,
                rows,
                dispatcher=self.dispatcher,
                notify=self.rule_engine_notify,
                notify_graduated_only=True,
            )
        self.stats["rule_engine_passes"] += 1
        self.stats["rule_engine_fires"] += int(ing.get("inserted") or 0)
        self.stats["last_rule_engine_at"] = int(time.time())
        if ing.get("notified"):
            self.stats["alerts_dispatched"] += int(ing["notified"])
        if db is not None and rows:
            try:
                from rule_engine.outcomes import resolve_pending_outcomes

                outcome_stats = await resolve_pending_outcomes(
                    db, self.client, limit=32,
                )
                self.stats["rule_outcomes_resolved"] = (
                    int(self.stats.get("rule_outcomes_resolved") or 0)
                    + int(outcome_stats.get("resolved") or 0)
                )
            except Exception:
                logger.exception("rule outcomes resolve failed (non-fatal)")
        logger.info(
            "Rule engine pass tf=%s scanned=%s hits=%d new_fires=%d",
            timeframe,
            body.get("symbols_scanned"),
            body.get("hit_count"),
            ing.get("inserted"),
        )

    async def _flow_snapshot_pass(self, bar_close_ts: int) -> None:
        """Cache 4h flow rows so the desk does not fan out REST on every click."""
        import inspect

        from scanner.flow_metrics import build_flow_screener

        db = getattr(self.dispatcher, "db", None)
        store = getattr(db, "insert_flow_snapshots", None)
        if db is None or store is None or not inspect.iscoroutinefunction(store):
            return
        symbols = await self.universe.get()
        if not symbols:
            return
        body = await build_flow_screener(
            self.client,
            symbols,
            timeframe="4h",
            view="combo",
            max_symbols=min(40, len(symbols)),
        )
        n = await db.insert_flow_snapshots(
            body.get("rows") or [],
            timeframe="4h",
            bar_close_ts=int(bar_close_ts) * 1000,
        )
        self.stats["flow_snapshot_passes"] += 1
        self.stats["last_flow_snapshot_at"] = int(time.time())
        logger.info("Flow snapshot pass stored=%d", n)

    async def _long_vol_pass(self) -> None:
        """15m long-vol breakout scan — closed bar only; alerts via dispatch_inbound."""
        from long_vol.alert import candidate_to_tvsignal
        from long_vol.live_scan import candidate_to_scan_fields, scan_closed_bar
        from long_vol.signals.long_vol_breakout import SymbolRuntime

        cfg = self.long_vol_cfg
        symbols = await self.universe.get()
        if not symbols or cfg is None:
            return

        btc_sym = getattr(cfg.data, "btc_symbol", "BTCUSDT")
        limit = self.long_vol_kline_limit
        try:
            btc_df = await self.client.fetch_klines(btc_sym, "15m", limit=limit)
        except Exception:
            logger.warning("Long-vol BTC fetch failed")
            return
        if btc_df is None or len(btc_df) < cfg.features.vwap_bars:
            return

        patterns = tuple(getattr(cfg.universe, "exclude_patterns", []) or ())

        async def one(sym: str):
            async with self.sem:
                if any(p in sym.upper() for p in patterns):
                    return None
                try:
                    df = await self.client.fetch_klines(sym, "15m", limit=limit)
                    if df is None or len(df) < cfg.features.vwap_bars + 5:
                        return None
                    rt = self._long_vol_runtime.get(sym)
                    if not isinstance(rt, SymbolRuntime):
                        rt = SymbolRuntime()
                    cand, rt_new = scan_closed_bar(sym, df, cfg=cfg, btc15=btc_df, runtime=rt)
                    self._long_vol_runtime[sym] = rt_new
                    return cand
                except Exception as exc:
                    logger.warning("long_vol scan %s: %s", sym, exc)
                    return None

        gathered = await asyncio.gather(*(one(s) for s in symbols))
        rows: list[dict] = []
        alerts = 0
        for cand in gathered:
            if cand is None:
                continue
            row = candidate_to_scan_fields(cand)
            rows.append(row)
            if cand.alert and self.long_vol_notify:
                sig = candidate_to_tvsignal(cand)
                try:
                    if await self.dispatcher.dispatch_inbound(sig):
                        alerts += 1
                        self.stats["alerts_dispatched"] += 1
                except Exception:
                    logger.exception("long_vol dispatch failed for %s", cand.symbol)

        self.last_long_vol = sorted(rows, key=lambda r: (not r.get("alert"), r.get("symbol", "")))
        self.stats["long_vol_passes"] += 1
        self.stats["long_vol_alerts"] += alerts
        self.stats["last_long_vol_at"] = int(time.time())
        logger.info(
            "Long-vol pass: symbols=%d candidates=%d alerts=%d",
            len(symbols), len(rows), alerts,
        )

    async def _radar_pass(
        self,
        *,
        notify: Optional[bool] = None,
        mark_seen: bool = False,
    ) -> bool:
        """Daily RGG + coil radar. Returns True if a snapshot was published.

        notify=None → use RadarConfig.notify
        mark_seen → advance _last_radar_seen to today's boundary on success
        """
        async with self._radar_lock:
            symbols = await self.universe.get()
            if not symbols:
                logger.warning("Trend Radar: universe empty")
                return False

            cfg = self.radar_cfg
            do_notify = cfg.notify if notify is None else notify
            logger.info(
                "Trend Radar pass: symbols=%d limit=%d notify=%s",
                len(symbols), cfg.kline_limit, do_notify,
            )
            t0 = time.time()

            async def one(sym: str) -> tuple[str, Optional[RadarRow], list[dict[str, Any]], Optional[str]]:
                binance = as_binance_client(self.client)
                if (
                    binance is not None
                    and binance.is_rate_limited()
                    and not binance.has_okx_fallback()
                ):
                    return sym, None, [], "rate_limited"
                async with self.radar_sem:
                    try:
                        df = await self.client.fetch_klines(
                            sym, "1d", limit=cfg.kline_limit,
                        )
                        row, setups = classify_with_recent_setups(df, sym, cfg=cfg)
                        if row is None:
                            return sym, None, [], "too_short_or_empty"
                        return sym, row, setups, None
                    except Exception as e:
                        return sym, None, [], str(e)

            gathered = await asyncio.gather(
                *(one(s) for s in symbols), return_exceptions=True,
            )
            rows: list[RadarRow] = []
            replay: list[dict[str, Any]] = []
            failed: list[str] = []
            for item in gathered:
                if isinstance(item, Exception):
                    logger.warning("radar gather error: %s", item)
                    self.stats["radar_errors"] += 1
                    self.stats["errors"] += 1
                    continue
                sym, row, setups, err = item
                if row is not None:
                    rows.append(row)
                    replay.extend(setups)
                else:
                    failed.append(sym)
                    self.stats["radar_errors"] += 1
                    if err and err not in ("too_short_or_empty", "rate_limited"):
                        logger.warning("radar %s failed: %s", sym, err)
                    elif err == "rate_limited" and len(failed) == 1:
                        logger.warning(
                            "Trend Radar: Binance REST rate-limited; "
                            "deferring remaining symbols to next pass",
                        )

            # Total failure: keep previous snapshot (do not publish empty).
            if not rows:
                logger.warning(
                    "Trend Radar: 0/%d classified — retaining previous snapshot",
                    len(symbols),
                )
                self.stats["radar_errors"] += 1
                return False

            snap = build_snapshot(
                rows,
                timeframe="1d",
                requested=len(symbols),
                failed_symbols=failed,
                enabled=True,
            )
            overlay_recent_expansions(snap, replay)
            self.last_radar = snap
            self.stats["radar_passes"] += 1
            self.stats["last_radar_at"] = int(time.time())
            if mark_seen:
                self._last_radar_seen = _last_close_ts(time.time(), _tf_seconds("1d"))

            logger.info(
                "Trend Radar done in %.2fs: n=%d/%d G=%d Gy=%d R=%d "
                "flips_g=%d coils=%d brk=%d exp=%d status=%s",
                time.time() - t0, snap.succeeded, snap.requested,
                snap.green, snap.grey, snap.red,
                len(snap.fresh_green), len(snap.tight_coils),
                len(snap.breakouts), len(snap.expansions), snap.status,
            )

            if self.radar_dispatch_trend_start:
                await self._dispatch_trend_starts(snap, replay=replay)

            coverage = (
                100.0 * snap.succeeded / snap.requested if snap.requested else 0.0
            )
            if (
                do_notify
                and snap.has_actionable
                and coverage >= cfg.min_coverage_pct
            ):
                msg = format_radar_digest(snap)
                notifiers = getattr(self.dispatcher, "notifiers", []) or []
                await asyncio.gather(
                    *(
                        n.send_text(msg)
                        for n in notifiers
                        if getattr(n, "enabled", True)
                    ),
                    return_exceptions=True,
                )
            elif do_notify and not snap.has_actionable:
                logger.info("Trend Radar: no actionable buckets — digest skipped")
            elif do_notify and coverage < cfg.min_coverage_pct:
                logger.info(
                    "Trend Radar: coverage %.0f%% < %.0f%% — digest skipped",
                    coverage, cfg.min_coverage_pct,
                )
            return True

    async def _dispatch_trend_starts(
        self,
        snap: RadarSnapshot,
        *,
        replay: Optional[list[dict[str, Any]]] = None,
    ) -> int:
        """Fan out closed-1D GREY→GREEN/RED and coil UP/DOWN as inbound signals.

        `replay` is trend-starts from the last N closed 1D bars (missed coil-UP).
        Dedup is by symbol+side+bar_time here and again in the dispatcher.
        """
        items = unique_trend_starts(iter_trend_starts(snap.rows) + list(replay or []))
        n = 0
        n_long = 0
        n_short = 0
        for item in items:
            try:
                sig = trend_start_to_tvsignal(item)
                ok = await self.dispatcher.dispatch_inbound(sig)
                if ok:
                    n += 1
                    if sig.side is Side.SELL:
                        n_short += 1
                    else:
                        n_long += 1
            except Exception:
                logger.exception("daily breakout dispatch failed for %s", item.get("symbol"))
        if n:
            logger.info(
                "Trend Radar dispatched %d daily breakout setup(s) (long=%d short=%d)",
                n, n_long, n_short,
            )
        paper = getattr(self.dispatcher, "paper", None)
        if paper is not None and getattr(paper, "enabled", False):
            try:
                await paper.mark_with_client(self.client)
            except Exception:
                logger.exception("paper mark after radar failed (non-fatal)")
        return n

    async def _notify_rotation_text(self, plan: AllocationPlan) -> None:
        scores = ", ".join(
            f"{r['symbol']}={r['norm_score']}"
            for r in (plan.rotation_scores or [])[:8]
        )
        why = f" ({plan.defensive})" if plan.defensive else ""
        msg = (
            f"ARS rotation → {plan.regime}{why} · {plan.timeframe}"
            + (f" · {scores}" if scores else "")
        )
        notifiers = getattr(self.dispatcher, "notifiers", []) or []
        await asyncio.gather(
            *(n.send_text(msg) for n in notifiers if getattr(n, "enabled", True)),
            return_exceptions=True,
        )
