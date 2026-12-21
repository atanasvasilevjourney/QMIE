"""
QMIE Discord Notifier
=====================
Rich, asset-class-themed embeds. Webhook-only (no bot token, no
gateway connection — keeps deploy footprint tiny).

Colour scheme (institutional, not retail emoji vomit):
    crypto    #F7931A   bitcoin orange
    metal     #FFD700   gold
    future    #4A90E2   institutional blue
    forex     #1ABC9C   teal
    equity    #9B59B6   purple
    sell side overlay → #E74C3C
    buy  side overlay → #2ECC71

Price formatting precision is *asset-aware*. Showing BTC to 2dp
loses meaningful info; showing EURUSD to 2dp is wrong.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

import aiohttp

from .base import Notifier, NotifierError
from models import AssetClass, BrokerResponse, EventType, Side, TVSignal
from notifier_delivery import DiscordDelivery

logger = logging.getLogger(__name__)

# User-visible alert branding (strategy ids stay QMIE-*).
_BRAND = "Iskrel Crypto"
_FOOTER = f"{_BRAND} · powered by QMIE"


# ─── Theming ─────────────────────────────────────────────────────────────
ASSET_COLOURS: dict[AssetClass, int] = {
    AssetClass.CRYPTO:  0xF7931A,
    AssetClass.METAL:   0xFFD700,
    AssetClass.FUTURE:  0x4A90E2,
    AssetClass.FOREX:   0x1ABC9C,
    AssetClass.EQUITY:  0x9B59B6,
    AssetClass.OTHER:   0x95A5A6,
}
SIDE_OVERLAY = {Side.BUY: 0x2ECC71, Side.SELL: 0xE74C3C}

GRADE_EMOJI = {
    "A+": "🟢", "A": "🟩", "B": "🟨", "C": "🟧", "REJECT": "🟥",
}


def _price_precision(asset_class: AssetClass, price: float) -> int:
    """Pick decimals based on instrument scale."""
    if asset_class is AssetClass.FOREX:
        # JPY pairs use 3dp, everything else 5dp
        return 3 if price > 10 else 5
    if asset_class is AssetClass.METAL:
        return 2
    if asset_class is AssetClass.FUTURE:
        return 2
    if asset_class is AssetClass.EQUITY:
        return 2
    # Crypto: scale-aware
    if price >= 100:    return 2
    if price >= 1:      return 4
    return 6


def _fmt_price(price: Optional[float], asset_class: AssetClass) -> str:
    if price is None:
        return "—"
    p = _price_precision(asset_class, price)
    return f"{price:,.{p}f}"


# ─── Notifier ────────────────────────────────────────────────────────────
class DiscordNotifier(Notifier):
    name = "discord"

    def __init__(
        self,
        *,
        webhook_url: str,
        username: str = "QMIE",
        avatar_url: str = "",
        timeout: float = 5.0,
        capture_delivery: bool = True,
        notifier_name: str | None = None,
        accepts_signal=None,
    ):
        self.webhook_url = webhook_url
        self.username = username
        self.avatar_url = avatar_url
        self.timeout = timeout
        self.capture_delivery = capture_delivery
        self._session: aiohttp.ClientSession | None = None
        if notifier_name:
            self.name = notifier_name
        self._accepts_signal = accepts_signal

    def accepts_signal(self, sig: TVSignal) -> bool:
        if self._accepts_signal is None:
            return True
        return bool(self._accepts_signal(sig))

    def _webhook_execute_url(self, *, wait: bool) -> str:
        base = self.webhook_url.rstrip("/")
        if not wait:
            return base
        sep = "&" if "?" in base else "?"
        return f"{base}{sep}wait=true"

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self.timeout)
            )
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    # ─── Embed construction ──────────────────────────────────────────────
    def _levier_tweet_content(self, sig: TVSignal) -> str:
        rank = getattr(sig, "levier_rank", "?")
        display = getattr(sig, "levier_display", sig.symbol)
        label = (sig.reason or "").replace("_", " ")
        gainer = " · #CryptoGainers watch" if getattr(sig, "levier_gainer_watch", False) else ""
        return (
            f"30-min #Altcoins leaderboard 👇\n"
            f"#{rank} {display} — {label}{gainer}\n"
            f"⏱ Next scan in 30 min · 48/day 📊 #LevierScan"
        )

    def _build_levier_embed(self, sig: TVSignal) -> dict[str, Any]:
        ac = sig.asset_class
        rank = getattr(sig, "levier_rank", "?")
        display = getattr(sig, "levier_display", sig.symbol)
        dist_pct = float(getattr(sig, "levier_dist_pct", 0) or 0)
        colour = 0xF7931A if dist_pct >= 0 else 0xE74C3C
        rsi_l = getattr(sig, "levier_rsi_label", "—")
        fields = [
            {"name": "cur", "value": _fmt_price(sig.signal_price, ac), "inline": True},
            {"name": "24h vwap", "value": _fmt_price(getattr(sig, "levier_vwap24", None), ac), "inline": True},
            {
                "name": "dist",
                "value": (
                    f"{getattr(sig, 'levier_dist', 0):.4f} ({dist_pct:.2f}%)"
                    if getattr(sig, "levier_dist", None) is not None
                    else "—"
                ),
                "inline": True,
            },
            {"name": "atr", "value": f"{sig.atr_pct:.2f}%" if sig.atr_pct is not None else "—", "inline": True},
            {
                "name": "24h vol",
                "value": f"${float(getattr(sig, 'levier_quote_vol', 0) or 0):,.0f}",
                "inline": True,
            },
            {"name": "rsi", "value": str(rsi_l), "inline": True},
            {"name": "adx", "value": f"{sig.adx:.0f}" if sig.adx is not None else "—", "inline": True},
        ]
        if getattr(sig, "venue_tag", None):
            fields.append({"name": "Venue", "value": str(sig.venue_tag), "inline": True})
        if sig.reason:
            fields.append({"name": "Tape read", "value": sig.reason.replace("_", " "), "inline": False})
        embed: dict[str, Any] = {
            "title": f"#{rank} {display} — Bullish Crypto Trending",
            "description": "NFA · watch-only · manual entry",
            "color": colour,
            "fields": fields,
            "footer": {"text": f"{_FOOTER} · {sig.strategy}"},
        }
        chart_url = getattr(sig, "chart_url", None)
        if chart_url:
            embed["url"] = chart_url
        if sig.timestamp:
            embed["timestamp"] = sig.timestamp
        return embed

    def _build_embed(self, sig: TVSignal,
                     broker_resp: BrokerResponse | None) -> dict[str, Any]:
        if getattr(sig, "setup_type", None) == "levier_scan":
            return self._build_levier_embed(sig)
        side = sig.side or Side.BUY
        # base colour by asset, modulated by side
        base = ASSET_COLOURS.get(sig.asset_class, 0x95A5A6)
        colour = SIDE_OVERLAY.get(side, base) if sig.event.value == "entry" else base

        title_action = "BUY SIGNAL" if side is Side.BUY else "SELL SIGNAL"
        setup = getattr(sig, "setup_type", None)
        strat = (sig.strategy or "").lower()
        if setup == "expansion" or "dailyexpansion" in strat:
            title_action = (
                "EXPANSION LONG — SPOT COIL-UP" if side is Side.BUY else "EXPANSION SHORT — SPOT COIL-DOWN"
            )
        elif setup == "breakout" or "dailybreakout" in strat:
            title_action = "BREAKOUT LONG — SPOT" if side is Side.BUY else "BREAKOUT SHORT — SPOT"
        elif setup == "channel_breakout" or "channelbreakout" in strat.replace("-", ""):
            title_action = "CHANNEL BREAKOUT LONG" if side is Side.BUY else "CHANNEL BREAKOUT SHORT"
        elif setup == "channel_mr" or "channelmr" in strat.replace("-", ""):
            title_action = "CHANNEL MR LONG" if side is Side.BUY else "CHANNEL MR SHORT"
        elif setup == "bw_breakout" or "bwbreakout" in strat.replace("-", ""):
            title_action = "EXHAUSTION BREAKOUT LONG" if side is Side.BUY else "EXHAUSTION BREAKOUT SHORT"
        elif setup == "bw_mr" or "bwexhmr" in strat.replace("-", ""):
            title_action = "EXHAUSTION MR LONG" if side is Side.BUY else "EXHAUSTION MR SHORT"
        elif "scanner" in strat:
            title_action = "TEMA BUY — LEVERAGE" if side is Side.BUY else "TEMA SELL — LEVERAGE"
        if sig.event.value in ("exit", "close"):
            setup = getattr(sig, "setup_type", None)
            if setup == "trade_update":
                label = (sig.reason or "Closed").upper()
                title_action = f"TRADE UPDATE — {label}"
            else:
                title_action = "EXIT"
        title = f"{title_action} — {sig.symbol}"
        if sig.timeframe:
            title += f" · {sig.timeframe}"

        ac = sig.asset_class
        fields: list[dict[str, Any]] = []

        # Price block
        fields.append({
            "name": "Price",
            "value": _fmt_price(sig.signal_price or sig.price, ac),
            "inline": True,
        })

        # Trend / regime
        if sig.trend:
            fields.append({"name": "Trend", "value": sig.trend.title(), "inline": True})

        # HTF
        if sig.htf:
            fields.append({"name": "HTF", "value": sig.htf.title(), "inline": True})

        # Daily trend (EMA199 1D filter)
        daily_trend = getattr(sig, "daily_trend", None)
        if daily_trend:
            fields.append({
                "name": "Daily Trend",
                "value": daily_trend.title(),
                "inline": True,
            })

        alloc_rank = getattr(sig, "alloc_rank", None)
        if alloc_rank is not None:
            w = getattr(sig, "alloc_weight_pct", None)
            cluster = getattr(sig, "alloc_cluster", None) or "—"
            wtxt = f"{w:.1f}%" if w is not None else "—"
            fields.append({
                "name": "Ranked slot",
                "value": f"#{alloc_rank} · {wtxt} · {cluster}",
                "inline": True,
            })
        ns = getattr(sig, "norm_score", None)
        if ns is not None:
            fields.append({
                "name": "ARS score",
                "value": f"{ns:+.2f}% lookback",
                "inline": True,
            })
        regime = getattr(sig, "alloc_regime", None)
        if regime:
            fields.append({"name": "ARS regime", "value": regime, "inline": True})

        if sig.reason:
            fields.append({
                "name": "Setup",
                "value": str(sig.reason).replace("_", " "),
                "inline": True,
            })
        if sig.score is not None:
            grade_str = sig.grade.value if sig.grade else "—"
            emoji = GRADE_EMOJI.get(grade_str, "")
            fields.append({
                "name": "Confidence",
                "value": f"{emoji} {grade_str} · {sig.score:.0f}/100",
                "inline": True,
            })

        entry_px = getattr(sig, "entry_price", None)
        exit_px = getattr(sig, "exit_price", None) or (
            sig.signal_price if sig.event.value in ("exit", "close") else None
        )
        pnl = getattr(sig, "pnl", None)
        r_mult = getattr(sig, "realized_r", None)
        outcome = getattr(sig, "outcome", None)
        fill_source = getattr(sig, "fill_source", None)
        if entry_px is not None:
            fields.append({
                "name": "Entry",
                "value": _fmt_price(float(entry_px), ac),
                "inline": True,
            })
        if exit_px is not None and getattr(sig, "setup_type", None) == "trade_update":
            fields.append({
                "name": "Exit",
                "value": _fmt_price(float(exit_px), ac),
                "inline": True,
            })
        if r_mult is not None:
            fields.append({
                "name": "R",
                "value": f"{float(r_mult):+.2f}R",
                "inline": True,
            })
        if pnl is not None:
            p_sign = "+" if float(pnl) >= 0 else ""
            fields.append({
                "name": "PnL (book)",
                "value": f"{p_sign}{float(pnl):,.2f} USDT",
                "inline": True,
            })
        if outcome:
            fields.append({"name": "Outcome", "value": str(outcome), "inline": True})
        if fill_source:
            fields.append({
                "name": "Source",
                "value": "Paper" if fill_source == "paper" else "Manual journal",
                "inline": True,
            })

        # SL / TP
        if sig.stop_loss is not None:
            fields.append({"name": "Stop",   "value": _fmt_price(sig.stop_loss, ac), "inline": True})
        if sig.take_profit is not None:
            fields.append({"name": "Target", "value": _fmt_price(sig.take_profit, ac), "inline": True})

        # ADX / ATR
        if sig.adx is not None:
            fields.append({"name": "ADX", "value": f"{sig.adx:.1f}", "inline": True})
        if sig.atr is not None:
            fields.append({"name": "ATR", "value": _fmt_price(sig.atr, ac), "inline": True})

        # Session
        if sig.session:
            fields.append({"name": "Session", "value": sig.session, "inline": True})

        # Broker execution status
        if broker_resp is not None:
            status = broker_resp.status.value
            extra = ""
            if broker_resp.avg_fill_price:
                extra = f" @ {_fmt_price(broker_resp.avg_fill_price, ac)}"
            fields.append({
                "name": f"Execution ({broker_resp.broker})",
                "value": f"{status}{extra}",
                "inline": False,
            })
            if broker_resp.error:
                fields.append({
                    "name": "⚠️ Error",
                    "value": str(broker_resp.error)[:1000],
                    "inline": False,
                })

        embed: dict[str, Any] = {
            "title": title,
            "color": colour,
            "fields": fields,
            "footer": {"text": f"{_FOOTER} · {sig.strategy}"},
        }
        # TV chart deep-link (set by dispatcher; pydantic extra="allow")
        chart_url = getattr(sig, "chart_url", None)
        if chart_url:
            embed["url"] = chart_url
            fields.append({
                "name": "Chart",
                "value": f"[Open in TradingView]({chart_url})",
                "inline": False,
            })
        if sig.timestamp:
            embed["timestamp"] = sig.timestamp
        return embed

    # ─── Send ────────────────────────────────────────────────────────────
    async def _post_json(
        self,
        body: dict[str, Any],
        *,
        wait: bool,
    ) -> Optional[DiscordDelivery]:
        try:
            session = await self._get_session()
            url = self._webhook_execute_url(wait=wait)
            async with session.post(url, json=body) as resp:
                if resp.status >= 400:
                    text = await resp.text()
                    raise NotifierError(
                        f"Discord HTTP {resp.status}: {text[:300]}"
                    )
                if resp.status == 204 or not wait:
                    return None
                data = await resp.json()
                mid = data.get("id")
                if not mid:
                    return None
                return DiscordDelivery(
                    message_id=str(mid),
                    channel_id=str(data.get("channel_id") or ""),
                )
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            logger.error("Discord send failed: %s", e)
        except NotifierError as e:
            logger.error("%s", e)
        return None

    async def send_signal(
        self,
        sig: TVSignal,
        broker_resp: BrokerResponse | None = None,
    ) -> Optional[DiscordDelivery]:
        embed = self._build_embed(sig, broker_resp)
        body: dict[str, Any] = {
            "username": self.username,
            "embeds": [embed],
        }
        if getattr(sig, "setup_type", None) == "levier_scan":
            body["content"] = self._levier_tweet_content(sig)[:1900]
        if self.avatar_url:
            body["avatar_url"] = self.avatar_url

        wait = (
            self.capture_delivery
            and sig.event is EventType.ENTRY
            and getattr(sig, "setup_type", None) != "levier_scan"
        )
        return await self._post_json(body, wait=wait)

    async def send_reply(
        self,
        message_id: str,
        channel_id: Optional[str],
        sig: TVSignal,
        broker_resp: BrokerResponse | None = None,
    ) -> None:
        """Threaded reply on the original entry webhook message."""
        embed = self._build_embed(sig, broker_resp)
        body: dict[str, Any] = {
            "username": self.username,
            "embeds": [embed],
            "message_reference": {
                "message_id": message_id,
                "fail_if_not_exists": False,
            },
        }
        if channel_id:
            body["message_reference"]["channel_id"] = channel_id
        if self.avatar_url:
            body["avatar_url"] = self.avatar_url
        await self._post_json(body, wait=False)

    async def send_text(self, message: str) -> None:
        """Plain admin message (heartbeat, halt notice, etc)."""
        try:
            session = await self._get_session()
            async with session.post(
                self.webhook_url,
                json={"username": self.username, "content": message[:1900]},
            ) as resp:
                if resp.status >= 400:
                    logger.error("Discord text HTTP %d", resp.status)
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            logger.error("Discord text failed: %s", e)
