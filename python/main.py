"""
QMIE — FastAPI App  (Scanner Edition)
=====================================
This server runs a *crypto-only* multi-symbol scanner in the background
and dispatches A/A+ signals to Discord and/or Telegram. It does NOT
execute trades.

Endpoints:
  GET  /                      desk HTML (if built) or JSON version
  GET  /health                operational status (DB, scanner, notifiers)
  GET  /signals               last N dispatched alerts
  GET  /universe              the symbol set the next pass will scan
  POST /scan/once             admin: force an immediate scan pass on a TF
  GET  /allocation            last ranked-allocation plan (suggested size, not orders)
  GET  /screens               combo review list (unique symbol, never orders)
  GET  /flow/screener         bar-close OI + bar-CVD context (desk Flow module)
  GET  /api/flow              derivatives flow snapshot (BTC/ETH/SOL, cached)
  GET  /flow/snapshot         alias of /api/flow
  GET  /radar                 last daily Trend Radar snapshot (RGG + coils)
  POST /radar/once            admin: force an immediate daily radar pass
  GET  /longvol/candidates    last 15m long-vol scan (gates + features)
  POST /longvol/once          admin: force one long-vol pass (alerts if enabled)
  GET  /channel/candidates    last channel scan rows (all TFs)
  POST /channel/once          admin: force channel pass (?tf=4h, notify)
  GET  /levier/leaderboard    30m tape leaderboard (#LevierScan-style)
  POST /levier/once           admin: force one LeveriScan pass
  GET  /agents/briefing       six specialist agents in parallel (read-only)
  GET  /agents/desk           DAG analog: start→data→strategy→risk→portfolio
  GET  /agents/checklist/{id} native Smart Checklist for one stored signal
  GET  /agents/analysis/{id}  OpenAI/template Take + ATR levels (on-demand)
  GET  /guide                 trading guide (operator module)
  GET  /paper                 paper book snapshot (never orders)
  POST /paper/sync            backfill paper fills + mark SL/TP exits
  GET  /charts/book           equity curve from closed fills (SVG JSON)
  GET  /charts/price          closed klines + entry/exit/SL/TP marks
  POST /journal               log a manual fill against a signal id
  GET  /journal               recent fills
  PATCH /journal/{id}         set exit price on a fill
  GET  /journal/stats         win rate / R from fills (optional grade filter)
  POST /webhook               OPTIONAL: receive Pine alerts (HMAC) and
                              re-broadcast through the same notifiers.
"""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from typing import Any

from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import ValidationError

from desk_static import desk_file, find_desk_dist, wants_html

from config import Settings, get_settings
from db import Database
from models import Grade, JournalClose, JournalCreate, TVSignal
from notifiers import DiscordNotifier, Notifier, TelegramNotifier
from scanner.allocator import AllocConfig
from scanner.dispatcher import SignalDispatcher
from scanner.exchange_clients import get_client
from scanner.radar import RadarConfig, empty_radar_snapshot
from scanner.scheduler import ScannerScheduler
from scanner.signal_engine import Weights
from scanner.symbol_universe import SymbolUniverse
from security import IdempotencyStore, verify_signature, verify_webhook_token
from improve.agents import run_briefing
from improve.analysis import analyze_signal, openai_configured
from improve.checklist import evaluate_native, flatten_signal
from improve.desk import run_desk
from journal import JournalError, close_fill, create_fill, drift_message
from paper import PaperBook
from guide import trading_guide
from screens import VIEWS, build_screens
from scanner.flow_metrics import VIEWS as FLOW_VIEWS, build_flow_screener, flow_row_for_symbol
from scanner.derivatives_flow import FLOW_ASSETS, DerivativesFlowCache
from charts import ALLOWED_CHART_TFS, align_trades, bars_payload, equity_payload, trades_payload


def _setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)


logger = logging.getLogger("qmie.main")


class AppState:
    def __init__(self):
        self.settings: Settings | None = None
        self.db: Database | None = None
        self.idem: IdempotencyStore | None = None
        self.notifiers: list[Notifier] = []
        self.dispatcher: SignalDispatcher | None = None
        self.scheduler: ScannerScheduler | None = None
        self.client = None
        self.paper: PaperBook | None = None
        self.flow_cache: DerivativesFlowCache | None = None
        self.start_time: float = 0.0


state = AppState()


