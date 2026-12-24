"""
QMIE — FastAPI App  (Scanner Edition)
=====================================
This server runs a *crypto-only* multi-symbol scanner in the background
and dispatches A/A+ signals to Discord and/or Telegram. It does NOT
execute trades.

Endpoints:
  GET  /                      desk HTML (if built) or JSON version
  GET  /health                operational status (DB, scanner, notifiers)
  GET  /platform/hub          Iskrel Command — lane counts + feed preview (never orders)
  GET  /signals               last N dispatched alerts
  GET  /universe              the symbol set the next pass will scan
  POST /scan/once             admin: force an immediate scan pass on a TF
  GET  /allocation            last ranked-allocation plan (suggested size, not orders)
  GET  /screens               combo review list (unique symbol, never orders)
  GET  /scan/volatility       ATR% rank on signal timeframe (volatility tape)
  GET  /flow/screener         bar-close OI + bar-CVD context (desk Flow module)
  GET  /api/flow              derivatives flow snapshot (BTC/ETH/SOL, cached)
  GET  /flow/snapshot         alias of /api/flow
  GET  /radar                 last daily Trend Radar snapshot (RGG + coils)
  POST /radar/once            admin: force an immediate daily radar pass
  GET  /longvol/candidates    last 15m long-vol scan (gates + features)
  POST /longvol/once          admin: force one long-vol pass (alerts if enabled)
  GET  /channel/candidates    last channel scan rows (all TFs)
  POST /channel/once          admin: force channel pass (?tf=4h, notify)
  GET  /bw/candidates         exhaustion-zone breakout + mean-reversion rows
  POST /bw/once               admin: force one exhaustion-zone pass (?tf=15m)
  GET  /levier/leaderboard    30m tape leaderboard (#LevierScan-style)
  POST /levier/once           admin: force one LeveriScan pass
  GET  /rules/catalog         rule catalogue (tickdeck-style copy)
  GET  /rules/screener        multi-rule screener on universe (not TEMA)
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
  GET  /journal/log           saved entries + walk-forward outcomes
  POST /journal/log/walk      walk each open entry on later closed bars
  PATCH /journal/{id}         set exit price on a fill
  GET  /journal/stats         win rate / R from fills (optional grade filter)
  POST /webhook               OPTIONAL: receive Pine alerts (HMAC) and
                              re-broadcast through the same notifiers.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager
from typing import Any

from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import ValidationError

from desk_static import desk_file, find_desk_dist, wants_html

from config import Settings, get_settings
from db import Database
from models import Grade, JournalClose, JournalCreate, TVSignal
from notifiers import DiscordNotifier, Notifier, TelegramNotifier
from notifiers.discord_ftmo_mirror import FtmoMirrorDiscordNotifier
from notifiers.discord_routing import RoutedDiscordNotifier
from notifiers.routing import (
    discord_liq_accepts,
    discord_main_accepts,
    discord_sd_accepts,
)
from ftmo import FtmoSymbolRegistry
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
from trade_notify import discord_reply_for_closed_fill
from guide import trading_guide
from screens import VIEWS, build_screens
from scanner.flow_metrics import VIEWS as FLOW_VIEWS, build_flow_screener, flow_row_for_symbol
from scanner.derivatives_flow import FLOW_ASSETS, DerivativesFlowCache
from scanner.flow_orderflow import build_orderflow_payload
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
        self.rule_engine_cfg = None
        self.paper: PaperBook | None = None
        self.flow_cache: DerivativesFlowCache | None = None
        self.ftmo_symbols: FtmoSymbolRegistry | None = None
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

    ftmo_registry = FtmoSymbolRegistry(
        api_url=s.ftmo_symbols_api_url,
        ttl_sec=s.ftmo_symbols_ttl_sec,
    )
    await ftmo_registry.refresh(force=True)
    state.ftmo_symbols = ftmo_registry

    # Notifiers
    notifiers: list[Notifier] = []
    sd_webhook_armed = bool(
        s.discord_sd_enabled and s.discord_sd_webhook_url
    )
    liq_webhook_armed = bool(
        s.discord_liq_enabled and s.discord_liq_webhook_url
    )
    if s.discord_enabled and s.discord_webhook_url:
        d_kw: dict = {
            "username": s.discord_username,
            "avatar_url": s.discord_avatar_url or "",
        }
        route_map = dict(s.discord_webhook_routes_map)
        if sd_webhook_armed and s.discord_sd_webhook_url:
            route_map["iskrel_sd"] = s.discord_sd_webhook_url
        if liq_webhook_armed and s.discord_liq_webhook_url:
            route_map["iskrel_liq"] = s.discord_liq_webhook_url
        if route_map:
            discord_core: Notifier = RoutedDiscordNotifier(
                default_webhook=s.discord_webhook_url,
                routes=route_map,
                **d_kw,
            )
            logger.info(
                "Discord notifier armed (routed keys=%s)",
                sorted(route_map.keys()),
            )
        else:
            discord_core = DiscordNotifier(
                webhook_url=s.discord_webhook_url,
                **d_kw,
                accepts_signal=(
                    lambda sig: discord_main_accepts(
                        sig,
                        sd_webhook_armed=sd_webhook_armed,
                        liq_webhook_armed=liq_webhook_armed,
                    )
                    if (sd_webhook_armed or liq_webhook_armed)
                    else None
                ),
            )
            logger.info("Discord notifier armed")
        discord_out: Notifier = discord_core
        if (
            s.discord_ftmo_mirror_enabled
            and s.discord_webhook_ftmo_mirror
        ):
            discord_out = FtmoMirrorDiscordNotifier(
                discord_core,
                ftmo_webhook=s.discord_webhook_ftmo_mirror,
                is_ftmo_symbol=ftmo_registry.contains,
                mirror_paper_exits=s.discord_ftmo_mirror_paper_exits,
                **d_kw,
            )
            logger.info(
                "Discord FTMO mirror armed (%d crypto symbols)",
                len(ftmo_registry.symbols()),
            )
        notifiers.append(discord_out)
        if sd_webhook_armed and not route_map:
            notifiers.append(
                DiscordNotifier(
                    webhook_url=s.discord_sd_webhook_url or "",
                    username=s.discord_sd_username,
                    avatar_url=s.discord_avatar_url or "",
                    notifier_name="discord_sd",
                    accepts_signal=discord_sd_accepts,
                )
            )
            logger.info("Discord S/D webhook armed (Iskrel-SD lane only)")
        elif sd_webhook_armed and route_map.get("iskrel_sd"):
            logger.info("Iskrel-SD alerts routed via discord iskrel_sd bucket")
        if liq_webhook_armed and not route_map.get("iskrel_liq"):
            notifiers.append(
                DiscordNotifier(
                    webhook_url=s.discord_liq_webhook_url or "",
                    username=s.discord_liq_username,
                    avatar_url=s.discord_avatar_url or "",
                    notifier_name="discord_liq",
                    accepts_signal=discord_liq_accepts,
                )
            )
            logger.info("Discord liq webhook armed (Iskrel-Liq + Iskrel-LiqCh)")
        elif liq_webhook_armed and route_map.get("iskrel_liq"):
            logger.info("Iskrel-Liq alerts routed via discord iskrel_liq bucket")
    if s.telegram_enabled and s.telegram_bot_token and s.telegram_chat_id:
        notifiers.append(TelegramNotifier(
            bot_token=s.telegram_bot_token,
            chat_id=s.telegram_chat_id,
        ))
        logger.info("Telegram notifier armed")
    state.notifiers = notifiers

    # Exchange data client
    client = get_client(
        s.scan_data_source,
        timeout=s.scan_data_timeout_sec,
        binance_min_request_interval_sec=s.scan_binance_min_interval_sec,
    )
    from scanner.market_data_cache import CachedMarketDataClient

    client = CachedMarketDataClient(client)
    state.client = client

    # Universe
    universe = SymbolUniverse(
        client,
        static_symbols=s.symbols_static,
        auto_top_n=s.scan_auto_universe_top_n,
        min_quote_volume=s.scan_min_24h_quote_volume,
        binance_tradfi_categories=s.binance_tradfi_categories,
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
    async def _on_fill_closed(fill_row: dict[str, Any]) -> None:
        if not s.paper_notify_exits or state.db is None:
            return
        await discord_reply_for_closed_fill(
            state.db, state.notifiers, fill=fill_row
        )

    paper = PaperBook(
        db,
        enabled=s.paper_enabled,
        notional_usdt=s.paper_notional_usdt,
        notify_exits=s.paper_notify_exits,
        on_fill_closed=_on_fill_closed if s.paper_notify_exits else None,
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

    bw_exh_cfg = None
    if s.bw_exh_enabled:
        try:
            from bw_exh.config import BwConfig

            bw_exh_cfg = BwConfig(
                min_score=s.bw_exh_min_score,
                z_entry=s.bw_exh_z_entry,
                min_rr=s.bw_exh_min_rr,
                fallback_rr=s.bw_exh_fallback_rr,
            )
            logger.info(
                "Exhaustion-zone book enabled (tfs=%s)",
                ",".join(s.bw_exh_timeframes_list),
            )
        except Exception:
            logger.exception("Exhaustion-zone config failed; module disabled")
            bw_exh_cfg = None

    rule_engine_cfg = None
    if s.rule_engine_enabled:
        try:
            from rule_engine.config import load_rule_engine_config

            rp = Path(__file__).resolve().parent / s.rule_engine_config_path
            yaml_cfg = load_rule_engine_config(rp)
            from rule_engine.profile_store import load_merged_config

            rule_engine_cfg = await load_merged_config(db, yaml_cfg)
            logger.info("Rule engine enabled (config=%s)", rp.name)
        except Exception:
            logger.exception("Rule engine config failed; /rules/screener disabled")
            rule_engine_cfg = None
    state.rule_engine_cfg = rule_engine_cfg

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
        radar_max_concurrency=s.radar_max_concurrency,
        radar_warmup_delay_sec=s.radar_warmup_delay_sec,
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
        bw_exh_enabled=s.bw_exh_enabled and bw_exh_cfg is not None,
        bw_exh_notify=s.bw_exh_notify,
        bw_exh_cfg=bw_exh_cfg,
        bw_exh_timeframes=s.bw_exh_timeframes_list,
        bw_exh_kline_limit=s.bw_exh_kline_limit,
        iskrel_sd_enabled=s.iskrel_sd_enabled,
        iskrel_sd_notify=s.iskrel_sd_notify,
        iskrel_sd_timeframes=s.iskrel_sd_timeframes_list,
        iskrel_sd_lane=s.iskrel_sd_lane,
        iskrel_sd_require_exhaustion=s.iskrel_sd_require_exhaustion,
        iskrel_sd_require_tema=s.iskrel_sd_require_tema,
        iskrel_sd_min_grade=s.iskrel_sd_min_grade,
        iskrel_sd_kline_limit=s.iskrel_sd_kline_limit,
        iskrel_sd_tp_rr=s.iskrel_sd_tp_rr,
        iskrel_sd_exhaustion_cfg=s.iskrel_sd_exhaustion_config,
        iskrel_liq_enabled=s.iskrel_liq_enabled,
        iskrel_liq_notify=s.iskrel_liq_notify,
        iskrel_liq_timeframes=s.iskrel_liq_timeframes_list,
        iskrel_liq_require_tema=s.iskrel_liq_require_tema,
        iskrel_liq_min_grade=s.iskrel_liq_min_grade,
        iskrel_liq_kline_limit=s.iskrel_liq_kline_limit,
        iskrel_liq_eq_tol_atr=s.iskrel_liq_eq_tol_atr,
        iskrel_liq_min_touches=s.iskrel_liq_min_touches,
        iskrel_liq_penetration_atr=s.iskrel_liq_penetration_atr,
        iskrel_liq_impulse_range_atr=s.iskrel_liq_impulse_range_atr,
        iskrel_liq_min_wick_pct=s.iskrel_liq_min_wick_pct,
        iskrel_liq_min_tp_rr=s.iskrel_liq_min_tp_rr,
        iskrel_liq_channel_enabled=s.iskrel_liq_channel_enabled,
        iskrel_liq_channel_min_tp_rr=s.iskrel_liq_channel_min_tp_rr,
        iskrel_liq_channel_compression=s.iskrel_liq_channel_compression,
        iskrel_liq_channel_max_width_atr=s.iskrel_liq_channel_max_width_atr,
        iskrel_liq_channel_structure_lookback=s.iskrel_liq_channel_structure_lookback,
        iskrel_liq_mtf_ema_enabled=s.iskrel_liq_mtf_ema_enabled,
        iskrel_liq_mtf_ema_len=s.iskrel_liq_mtf_ema_len,
        iskrel_liq_mtf_ema_apply_timeframes=s.iskrel_liq_mtf_ema_apply_timeframes_list,
        iskrel_liq_mtf_ema_check_tfs=s.iskrel_liq_mtf_ema_check_tfs_list,
        setup_trend_filter_enabled=s.setup_trend_filter_enabled,
        setup_trend_filter_tf=s.setup_trend_filter_tf,
        setup_trend_filter_ema_len=s.setup_trend_filter_ema_len,
        rule_engine_enabled=(
            s.rule_engine_enabled
            and s.rule_engine_live_scan
            and rule_engine_cfg is not None
        ),
        rule_engine_notify=s.rule_engine_notify,
        rule_engine_cfg=rule_engine_cfg,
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
        if state.ftmo_symbols:
            try:
                await state.ftmo_symbols.close()
            except Exception:
                logger.exception("ftmo symbol registry close failed")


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


@app.get("/platform/hub")
async def get_platform_hub() -> dict[str, Any]:
    """Mission-control aggregate for the desk Command tab. Read-only."""
    if state.db is None or state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    from platform_hub import build_hub_payload

    stats = dict(state.scheduler.stats or {})
    s = state.settings
    rule_feed: list[dict[str, Any]] = []
    if state.rule_engine_cfg is not None:
        from rule_engine.ledger import feed_room_state, graduation_status

        rows = await state.db.recent_rule_fires(limit=8)
        rule_ids = {str(r.get("rule_id") or "") for r in rows}
        resolved_totals = {
            rid: await state.db.count_rule_resolved_matches(rid) for rid in rule_ids if rid
        }
        for row in rows:
            rid = str(row.get("rule_id") or "")
            matches = resolved_totals.get(rid, 0)
            outcome = row.get("outcome_status") or "OPEN"
            rule_feed.append(
                {
                    "rule_id": row.get("rule_id"),
                    "symbol": row.get("symbol"),
                    "timeframe": row.get("timeframe"),
                    "side": row.get("side"),
                    "signal_price": row.get("signal_price"),
                    "fired_at": row.get("fired_at"),
                    "rule_status": graduation_status(matches),
                    "room_state": feed_room_state(
                        stage=str(row.get("stage") or "triggered"),
                        outcome_status=str(outcome),
                    ),
                }
            )
    sig_rows = await state.db.recent_signals(limit=8)
    signal_preview = [flatten_signal(r) for r in sig_rows]
    radar_summary = None
    if state.scheduler.last_radar is not None:
        snap = state.scheduler.last_radar
        radar_summary = {
            "status": snap.status,
            "green": snap.green,
            "grey": snap.grey,
            "red": snap.red,
            "as_of": snap.as_of,
        }
    rules_n = 0
    if state.rule_engine_cfg is not None:
        rules_n = len(state.rule_engine_cfg.rules_enabled or [])
    return build_hub_payload(
        stats=stats,
        data_source=s.scan_data_source if s else None,
        paper_enabled=bool(s.paper_enabled) if s else False,
        channel_enabled=bool(state.scheduler.channel_enabled),
        channel_rows=list(state.scheduler.last_channel or []),
        long_vol_enabled=bool(state.scheduler.long_vol_enabled),
        long_vol_rows=list(state.scheduler.last_long_vol or []),
        rule_engine_enabled=bool(state.scheduler.rule_engine_enabled),
        rule_feed_preview=rule_feed,
        signal_preview=signal_preview,
        radar_summary=radar_summary,
        rules_enabled_count=rules_n,
        bw_enabled=bool(state.scheduler.bw_exh_enabled),
        bw_rows=list(state.scheduler.last_bw_exh or []),
    )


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
        "sig_min_adx": state.settings.sig_min_adx if state.settings else None,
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
    out: dict[str, Any] = {
        "count": len(syms),
        "timeframes": state.scheduler.timeframes,
        "symbols": syms,
    }
    cats = getattr(state.scheduler.universe, "binance_tradfi_categories", None)
    if cats:
        out["binance_tradfi_categories"] = sorted(cats)
    return out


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
    channel_rows = list(state.scheduler.last_channel or [])
    return build_screens(
        signals=signals,
        radar=radar,
        allocation=allocation,
        channel_rows=channel_rows,
        view=v,
    )


@app.get("/scan/volatility")
async def get_scan_volatility(
    timeframe: str = "4h",
    limit: int = 30,
) -> dict[str, Any]:
    """Wilder ATR(14) as % of price on the scan timeframe — volatility tape.

    Uses the same universe as the TEMA scanner. Not a new score. Never orders.
    """
    from dataclasses import asdict

    from scanner.range_measures import scan_atr_volatility

    if state.client is None or state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    tf = (timeframe or "4h").strip().lower()
    if tf not in ("1h", "4h", "1d"):
        raise HTTPException(400, "timeframe must be 1h, 4h, or 1d")
    cap = max(1, min(int(limit), 50))
    symbols = await state.scheduler.universe.get()
    if not symbols and state.settings:
        symbols = list(state.settings.symbols_static or [])
    if not symbols:
        return {
            "places_orders": False,
            "timeframe": tf,
            "count": 0,
            "rows": [],
            "note": "empty_universe",
        }

    sem = state.scheduler.sem

    async def fetch(sym: str):
        async with sem:
            try:
                return sym, await state.client.fetch_klines(sym, tf, limit=300)
            except Exception:
                return sym, None

    gathered = await asyncio.gather(*(fetch(s) for s in symbols))
    panels: dict = {}
    for sym, df in gathered:
        if df is not None and len(df) >= 20:
            panels[sym] = df
    ranked = scan_atr_volatility(panels, timeframe=tf, top_n=cap)
    return {
        "places_orders": False,
        "data_source": state.client.name,
        "timeframe": tf,
        "count": len(ranked),
        "rows": [asdict(r) for r in ranked],
        "note": "ATR% on signal TF; OOS band 0.4–4.0 matches frozen walk-forward gates.",
    }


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
    cap = max(1, min(int(limit), 40))
    symbols = await state.scheduler.universe.get()
    if not symbols and state.settings:
        symbols = list(state.settings.symbols_static or [])
    if state.db is not None and tf == "4h":
        cached = await state.db.latest_flow_snapshots(tf, limit=cap)
        if len(cached) >= min(4, cap):
            from scanner.flow_metrics import _attach_scores, _sort_rows

            _attach_scores(cached)
            _sort_rows(cached, v)
            return {
                "places_orders": False,
                "data_source": state.client.name,
                "timeframe": tf,
                "view": v,
                "cached": True,
                "rows": cached,
                "note": "Served from 4h flow_snapshots (bar-close cache).",
            }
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


@app.get("/flow/orderflow/{symbol}")
async def get_flow_orderflow(symbol: str, timeframe: str = "4h", limit: int = 48) -> dict[str, Any]:
    """Bar delta, CVD series, OI context, liquidation price bands (realized or model)."""
    if state.client is None:
        raise HTTPException(503, "scanner_not_ready")
    tf = (timeframe or "4h").strip().lower()
    if tf not in ("1h", "4h"):
        raise HTTPException(400, "timeframe must be 1h or 4h")
    cap = max(12, min(int(limit), 120))
    return await build_orderflow_payload(state.client, symbol, timeframe=tf, limit=cap)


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


@app.get("/bw/candidates")
async def bw_candidates(timeframe: str | None = None) -> dict[str, Any]:
    """Last exhaustion-zone book: Donchian breakout and episode mean reversion."""
    if state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    rows = list(state.scheduler.last_bw_exh or [])
    if timeframe:
        tf = timeframe.strip().lower()
        rows = [r for r in rows if (r.get("timeframe") or "").lower() == tf]
    return {
        "places_orders": False,
        "enabled": state.scheduler.bw_exh_enabled,
        "timeframes": state.scheduler.bw_exh_timeframes,
        "count": len(rows),
        "stats": {
            "bw_exh_passes": state.scheduler.stats.get("bw_exh_passes"),
            "bw_exh_alerts": state.scheduler.stats.get("bw_exh_alerts"),
            "last_bw_exh_at": state.scheduler.stats.get("last_bw_exh_at"),
        },
        "candidates": rows,
    }


@app.post("/bw/once")
async def bw_once(
    tf: str = "15m",
    notify: bool | None = None,
) -> dict[str, Any]:
    """Admin: force one exhaustion-zone pass. Default notify follows BW_EXH_NOTIFY."""
    if state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    if not state.scheduler.bw_exh_enabled:
        raise HTTPException(400, "bw_exh_disabled")
    tfl = tf.strip().lower()
    if tfl not in state.scheduler.bw_exh_timeframes:
        raise HTTPException(400, f"timeframe_not_enabled: {tfl}")
    prev = state.scheduler.bw_exh_notify
    if notify is not None:
        state.scheduler.bw_exh_notify = notify
    try:
        await state.scheduler._bw_exh_pass(tfl)
    finally:
        state.scheduler.bw_exh_notify = prev
    rows = [
        r for r in (state.scheduler.last_bw_exh or [])
        if (r.get("timeframe") or "").lower() == tfl
    ]
    return {
        "ok": True,
        "places_orders": False,
        "timeframe": tfl,
        "notified": prev if notify is None else notify,
        "setups": len(rows),
        "bw_exh_alerts": state.scheduler.stats.get("bw_exh_alerts"),
    }


@app.get("/iskrel/sd/setups")
async def iskrel_sd_setups() -> dict[str, Any]:
    if state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    return {
        "places_orders": False,
        "enabled": state.scheduler.iskrel_sd_enabled,
        "notify": state.scheduler.iskrel_sd_notify,
        "timeframes": state.scheduler.iskrel_sd_timeframes,
        "lane": state.scheduler.iskrel_sd_lane,
        "require_exhaustion": state.scheduler.iskrel_sd_require_exhaustion,
        "require_tema": state.scheduler.iskrel_sd_require_tema,
        "min_grade": state.scheduler.iskrel_sd_min_grade,
        "stats": {
            "iskrel_sd_passes": state.scheduler.stats.get("iskrel_sd_passes"),
            "iskrel_sd_alerts": state.scheduler.stats.get("iskrel_sd_alerts"),
            "last_iskrel_sd_at": state.scheduler.stats.get("last_iskrel_sd_at"),
        },
        "rows": state.scheduler.last_iskrel_sd or [],
        "note": "S/D lanes per TF (Exhaust-* or FTMO-*): manual entry; ~2R TP; Discord #sd when DISCORD_SD_WEBHOOK_URL is set.",
    }


@app.post("/iskrel/sd/once")
async def iskrel_sd_once(tf: str = "4h", notify: bool | None = None) -> dict[str, Any]:
    if state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    if not state.scheduler.iskrel_sd_enabled:
        raise HTTPException(400, "iskrel_sd_disabled")
    tfl = tf.strip().lower()
    if tfl not in state.scheduler.iskrel_sd_timeframes:
        raise HTTPException(400, f"timeframe_not_enabled: {tfl}")
    prev = state.scheduler.iskrel_sd_notify
    if notify is not None:
        state.scheduler.iskrel_sd_notify = notify
    try:
        await state.scheduler._iskrel_sd_pass(tfl)
    finally:
        state.scheduler.iskrel_sd_notify = prev
    return {
        "ok": True,
        "timeframe": tfl,
        "setups": len(state.scheduler.last_iskrel_sd or []),
        "iskrel_sd_alerts": state.scheduler.stats.get("iskrel_sd_alerts"),
    }


@app.get("/iskrel/liq/setups")
async def iskrel_liq_setups() -> dict[str, Any]:
    if state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    return {
        "places_orders": False,
        "enabled": state.scheduler.iskrel_liq_enabled,
        "notify": state.scheduler.iskrel_liq_notify,
        "timeframes": state.scheduler.iskrel_liq_timeframes,
        "require_tema": state.scheduler.iskrel_liq_require_tema,
        "min_grade": state.scheduler.iskrel_liq_min_grade,
        "min_tp_rr": state.scheduler.iskrel_liq_min_tp_rr,
        "mtf_ema200": {
            "enabled": state.scheduler.iskrel_liq_mtf_ema_enabled,
            "ema_len": state.scheduler.iskrel_liq_mtf_ema_len,
            "apply_timeframes": state.scheduler.iskrel_liq_mtf_ema_apply_timeframes,
            "check_tfs": state.scheduler.iskrel_liq_mtf_ema_check_tfs,
        },
        "stats": {
            "iskrel_liq_passes": state.scheduler.stats.get("iskrel_liq_passes"),
            "iskrel_liq_alerts": state.scheduler.stats.get("iskrel_liq_alerts"),
            "last_iskrel_liq_at": state.scheduler.stats.get("last_iskrel_liq_at"),
        },
        "rows": state.scheduler.last_iskrel_liq or [],
        "note": "Liq sweeps + optional channel/structure targets; 15m gated by MTF EMA200 when enabled.",
    }


@app.post("/iskrel/liq/once")
async def iskrel_liq_once(tf: str = "15m", notify: bool | None = None) -> dict[str, Any]:
    if state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    if not state.scheduler.iskrel_liq_enabled:
        raise HTTPException(400, "iskrel_liq_disabled")
    tfl = tf.strip().lower()
    if tfl not in state.scheduler.iskrel_liq_timeframes:
        raise HTTPException(400, f"timeframe_not_enabled: {tfl}")
    prev = state.scheduler.iskrel_liq_notify
    if notify is not None:
        state.scheduler.iskrel_liq_notify = notify
    try:
        await state.scheduler._iskrel_liq_pass(tfl)
    finally:
        state.scheduler.iskrel_liq_notify = prev
    return {
        "ok": True,
        "timeframe": tfl,
        "setups": len(state.scheduler.last_iskrel_liq or []),
        "iskrel_liq_alerts": state.scheduler.stats.get("iskrel_liq_alerts"),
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


@app.get("/rules/catalog")
async def rules_catalog() -> dict[str, Any]:
    """Tickdeck-style catalogue for pluggable rules (not TEMA)."""
    from rule_engine.engine import catalog_payload

    return {
        "places_orders": False,
        "tema_independent": True,
        "rules": catalog_payload(),
    }


@app.get("/rules/screener")
async def rules_screener(
    timeframe: str = "4h",
    rule_id: str | None = None,
    limit: int = 48,
) -> dict[str, Any]:
    """Run rule engine across the scanner universe on closed bars."""
    if state.client is None or state.scheduler is None:
        raise HTTPException(503, "scanner_not_ready")
    if state.rule_engine_cfg is None:
        raise HTTPException(503, "rule_engine_disabled")
    tf = (timeframe or "4h").strip().lower()
    if tf not in state.rule_engine_cfg.scan.timeframes:
        raise HTTPException(
            400,
            f"timeframe must be one of {state.rule_engine_cfg.scan.timeframes}",
        )
    cfg = state.rule_engine_cfg.model_copy(deep=True)
    if rule_id:
        rid = rule_id.strip().lower()
        if rid not in cfg.rules_enabled:
            raise HTTPException(400, f"rule_id not enabled: {rid}")
        cfg.rules_enabled = [rid]
    from rule_engine.live_scan import build_rule_screener

    symbols = await state.scheduler.universe.get()
    if not symbols and state.settings:
        symbols = list(state.settings.symbols_static or [])
    cap = max(1, min(int(limit), cfg.universe.max_symbols_per_pass))
    body = await build_rule_screener(
        state.client,
        symbols,
        timeframe=tf,
        cfg=cfg,
        max_symbols=cap,
    )
    return body


@app.get("/rules/profile")
async def rules_profile() -> dict[str, Any]:
    """Active scan profile (YAML + optional DB override)."""
    if state.rule_engine_cfg is None:
        raise HTTPException(503, "rule_engine_disabled")
    cfg = state.rule_engine_cfg
    override = await state.db.get_rule_scan_profile() if state.db else None
    return {
        "places_orders": False,
        "name": cfg.name,
        "timeframes": cfg.scan.timeframes,
        "rules_enabled": cfg.rules_enabled,
        "max_symbols_per_pass": cfg.universe.max_symbols_per_pass,
        "min_quote_vol_24h_usdt": cfg.universe.min_quote_vol_24h_usdt,
        "persisted_override": override is not None,
        "live_scan": bool(
            state.settings
            and state.settings.rule_engine_live_scan
            and state.scheduler
            and state.scheduler.rule_engine_enabled
        ),
        "notify": bool(state.settings and state.settings.rule_engine_notify),
    }


@app.patch("/rules/profile")
async def rules_profile_patch(body: dict[str, Any]) -> dict[str, Any]:
    """Persist operator scan profile (rules, TFs, universe cap)."""
    if state.rule_engine_cfg is None or state.db is None:
        raise HTTPException(503, "rule_engine_disabled")
    from rule_engine.profile_store import RuleProfilePatch, save_patch
    from rule_engine.registry import list_rules

    known = {r.rule_id for r in list_rules()}
    patch = RuleProfilePatch.model_validate(body)
    if patch.rules_enabled is not None:
        bad = [r for r in patch.rules_enabled if r not in known]
        if bad:
            raise HTTPException(400, f"unknown rule_id: {bad}")
    if patch.timeframes is not None:
        allowed = {"5m", "15m", "30m", "1h", "4h", "1d"}
        bad_tf = [t for t in patch.timeframes if t.lower() not in allowed]
        if bad_tf:
            raise HTTPException(400, f"unsupported timeframe: {bad_tf}")
    merged = await save_patch(state.db, state.rule_engine_cfg, patch)
    state.rule_engine_cfg = merged
    if state.scheduler is not None:
        state.scheduler.rule_engine_cfg = merged
    return await rules_profile()


@app.post("/rules/outcomes/resolve")
async def rules_outcomes_resolve(limit: int = 40) -> dict[str, Any]:
    """Admin: forward-resolve open rule fires against subsequent bars."""
    if state.db is None or state.client is None:
        raise HTTPException(503, "scanner_not_ready")
    from rule_engine.outcomes import resolve_pending_outcomes

    return await resolve_pending_outcomes(state.db, state.client, limit=min(int(limit), 80))


@app.get("/rules/stats")
async def rules_stats() -> dict[str, Any]:
    """Forward win/loss counts per rule (resolved outcomes)."""
    if state.db is None:
        raise HTTPException(503, "db_not_ready")
    from rule_engine.forward_stats import decorate_outcome_rows

    rows = decorate_outcome_rows(await state.db.rule_outcome_stats())
    return {"places_orders": False, "rules": rows}


@app.get("/rules/stream")
async def rules_stream() -> StreamingResponse:
    """SSE heartbeat of the newest rule fire id. Desk refreshes the feed on change."""
    if state.db is None:
        raise HTTPException(503, "db_not_ready")

    async def events():
        last = 0
        while True:
            if state.db is None:
                break
            rows = await state.db.recent_rule_fires(limit=1)
            newest = int(rows[0]["id"]) if rows else 0
            if newest != last:
                last = newest
                payload = json.dumps({"newest_id": newest, "places_orders": False})
                yield f"data: {payload}\n\n"
            else:
                yield ": ping\n\n"
            await asyncio.sleep(12)

    return StreamingResponse(events(), media_type="text/event-stream")


@app.get("/rules/feed")
async def rules_feed(limit: int = 60) -> dict[str, Any]:
    """Live fire log with graduation badges and card room_state."""
    if state.db is None:
        raise HTTPException(503, "db_not_ready")
    from rule_engine.ledger import feed_room_state, graduation_status

    rows = await state.db.recent_rule_fires(limit=min(int(limit), 200))
    rule_ids = {str(r.get("rule_id") or "") for r in rows}
    resolved_totals = {
        rid: await state.db.count_rule_resolved_matches(rid) for rid in rule_ids if rid
    }
    enriched = []
    for r in rows:
        rid = str(r.get("rule_id") or "")
        matches = resolved_totals.get(rid, 0)
        outcome = r.get("outcome_status") or "OPEN"
        enriched.append({
            **r,
            "rule_status": graduation_status(matches),
            "room_state": feed_room_state(
                stage=str(r.get("stage") or "triggered"),
                outcome_status=str(outcome),
            ),
            "places_orders": False,
        })
    return {
        "places_orders": False,
        "count": len(enriched),
        "rows": enriched,
        "note": "Graduation from resolved forward matches (WIN+LOSS). NEW<5, TRIAL<10.",
    }


@app.get("/agents/briefing")
async def agents_briefing() -> dict[str, Any]:
    """Eight read-only specialist agents. Isolated failures. Never orders.
    Analysis agent here is armed/not only — it does not call OpenAI."""
    if state.db is None:
        raise HTTPException(503, "db_not_ready")
    from rule_engine.forward_stats import decorate_outcome_rows

    signals = await state.db.recent_signals(limit=50)
    radar = None
    allocation = None
    if state.scheduler is not None:
        if state.scheduler.last_radar is not None:
            radar = state.scheduler.last_radar.as_dict()
        if state.scheduler.last_allocation is not None:
            allocation = state.scheduler.last_allocation.as_dict()
    rule_stats = decorate_outcome_rows(await state.db.rule_outcome_stats())
    flow_rows = await state.db.latest_flow_snapshots("4h", limit=12)
    return await run_briefing(
        signals=signals,
        radar=radar,
        allocation=allocation,
        db_path=Path(state.db.path),
        rule_stats=rule_stats,
        flow_rows=flow_rows,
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


@app.get("/charts/rule")
async def get_charts_rule(
    symbol: str,
    timeframe: str = "5m",
    limit: int = 200,
    entry: float | None = None,
    stop: float | None = None,
    take_profit: float | None = None,
) -> dict[str, Any]:
    """Terminal chart: OHLC + EMA20/50 for rule review. Not TradingView."""
    from charts import rule_chart_payload

    if state.client is None:
        raise HTTPException(503, "scanner_not_ready")
    sym = (symbol or "").upper().replace("-", "").replace(".P", "")
    tf = (timeframe or "5m").lower()
    if tf not in ALLOWED_CHART_TFS:
        raise HTTPException(400, "bad_timeframe")
    lim = max(40, min(400, limit))
    df = await state.client.fetch_klines(sym, tf, limit=lim)
    levels = {}
    if entry is not None:
        levels["entry"] = entry
    if stop is not None:
        levels["stop"] = stop
    if take_profit is not None:
        levels["take_profit"] = take_profit
    body = rule_chart_payload(df, levels=levels)
    body["symbol"] = sym
    body["timeframe"] = tf
    return body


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


async def _maybe_discord_trade_reply(fill_row: dict[str, Any]) -> None:
    s = state.settings
    if s is None or not s.paper_notify_exits or state.db is None:
        return
    await discord_reply_for_closed_fill(
        state.db, state.notifiers, fill=fill_row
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
    await _maybe_discord_trade_reply(row)
    await _maybe_notify_journal_drift()
    return row


@app.get("/journal")
async def get_journal(limit: int = 50) -> list[dict[str, Any]]:
    if state.db is None:
        raise HTTPException(503, "db_not_ready")
    limit = max(1, min(500, limit))
    return await state.db.recent_fills(limit=limit)


@app.get("/journal/log")
async def get_trade_log(limit: int = 120) -> dict[str, Any]:
    if state.db is None:
        raise HTTPException(503, "db_not_ready")
    from trade_log import trade_log_report

    limit = max(1, min(500, limit))
    return await trade_log_report(state.db, limit=limit)


@app.post("/journal/log/walk")
async def post_trade_log_walk(limit: int = 120) -> dict[str, Any]:
    """Walk each saved entry on later closed bars. Does not place orders."""
    if state.db is None:
        raise HTTPException(503, "db_not_ready")
    from trade_log import walk_trade_log

    limit = max(1, min(500, limit))
    return await walk_trade_log(state.db, limit=limit)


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
    await _maybe_discord_trade_reply(row)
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