# ─── Lifespan ────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    _setup_logging(s.log_level)
    state.settings = s
    state.start_time = time.time()
    logger.info("QMIE Scanner starting (env=%s, source=%s)", s.env, s.scan_data_source)
    for w in s.validate_runtime():
        logger.warning("Config: %s", w)

    # DB
    db = Database(s.db_url)
    await db.init()
    state.db = db

    # Idempotency
    redis_client = None
    if s.redis_url:
        try:
            import redis.asyncio as aioredis
            redis_client = aioredis.from_url(s.redis_url)
            await redis_client.ping()
            logger.info("Redis connected")
        except Exception as e:
            logger.warning("Redis unavailable: %s", e)
    state.idem = IdempotencyStore(ttl_sec=s.dedup_ttl_sec, redis=redis_client)

    # Notifiers
    notifiers: list[Notifier] = []
    if s.discord_enabled and s.discord_webhook_url:
        notifiers.append(DiscordNotifier(
            webhook_url=s.discord_webhook_url,
            username=s.discord_username,
            avatar_url=s.discord_avatar_url or "",
        ))
        logger.info("Discord notifier armed")
    if s.telegram_enabled and s.telegram_bot_token and s.telegram_chat_id:
        notifiers.append(TelegramNotifier(
            bot_token=s.telegram_bot_token,
            chat_id=s.telegram_chat_id,
        ))
        logger.info("Telegram notifier armed")
    state.notifiers = notifiers

    # Exchange data client
    client = get_client(s.scan_data_source, timeout=s.scan_data_timeout_sec)
    state.client = client

    # Universe
    universe = SymbolUniverse(
        client,
        static_symbols=s.symbols_static,
        auto_top_n=s.scan_auto_universe_top_n,
        min_quote_volume=s.scan_min_24h_quote_volume,
    )

    # Dispatcher
    try:
        min_grade = Grade(s.scan_min_alert_grade)
    except ValueError:
        logger.warning("Invalid SCAN_MIN_ALERT_GRADE=%s; defaulting to A",
                       s.scan_min_alert_grade)
        min_grade = Grade.A
    dispatcher = SignalDispatcher(
        db=db,
        notifiers=notifiers,
        idem=state.idem,
        min_alert_grade=min_grade,
        tv_chart_prefix=s.tv_chart_prefix,
        max_signals_per_symbol_per_day=s.sig_max_signals_per_symbol_per_day,
        paper=None,
    )
    paper = PaperBook(
        db,
        enabled=s.paper_enabled,
        notional_usdt=s.paper_notional_usdt,
        notify_exits=s.paper_notify_exits,
    )
    dispatcher.paper = paper
    state.paper = paper
    state.dispatcher = dispatcher

    levier_cfg = None
    if s.levier_scan_enabled:
        try:
            from levier.config import load_levier_config

            lp = Path(__file__).resolve().parent / s.levier_config_path
            levier_cfg = load_levier_config(lp)
            logger.info("LevierScan enabled (config=%s)", lp.name)
        except Exception:
            logger.exception("LevierScan config failed; disabled")
            levier_cfg = None

    channel_cfg = None
    if s.channel_enabled:
        try:
            from channel.config import load_channel_config

            ch_path = Path(__file__).resolve().parent / s.channel_config_path
            channel_cfg = load_channel_config(ch_path)
            logger.info("Channel strategies enabled (config=%s)", ch_path.name)
        except Exception:
            logger.exception("Channel config failed; module disabled")
            channel_cfg = None

    long_vol_cfg = None
    if s.long_vol_enabled:
        try:
            from long_vol.config import LongVolConfig, load_config

            cfg_path = Path(__file__).resolve().parent / s.long_vol_config_path
            long_vol_cfg = load_config(cfg_path)
            dumped = long_vol_cfg.model_dump()
            dumped["features"]["width_pct_lookback_1h_bars"] = s.long_vol_width_lookback_1h
            long_vol_cfg = LongVolConfig.model_validate(dumped)
            logger.info("Long-vol scanner enabled (config=%s)", cfg_path.name)
        except Exception:
            logger.exception("Long-vol config failed; module disabled")
            long_vol_cfg = None

    # Scheduler
    scheduler = ScannerScheduler(
        client=client,
        universe=universe,
        dispatcher=dispatcher,
        timeframes=s.timeframes_list,
        htf_map=s.htf_map,
        weights=Weights(
            supertrend=s.w_supertrend, ema=s.w_ema, rsi=s.w_rsi,
            adx=s.w_adx, htf=s.w_htf, sr=s.w_sr, vol=s.w_vol,
        ),
        loop_interval_sec=s.scan_loop_interval_sec,
        max_concurrency=s.scan_max_concurrency,
        sig_min_atr_pct=s.sig_min_atr_pct,
        sig_max_atr_pct=s.sig_max_atr_pct,
        sig_min_adx=s.sig_min_adx,
        sig_funding_rate_threshold=s.sig_funding_rate_threshold,
        alloc_cfg=AllocConfig(
            mode=s.alloc_mode,
            top_long=s.alloc_top_long,
            top_short=s.alloc_top_short,
            min_grade=s.alloc_min_grade,
            weighting=s.alloc_weighting,
            cluster_max=s.alloc_cluster_max,
            norm_length=s.alloc_norm_length,
            norm_threshold=s.alloc_norm_threshold,
            ma_filter=s.alloc_ma_filter,
            ma_type=s.alloc_ma_type,
            ma_length=s.alloc_ma_length,
            dual=s.alloc_dual,
            defensive2=s.alloc_defensive2,
            btc_symbol=s.alloc_btc_symbol,
            paxg_symbol=s.alloc_paxg_symbol,
        ),
        radar_enabled=s.radar_enabled,
        radar_dispatch_trend_start=s.radar_dispatch_trend_start,
        radar_cfg=RadarConfig(
            adx_length=s.radar_adx_length,
            enter_adx=s.radar_enter_adx,
            exit_adx=s.radar_exit_adx,
            coil_lookback=s.radar_coil_lookback,
            coil_max_width_pct=s.radar_coil_max_width_pct,
            fresh_flip_days=s.radar_fresh_flip_days,
            late_stage_days=s.radar_late_stage_days,
            late_stage_move_pct=s.radar_late_stage_move_pct,
            kline_limit=s.radar_kline_limit,
            notify=s.radar_notify,
            min_coverage_pct=s.radar_min_coverage_pct,
            setup_lookback_bars=s.radar_setup_lookback_bars,
        ),
        long_vol_enabled=s.long_vol_enabled and long_vol_cfg is not None,
        long_vol_notify=s.long_vol_notify,
        long_vol_cfg=long_vol_cfg,
        long_vol_kline_limit=s.long_vol_kline_limit,
        levier_enabled=s.levier_scan_enabled and levier_cfg is not None,
        levier_notify=s.levier_notify,
        levier_cfg=levier_cfg,
        levier_kline_limit=s.levier_kline_limit,
        channel_enabled=s.channel_enabled and channel_cfg is not None,
        channel_notify=s.channel_notify,
        channel_cfg=channel_cfg,
        channel_timeframes=s.channel_timeframes_list,
        channel_modes=tuple(s.channel_modes_list),
        channel_kline_limit=s.channel_kline_limit,
    )
    await scheduler.start()
    state.scheduler = scheduler

    if paper.enabled:
        try:
            synced = await paper.sync_all(client)
            logger.info(
                "Paper book sync: opened=%s closed=%s checked=%s (never orders)",
                synced.get("opened"), synced.get("closed"), synced.get("checked"),
            )
        except Exception:
            logger.exception("paper startup sync failed (non-fatal)")

    flow_cache = DerivativesFlowCache(
        ttl_sec=s.flow_snapshot_ttl_sec,
        liq_sample_sec=s.flow_liq_sample_sec,
        coinalyze_key=s.coinalyze_api_key or "",
    )
    state.flow_cache = flow_cache
    if s.flow_background_refresh:
        flow_cache.start_background()
        logger.info(
            "Derivatives flow cache armed (ttl=%ss, coinalyze=%s)",
            s.flow_snapshot_ttl_sec,
            bool(s.coinalyze_api_key),
        )

    logger.info("QMIE Scanner ready — TFs=%s min_grade=%s notifiers=%s",
                s.timeframes_list, min_grade.value,
                [n.name for n in notifiers])

    try:
        yield
    finally:
        logger.info("QMIE shutting down")
        if state.flow_cache and state.flow_cache._refresh_task:
            state.flow_cache._refresh_task.cancel()
            try:
                await state.flow_cache._refresh_task
            except asyncio.CancelledError:
                pass
        if state.scheduler:
            await state.scheduler.stop()
        if state.client:
            try: await state.client.close()
            except Exception: logger.exception("client close failed")
        for n in state.notifiers:
            try: await n.close()
            except Exception: logger.exception("notifier close failed")


# ─── App ─────────────────────────────────────────────────────────────────
app = FastAPI(
    title="Iskrel Crypto (Scanner Edition · powered by QMIE engine)",
    version="2.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url=None,
)

# Desk UI on :5173 (or a preview origin) may call :8080 directly when the
# Vite /qmie proxy is missing. Public scanner data; no cookies.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def ip_allowlist(request: Request, call_next):
    if request.url.path == "/webhook" and state.settings and state.settings.webhook_allowlist:
        client = request.client.host if request.client else ""
        xff = request.headers.get("x-forwarded-for", "")
        if xff:
            client = xff.split(",")[0].strip()
        if client not in state.settings.webhook_allowlist:
            logger.warning("Webhook rejected from %s", client)
            return JSONResponse({"error": "ip_not_allowed"},
                                status_code=status.HTTP_403_FORBIDDEN)
    return await call_next(request)


# ─── Endpoints ───────────────────────────────────────────────────────────
@app.get("/")
async def root(request: Request) -> Any:
    dist = find_desk_dist()
    if dist is not None and wants_html(request):
        return FileResponse(dist / "index.html", media_type="text/html")
    return {"name": "Iskrel Crypto", "version": "2.0.0", "ok": True, "engine": "QMIE"}


@app.get("/favicon.svg")
async def desk_favicon() -> FileResponse:
    return desk_file("favicon.svg")


@app.get("/assets/{path:path}")
async def desk_assets(path: str) -> FileResponse:
    return desk_file(f"assets/{path}")


@app.get("/health")
async def health() -> dict[str, Any]:
    db_ok = await state.db.health_check() if state.db else False
    sched_stats = state.scheduler.stats if state.scheduler else {}
    return {
        "status": "ok" if db_ok else "degraded",
        "uptime_sec": round(time.time() - state.start_time, 1),
        "db_ok": db_ok,
        "notifiers": {n.name: "ok" for n in state.notifiers},
        "scanner": sched_stats,
        "data_source": state.settings.scan_data_source if state.settings else None,
        "openai_configured": openai_configured(
            state.settings.openai_api_key if state.settings else None
        ),
        "paper": {
            "enabled": bool(state.settings.paper_enabled) if state.settings else False,
            "places_orders": False,
        },
    }


@app.get("/signals")
async def get_signals(limit: int = 50) -> list[dict[str, Any]]:
    if state.db is None:
        raise HTTPException(503, "db_not_ready")
    limit = max(1, min(500, limit))
    rows = await state.db.recent_signals(limit=limit)
    return [flatten_signal(r) for r in rows]


@app.get("/universe")
async def get_universe() -> dict[str, Any]:
    if state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    syms = await state.scheduler.universe.get()
    return {
        "count": len(syms),
        "timeframes": state.scheduler.timeframes,
        "symbols": syms,
    }


@app.post("/scan/once")
async def scan_once(timeframe: str = "1h") -> dict[str, Any]:
    """Admin: force a one-off scan pass (without waiting for bar close).
    Useful for warmup / sanity checks."""
    if state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    tf = timeframe.lower()
    if tf not in state.scheduler.timeframes:
        raise HTTPException(400, f"timeframe {tf} not in scanner config")
    asyncio.create_task(state.scheduler._scan_pass(tf))
    return {"ok": True, "queued": tf}


@app.get("/allocation")
async def get_allocation() -> dict[str, Any]:
    """Last ranked-allocation plan: which alerts to take and suggested size.
    Does not place orders."""
    if state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    plan = state.scheduler.last_allocation
    if plan is None:
        return {
            "timeframe": None,
            "considered": 0,
            "skipped_grade": 0,
            "slots": [],
            "note": "no_scan_yet",
        }
    return plan.as_dict()


@app.get("/radar")
async def get_radar() -> dict[str, Any]:
    """Last daily Trend Radar snapshot (RGG + coils + breakouts).
    Unranked daily context — does not place orders."""
    if state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    snap = state.scheduler.last_radar
    if snap is None:
        return empty_radar_snapshot(
            enabled=state.scheduler.radar_enabled,
            note="no_radar_yet",
        ).as_dict()
    out = snap.as_dict()
    out.setdefault("enabled", state.scheduler.radar_enabled)
    return out


@app.get("/screens")
async def get_screens(view: str = "all") -> dict[str, Any]:
    """Combo review list: TEMA A/A+ ∪ daily breakout ∪ coils ∪ book.

    unique(symbol). Leaders view is 4h A/A+ only. Not a new score. Never orders.
    """
    if state.db is None or state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    v = (view or "all").strip().lower()
    if v not in VIEWS:
        raise HTTPException(400, f"view must be one of {list(VIEWS)}")
    signals = await state.db.recent_signals(limit=200)
    radar = None
    if state.scheduler.last_radar is not None:
        radar = state.scheduler.last_radar.as_dict()
    allocation = None
    if state.scheduler.last_allocation is not None:
        allocation = state.scheduler.last_allocation.as_dict()
    return build_screens(
        signals=signals, radar=radar, allocation=allocation, view=v,
    )


@app.get("/flow/screener")
async def get_flow_screener(
    timeframe: str = "4h",
    limit: int = 18,
    view: str = "combo",
) -> dict[str, Any]:
    """Flow screeners: OI, CVD, volume profile, TPO-lite, funding, combo.

    Pure flow — not merged with TEMA. Ideas on each row are suggestions.
    Never orders. Never retunes ``W_*``.
    """
    if state.client is None or state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    tf = (timeframe or "4h").strip().lower()
    if tf not in ("1h", "4h"):
        raise HTTPException(400, "timeframe must be 1h or 4h")
    v = (view or "combo").strip().lower()
    if v not in FLOW_VIEWS:
        raise HTTPException(400, f"view must be one of {list(FLOW_VIEWS)}")
    cap = max(1, min(int(limit), 30))
    symbols = await state.scheduler.universe.get()
    if not symbols and state.settings:
        symbols = list(state.settings.symbols_static or [])
    return await build_flow_screener(
        state.client, symbols, timeframe=tf, view=v, max_symbols=cap,
    )


async def _derivatives_flow_handler(symbol: str, refresh: bool = False) -> dict[str, Any]:
    asset = (symbol or "BTC").upper().replace("USDT", "").strip()
    if asset not in FLOW_ASSETS:
        raise HTTPException(400, f"symbol must be one of {sorted(FLOW_ASSETS)}")
    if state.flow_cache is None:
        state.flow_cache = DerivativesFlowCache(
            ttl_sec=state.settings.flow_snapshot_ttl_sec if state.settings else 300,
            liq_sample_sec=state.settings.flow_liq_sample_sec if state.settings else 20,
            coinalyze_key=(state.settings.coinalyze_api_key or "") if state.settings else "",
        )
    try:
        return await state.flow_cache.get(asset, force=refresh)
    except Exception as e:
        raise HTTPException(503, f"flow_snapshot_failed: {e}") from e


@app.get("/api/flow")
async def get_api_flow(symbol: str = "BTC", refresh: bool = False) -> dict[str, Any]:
    """FlowX-style derivatives snapshot: price, CVD, OI, funding, liquidations, levels."""
    return await _derivatives_flow_handler(symbol, refresh=refresh)


@app.get("/flow/snapshot")
async def get_flow_snapshot(symbol: str = "BTC", refresh: bool = False) -> dict[str, Any]:
    """Desk proxy path for derivatives flow snapshot."""
    return await _derivatives_flow_handler(symbol, refresh=refresh)


@app.get("/flow/ideas/{symbol}")
async def get_flow_ideas(symbol: str, timeframe: str = "4h") -> dict[str, Any]:
    """Rule-based trade ideas for one symbol. Manual review only."""
    if state.client is None:
        raise HTTPException(503, "scanner_not_ready")
    tf = (timeframe or "4h").strip().lower()
    if tf not in ("1h", "4h"):
        raise HTTPException(400, "timeframe must be 1h or 4h")
    row = await flow_row_for_symbol(state.client, symbol, timeframe=tf)
    return {
        "places_orders": False,
        "symbol": row["symbol"],
        "timeframe": tf,
        "data_source": state.client.name,
        "ideas": row.get("ideas") or [],
        "note": "Suggestions for manual entry. Iskrel Crypto does not execute or size positions.",
    }


@app.post("/radar/once")
async def radar_once(notify: bool = False) -> dict[str, Any]:
    """Admin: force a daily Trend Radar pass (no wait for next 1D close).

    Default notify=false so forced runs cannot spam Discord. Pass
    ``?notify=true`` only when you intentionally want a digest.
    """
    if state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    if not state.scheduler.radar_enabled:
        raise HTTPException(400, "radar_disabled")
    result = await state.scheduler.request_radar_once(notify=notify)
    if not result.get("ok") and result.get("reason") == "radar_disabled":
        raise HTTPException(400, "radar_disabled")
    return result


@app.get("/longvol/candidates")
async def longvol_candidates(alert_only: bool = False) -> dict[str, Any]:
    """Last closed-bar long-vol scan across the universe (read-only)."""
    if state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    rows = list(state.scheduler.last_long_vol or [])
    if alert_only:
        rows = [r for r in rows if r.get("alert")]
    return {
        "enabled": state.scheduler.long_vol_enabled,
        "count": len(rows),
        "stats": {
            "long_vol_passes": state.scheduler.stats.get("long_vol_passes"),
            "long_vol_alerts": state.scheduler.stats.get("long_vol_alerts"),
            "last_long_vol_at": state.scheduler.stats.get("last_long_vol_at"),
        },
        "candidates": rows,
    }


@app.post("/longvol/once")
async def longvol_once(notify: bool | None = None) -> dict[str, Any]:
    """Admin: force one 15m long-vol pass. Default uses LONG_VOL_NOTIFY."""
    if state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    if not state.scheduler.long_vol_enabled:
        raise HTTPException(400, "long_vol_disabled")
    prev = state.scheduler.long_vol_notify
    if notify is not None:
        state.scheduler.long_vol_notify = notify
    try:
        await state.scheduler._long_vol_pass()
    finally:
        state.scheduler.long_vol_notify = prev
    return {
        "ok": True,
        "notified": prev if notify is None else notify,
        "candidates": len(state.scheduler.last_long_vol or []),
        "alerts": state.scheduler.stats.get("long_vol_alerts"),
    }


@app.get("/channel/candidates")
async def channel_candidates(timeframe: str | None = None) -> dict[str, Any]:
    """Last channel scan rows (Donchian + ATR breakout / mean reversion)."""
    if state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    rows = list(state.scheduler.last_channel or [])
    if timeframe:
        tf = timeframe.strip().lower()
        rows = [r for r in rows if (r.get("timeframe") or "").lower() == tf]
    return {
        "enabled": state.scheduler.channel_enabled,
        "timeframes": state.scheduler.channel_timeframes,
        "modes": list(state.scheduler.channel_modes),
        "count": len(rows),
        "stats": {
            "channel_passes": state.scheduler.stats.get("channel_passes"),
            "channel_alerts": state.scheduler.stats.get("channel_alerts"),
            "last_channel_at": state.scheduler.stats.get("last_channel_at"),
        },
        "candidates": rows,
    }


@app.post("/channel/once")
async def channel_once(
    tf: str = "4h",
    notify: bool | None = None,
) -> dict[str, Any]:
    """Admin: force one channel pass for a timeframe (15m, 1h, 4h, 1d)."""
    if state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    if not state.scheduler.channel_enabled:
        raise HTTPException(400, "channel_disabled")
    tfl = tf.strip().lower()
    if tfl not in state.scheduler.channel_timeframes:
        raise HTTPException(400, f"timeframe_not_enabled: {tfl}")
    prev = state.scheduler.channel_notify
    if notify is not None:
        state.scheduler.channel_notify = notify
    try:
        await state.scheduler._channel_pass(tfl)
    finally:
        state.scheduler.channel_notify = prev
    return {
        "ok": True,
        "timeframe": tfl,
        "notified": prev if notify is None else notify,
        "setups": len(state.scheduler.last_channel or []),
        "channel_alerts": state.scheduler.stats.get("channel_alerts"),
    }


@app.get("/levier/leaderboard")
async def levier_leaderboard() -> dict[str, Any]:
    if state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    snap = state.scheduler.last_levier or {}
    return {
        "enabled": state.scheduler.levier_enabled,
        "stats": {
            "levier_passes": state.scheduler.stats.get("levier_passes"),
            "levier_alerts": state.scheduler.stats.get("levier_alerts"),
            "last_levier_at": state.scheduler.stats.get("last_levier_at"),
        },
        "leaderboard": snap.get("leaderboard") or [],
        "gainers_yesterday": snap.get("gainers_yesterday") or [],
        "generated_at": snap.get("generated_at"),
    }


@app.get("/levier/gainers")
async def levier_gainers(limit: int = 50) -> dict[str, Any]:
    """#CryptoGainers — yesterday's movers and forward % since first 30m sighting."""
    if state.db is None:
        raise HTTPException(503, "db_not_ready")
    rows = await state.db.list_levier_gainers(limit=min(limit, 200))
    return {"count": len(rows), "rows": rows}


@app.post("/levier/once")
async def levier_once(notify: bool | None = None) -> dict[str, Any]:
    if state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    if not state.scheduler.levier_enabled:
        raise HTTPException(400, "levier_disabled")
    prev = state.scheduler.levier_notify
    if notify is not None:
        state.scheduler.levier_notify = notify
    try:
        await state.scheduler._levier_pass()
    finally:
        state.scheduler.levier_notify = prev
    board = (state.scheduler.last_levier or {}).get("leaderboard") or []
    return {"ok": True, "leaders": len(board), "alerts": state.scheduler.stats.get("levier_alerts")}


@app.get("/agents/briefing")
async def agents_briefing() -> dict[str, Any]:
    """Six read-only specialist agents. Isolated failures. Never orders.
    Analysis agent here is armed/not only — it does not call OpenAI."""
    if state.db is None:
        raise HTTPException(503, "db_not_ready")
    signals = await state.db.recent_signals(limit=50)
    radar = None
    allocation = None
    if state.scheduler is not None:
        if state.scheduler.last_radar is not None:
            radar = state.scheduler.last_radar.as_dict()
        if state.scheduler.last_allocation is not None:
            allocation = state.scheduler.last_allocation.as_dict()
    return await run_briefing(
        signals=signals,
        radar=radar,
        allocation=allocation,
        db_path=Path(state.db.path),
    )


@app.get("/agents/desk")
async def agents_desk() -> dict[str, Any]:
    """Hedge-fund DAG analog. Suggested decisions only. quantity always 0."""
    if state.db is None:
        raise HTTPException(503, "db_not_ready")
    signals = await state.db.recent_signals(limit=50)
    radar = None
    allocation = None
    if state.scheduler is not None:
        if state.scheduler.last_radar is not None:
            radar = state.scheduler.last_radar.as_dict()
        if state.scheduler.last_allocation is not None:
            allocation = state.scheduler.last_allocation.as_dict()
    return run_desk(signals=signals, radar=radar, allocation=allocation)


@app.get("/agents/checklist/{signal_id}")
async def agents_checklist(signal_id: int) -> dict[str, Any]:
    if state.db is None:
        raise HTTPException(503, "db_not_ready")
    row = await state.db.get_signal(signal_id)
    if row is None:
        raise HTTPException(404, "signal_not_found")
    radar = None
    if state.scheduler is not None and state.scheduler.last_radar is not None:
        radar = state.scheduler.last_radar.as_dict()
    return evaluate_native(row, radar=radar).as_dict()


@app.get("/guide")
async def get_guide() -> dict[str, Any]:
    """Operator trading guide. Not a score. Never orders."""
    return trading_guide()


@app.get("/paper")
async def get_paper() -> dict[str, Any]:
    if state.paper is None:
        raise HTTPException(503, "paper_not_ready")
    snap = await state.paper.snapshot()
    snap["places_orders"] = False
    return snap


@app.get("/charts/book")
async def get_charts_book(limit: int = 500) -> dict[str, Any]:
    """Cumulative paper/manual PnL. Starting equity 0. Never orders."""
    if state.db is None:
        raise HTTPException(503, "db_not_ready")
    limit = max(1, min(2000, limit))
    fills = await state.db.recent_fills(limit=limit)
    payload = equity_payload(fills)
    payload["limit"] = limit
    return payload


@app.get("/charts/price")
async def get_charts_price(
    symbol: str,
    timeframe: str = "1h",
    limit: int = 180,
) -> dict[str, Any]:
    """Closed-bar OHLC + trade marks for one symbol. SVG JSON. Never orders."""
    if state.db is None:
        raise HTTPException(503, "db_not_ready")
    sym = (symbol or "").upper().replace("-", "").replace(".P", "")
    if not sym.endswith("USDT") or not sym[:-4].isalnum() or len(sym) < 7:
        raise HTTPException(400, "symbol_must_be_usdt_perp")
    tf = (timeframe or "1h").lower()
    if tf not in ALLOWED_CHART_TFS:
        raise HTTPException(400, "bad_timeframe")
    lim = max(20, min(300, limit))
    fills = await state.db.fills_for_symbol(sym, limit=200)
    payload: dict[str, Any] = {
        "symbol": sym,
        "timeframe": tf,
        "places_orders": False,
        "bars": [],
        "trades": trades_payload(fills),
        "fills": len(fills),
        "note": None,
    }
    if state.client is None:
        payload["note"] = "client_not_ready"
        return payload
    try:
        df = await state.client.fetch_klines(sym, tf, limit=lim)
    except Exception as e:
        logger.warning("charts klines failed %s %s: %s", sym, tf, e)
        payload["note"] = "klines_unavailable"
        return payload
    if df is None or getattr(df, "empty", True):
        payload["note"] = "no_klines"
        return payload
    payload["bars"] = bars_payload(df)
    payload["trades"] = align_trades(payload["bars"], payload["trades"], chart_tf=tf)
    return payload


@app.post("/paper/sync")
async def post_paper_sync() -> dict[str, Any]:
    """Backfill paper fills for stored entries and mark SL/TP exits.

    Never places orders. Uses closed klines only.
    """
    if state.paper is None:
        raise HTTPException(503, "paper_not_ready")
    if not state.paper.enabled:
        raise HTTPException(400, "paper_disabled")
    result = await state.paper.sync_all(state.client)
    result["places_orders"] = False
    return result


@app.get("/agents/analysis/{signal_id}")
async def agents_analysis(signal_id: int) -> dict[str, Any]:
    """On-demand overlay: status + Invalidation / Current / T1 / T2 + Take.

    Prices are stamped from scanner ATR SL/TP after any LLM response.
    Empty OPENAI_API_KEY uses the deterministic template. Not a grade.
    """
    if state.db is None:
        raise HTTPException(503, "db_not_ready")
    row = await state.db.get_signal(signal_id)
    if row is None:
        raise HTTPException(404, "signal_not_found")
    radar = None
    if state.scheduler is not None and state.scheduler.last_radar is not None:
        radar = state.scheduler.last_radar.as_dict()
    s = state.settings
    return await analyze_signal(
        row,
        api_key=s.openai_api_key if s else None,
        model=s.openai_model if s else "gpt-4.1-mini",
        timeout_sec=s.openai_timeout_sec if s else 20.0,
        base_url=s.openai_base_url if s else "https://api.openai.com/v1",
        radar=radar,
    )


async def _maybe_notify_journal_drift() -> None:
    s = state.settings
    if s is None or s.journal_oos_win_pct is None or state.db is None:
        return
    stats = await state.db.journal_stats(grades=("A+", "A"))
    msg = drift_message(
        live_win_pct=float(stats["win_pct"]),
        baseline=s.journal_oos_win_pct,
        closed=int(stats["closed"]),
        min_fills=s.journal_min_fills,
        pts=s.journal_drift_pts,
    )
    if not msg:
        return
    logger.warning("%s", msg)
    await asyncio.gather(
        *(n.send_text(msg) for n in state.notifiers if n.enabled),
        return_exceptions=True,
    )


@app.post("/journal")
async def post_journal(body: JournalCreate) -> dict[str, Any]:
    if state.db is None:
        raise HTTPException(503, "db_not_ready")
    try:
        row = await create_fill(state.db, body)
    except JournalError as e:
        raise HTTPException(e.status, e.detail)
    await _maybe_notify_journal_drift()
    return row


@app.get("/journal")
async def get_journal(limit: int = 50) -> list[dict[str, Any]]:
    if state.db is None:
        raise HTTPException(503, "db_not_ready")
    limit = max(1, min(500, limit))
    return await state.db.recent_fills(limit=limit)


@app.get("/journal/stats")
async def get_journal_stats(grades: str = "A+,A") -> dict[str, Any]:
    if state.db is None:
        raise HTTPException(503, "db_not_ready")
    parsed = tuple(g.strip() for g in grades.split(",") if g.strip()) or None
    return await state.db.journal_stats(grades=parsed)


@app.patch("/journal/{fill_id}")
async def patch_journal(fill_id: int, body: JournalClose) -> dict[str, Any]:
    if state.db is None:
        raise HTTPException(503, "db_not_ready")
    try:
        row = await close_fill(state.db, fill_id, body)
    except JournalError as e:
        raise HTTPException(e.status, e.detail)
    await _maybe_notify_journal_drift()
    return row


@app.post("/webhook")
async def webhook(
    request: Request,
    token: str | None = None,
    x_qmie_signature: str | None = Header(default=None, alias="X-QMIE-Signature"),
    x_qmie_timestamp: str | None = Header(default=None, alias="X-QMIE-Timestamp"),
) -> dict[str, Any]:
    """Optional ingress for Pine-side alerts (e.g. from the visualizer
    indicator). Re-broadcasts to the same notifier fan-out.

    TradingView cannot send HMAC headers. Put ``?token=WEBHOOK_SECRET``
    on the webhook URL, or send ``X-QMIE-Signature``.
    """
    s = state.settings
    if s is None or state.dispatcher is None:
        raise HTTPException(503, "service_starting")

    body = await request.body()
    if not body:
        raise HTTPException(400, "empty_body")

    if s.webhook_require_hmac:
        token_ok = verify_webhook_token(s.webhook_secret, token)
        if not token_ok and not verify_signature(s.webhook_secret, body, x_qmie_signature):
            raise HTTPException(401, "bad_signature")
    if x_qmie_timestamp:
        try:
            ts = float(x_qmie_timestamp)
            if abs(time.time() - ts) > s.webhook_max_age_sec:
                raise HTTPException(401, "stale_request")
        except (TypeError, ValueError):
            raise HTTPException(400, "bad_timestamp")

    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(400, "bad_json")
    try:
        sig = TVSignal.model_validate(payload)
    except ValidationError as e:
        raise HTTPException(422, e.errors())

    dispatched = await state.dispatcher.dispatch_inbound(sig)
    return {"ok": True, "duplicate": not dispatched, "broadcast": dispatched}


# ─── Entry point ─────────────────────────────────────────────────────────
if __name__ == "__main__":
    import uvicorn
    s = get_settings()
    uvicorn.run("main:app", host=s.host, port=s.port,
                log_level=s.log_level.lower(), workers=s.workers)
