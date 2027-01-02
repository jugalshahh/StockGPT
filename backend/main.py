import os
from pathlib import Path
from dotenv import load_dotenv

# Ensure environment variables are loaded immediately on backend start
load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

from fastapi import Body, FastAPI, Depends, Header, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect
import hmac
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from sqlmodel import Session, select
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field
import re
import time
import threading
import json
import logging
from datetime import datetime, timezone

from models import engine, create_db_and_tables, describe_database, storage_is_temporary, IS_SQLITE
from routers.account import router as account_router, cleanup_stale_guests
from routers.strategy import router as strategy_router
from routers.alerts import router as alerts_router
from routers.fno import router as fno_router
from routers.fundamentals import router as fundamentals_router
from routers.screener import router as screener_router
from routers.notifications import router as notifications_router
from routers.exchange import router as exchange_router
from market_data import market_data
from streamer import stream_manager
from news_service import news_service

logger = logging.getLogger("stockgpt.api")


def require_admin(x_admin_token: Optional[str] = Header(default=None)):
    """Admin endpoints need the ADMIN_TOKEN env var, sent as the X-Admin-Token header. Unset = disabled."""
    expected = os.environ.get("ADMIN_TOKEN", "")
    if not expected:
        raise HTTPException(status_code=403, detail="Admin endpoints are disabled (set ADMIN_TOKEN on the server).")
    if not x_admin_token or not hmac.compare_digest(x_admin_token, expected):
        raise HTTPException(status_code=403, detail="Invalid admin token.")

# FastAPI's built-in OpenTelemetry hook switches itself on when it thinks a provider is configured; with some
# opentelemetry-api versions it misdetects that and then crashes every request (TypeError in get_logger).
# We don't export telemetry, so turn it off explicitly (older FastAPI versions just ignore the setting).
app = FastAPI(title="Indian Market Paper Trading API", version="1.0.0",
              telemetry={"tracing": False, "metrics": False, "logs": False})

_MAX_BODY_BYTES = 1_000_000


class _NonFiniteNumber(Exception):
    pass


def _finite_float(text: str) -> float:
    value = float(text)
    if value != value or value in (float("inf"), float("-inf")):
        raise _NonFiniteNumber(text)
    return value


def _reject_constant(text: str):
    raise _NonFiniteNumber(text)


class JsonBodyGuard:
    """Rejects request bodies over 1 MB, and JSON containing NaN / Infinity / 1e999. Python's json accepts those,
    and a NaN amount or price slips past every `<` / `>` check: {"amount": NaN} on add-funds used to turn the cash
    balance into NaN, after which every "insufficient funds" check passed (unlimited buying)."""

    def __init__(self, app):
        self.app = app

    @staticmethod
    async def _error(send, status: int, detail: str):
        body = json.dumps({"detail": detail}).encode("utf-8")
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") not in ("POST", "PUT", "PATCH"):
            await self.app(scope, receive, send)
            return
        chunks, size, more = [], 0, True
        while more:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > _MAX_BODY_BYTES:
                await self._error(send, 413, "Request body is too large.")
                return
            chunks.append(chunk)
            more = message.get("more_body", False)
        body = b"".join(chunks)
        ctype = dict(scope.get("headers") or []).get(b"content-type", b"").lower()
        if b"json" in ctype and body.strip():
            try:
                json.loads(body, parse_constant=_reject_constant, parse_float=_finite_float)
            except _NonFiniteNumber:
                await self._error(send, 422, "Numbers must be finite (NaN and Infinity are not allowed).")
                return
            except ValueError:
                pass   # malformed JSON: FastAPI answers with its usual 422
        replayed = False

        async def replay():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


app.add_middleware(JsonBodyGuard)   # innermost: CORS headers still wrap its error responses
# Candle/screener JSON is 100-500 KB; gzip cuts it ~80% (the chart loads much faster on slow links)
app.add_middleware(GZipMiddleware, minimum_size=2048, compresslevel=5)

# Security optimization: Restrict CORS origins with fallback for local dev
allowed_origins_env = os.environ.get("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
origins_list = [orig.strip() for orig in allowed_origins_env.split(",") if orig.strip()]
if "*" not in origins_list:
    origins_list.extend(["http://localhost:5173", "http://127.0.0.1:5173"])

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins_list if os.environ.get("ENV") == "production" else ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(account_router)
app.include_router(strategy_router)
app.include_router(alerts_router)
app.include_router(fno_router)
app.include_router(fundamentals_router)
app.include_router(screener_router)
app.include_router(notifications_router)
app.include_router(exchange_router)

@app.on_event("startup")
def on_startup():
    create_db_and_tables()
    logger.warning(f"Database backend: {describe_database()}")
    if storage_is_temporary():
        logger.error("!!! ACCOUNTS AND TRADES WILL BE DELETED ON EVERY RESTART/DEPLOY: running SQLite on Render's "
                     "temporary disk. Set the DATABASE_URL environment variable to a Postgres database (e.g. Neon). !!!")
    # Track the database's awake time against the free plan's monthly allowance (db_activity.py)
    import db_activity
    if not IS_SQLITE:
        db_activity.start_budget_tracker(engine)
    try:
        removed = cleanup_stale_guests()
        if removed:
            logger.warning(f"Purged {removed} stale guest accounts")
    except Exception as e:
        logger.error(f"Guest cleanup failed: {e}")
    # Warm the news database in the background so the first visitor isn't blocked by ingestion
    if os.environ.get("DISABLE_NEWS_REFRESH") != "1":
        try:
            from unified_news_pipeline import unified_news_pipeline
            unified_news_pipeline.start_background_refresh(interval_seconds=600)
        except Exception as e:
            logger.error(f"Could not start background news refresh: {e}")
    # Background: make sure the company master has every NSE listing (a fresh Postgres only gets the Nifty 500),
    # then build the Copilot's local knowledge base so the first question is instant
    def _seed_then_warm():
        try:
            from stock_master_service import stock_master_service
            if stock_master_service.seed_from_nse_listing():
                from news_intel import entity_index
                entity_index.invalidate()
        except Exception as e:
            logger.error(f"Company master seeding failed: {e}")
        try:
            from rag import local_rag
            local_rag.warm_up_async()
        except Exception as e:
            logger.error(f"Could not warm up Copilot RAG: {e}")
        if os.environ.get("DISABLE_NEWS_REFRESH") != "1":
            _rebuild_earnings_cache()            # first News panel open is instant too
    threading.Thread(target=_seed_then_warm, name="startup-seed", daemon=True).start()
    # Keep the stock search list current with NSE's official equity list (new listings appear the next day)
    if os.environ.get("DISABLE_NEWS_REFRESH") != "1":
        market_data.start_catalog_refresh()
    # Strategy alerts: evaluate every active alert on each newly closed bar
    if os.environ.get("DISABLE_ALERTS") != "1":
        from alerts import alert_runner
        alert_runner.start()
    # Broker clock: order matching, AMO at open, MIS square-off at 15:20, day-order expiry
    if os.environ.get("DISABLE_BROKER") != "1":
        from broker import broker_runner
        broker_runner.start()
    # Fundamentals: daily background refresh of the Nifty 500 screener universe
    import fundamentals
    if fundamentals.background_enabled() and os.environ.get("DISABLE_NEWS_REFRESH") != "1":
        fundamentals.refresher.start()
    # Live screener: every NSE stock, prices refreshed about once a minute in market hours
    import screener_live
    if screener_live.background_enabled() and os.environ.get("DISABLE_NEWS_REFRESH") != "1":
        screener_live.live.start()
    # NSE filings, insider trades and results notices: poll NSE's public RSS feeds and keep every item
    import exchange_feed
    if exchange_feed.background_enabled():
        exchange_feed.collector.start()
    # Telegram bot (only when TELEGRAM_BOT_TOKEN is set): links chats to accounts for alert delivery
    if os.environ.get("DISABLE_TELEGRAM") != "1":
        import notify
        notify.bot.start()

# ==================== MARKET DATA ENDPOINTS ====================

@app.get("/api/market/search")
def search_symbols(q: str = Query("", description="Symbol or company name prefix to search"), limit: int = 15):
    """TradingView-style autocomplete search for NSE symbols and company names"""
    return market_data.search_symbols(query=q[:60], limit=max(1, min(int(limit), 50)))

@app.get("/api/market/indices")
def list_indices():
    """All supported Indian indices (chartable and backtestable, never tradable)."""
    from indices import all_indices
    return all_indices()

@app.get("/")
def root():
    return {
        "status": "ONLINE",
        "service": "Indian Market (NSE) Paper Trading API",
        "documentation": "http://127.0.0.1:8000/docs",
        "endpoints": {
            "market_status": "/api/market/status",
            "watchlist": "/api/watchlist",
            "portfolio": "/api/portfolio",
            "orders": "/api/orders",
            "trades": "/api/trades",
            "websocket_stream": "ws://127.0.0.1:8000/ws/market-data"
        }
    }

@app.get("/api/market/quote/{symbol}")
def get_quote(symbol: str):
    """Returns live quote with LTP, day high/low, open, change %"""
    quote = market_data.get_live_quote(symbol)
    return quote

@app.get("/api/market/candles/{symbol}")
def get_candles(
    symbol: str,
    interval: str = Query("5m", description="1m, 5m, 15m, 1h, 2h, 4h, 1d"),
    period: str = Query("5d", description="1d, 5d, 1mo, 3mo, 1y")
):
    """Returns historical OHLCV candles formatted for TradingView Lightweight Charts"""
    # Only known intervals/periods: arbitrary values would each start a Yahoo download and a new cache entry
    if interval not in market_data._CANDLE_TTL:
        raise HTTPException(status_code=400, detail=f"Unsupported interval '{interval[:10]}'.")
    if period not in market_data._PERIOD_DAYS:
        raise HTTPException(status_code=400, detail=f"Unsupported period '{period[:10]}'.")
    if len(symbol) > 40:
        raise HTTPException(status_code=400, detail="Symbol is too long.")
    # allow_stale: an expired cache is returned instantly and topped up in the background (the next poll gets it)
    candles = market_data.get_historical_candles(symbol, interval=interval, period=period, allow_stale=True)
    payload = {
        "symbol": market_data._normalize_symbol(symbol),
        "is_index": market_data.is_index(symbol),
        "interval": interval,
        "period": period,
        "count": len(candles),
        "candles": candles
    }
    # Plain json.dumps is ~10x faster than FastAPI's generic encoder on thousands of candles
    import json as _json
    return Response(content=_json.dumps(payload, separators=(",", ":")), media_type="application/json")

@app.get("/api/market/status")
def get_market_status():
    """Returns Indian Market status (open/closed, IST time)"""
    is_open = market_data.is_market_open()
    now_utc = datetime.now(timezone.utc)
    ist_timestamp = now_utc.timestamp() + (5 * 3600 + 30 * 60)
    ist_dt = datetime.fromtimestamp(ist_timestamp, tz=timezone.utc)
    return {
        "exchange": "NSE",
        "is_open": is_open,
        "status": "OPEN" if is_open else "CLOSED",
        "ist_time": ist_dt.strftime("%Y-%m-%d %H:%M:%S IST"),
        "trading_hours": "09:15 - 15:30 IST (Mon-Fri)"
    }

# ==================== LIVE FINANCIAL NEWS & INTELLIGENCE ENDPOINTS ====================

def _news_cached(key, fn):
    """News is read on every page load and polled by every open tab (breaking-news strip, live feed), but it only
    changes when the refresher stores new articles. Answer from memory until a news table is written, so readers
    never wake the database (db_activity.py)."""
    import db_activity
    from models import NewsArticle, NewsArticleEntity, NewsStoryCluster
    # 2 h cap: the ranking's recency decay drifts slowly; new articles invalidate immediately anyway
    return db_activity.cached(("news",) + tuple(key), [NewsArticle, NewsArticleEntity, NewsStoryCluster], fn, ttl=7200)


@app.get("/api/news/critical")
def get_critical_news():
    """Returns critical and high-impact breaking news (P0/P1) for floating marquee strip."""
    try:
        from unified_news_pipeline import unified_news_pipeline
        articles = _news_cached(("critical",), lambda: unified_news_pipeline.get_market_intelligence(limit=10))
        # Select P0/P1 or high impact
        critical = [a for a in articles if a.get("priority") in ["P0", "P1"] or a.get("impact") in ["CRITICAL", "HIGH"]]
        return critical if critical else articles[:6]
    except Exception:
        return news_service.get_critical_breaking_news()

@app.get("/api/news/sectors")
def get_news_sectors():
    """Sector taxonomy used by the classifier, so UI filters always match stored labels."""
    from news_intel import SECTOR_KEYWORDS
    return ["ALL", *SECTOR_KEYWORDS.keys(), "Geopolitics & Commodities", "Broad Market"]

@app.get("/api/news/india")
def get_indian_news(
    sector: Optional[str] = Query(None, description="Optional sector filter"),
    priority: Optional[str] = Query(None, description="P0, P1, P2, P3"),
    sentiment: Optional[str] = Query(None, description="BULLISH, BEARISH, NEUTRAL, MIXED")
):
    """Returns Market Intelligence: verified Indian stock market news with sector & sentiment tags."""
    try:
        from unified_news_pipeline import unified_news_pipeline
        return _news_cached(("india", sector, priority, sentiment), lambda: unified_news_pipeline.get_market_intelligence(
            sector=sector,
            priority=priority,
            sentiment=sentiment,
            limit=45
        ))
    except Exception as e:
        logger.error(f"Error serving market intelligence: {e}")
        return news_service.fetch_indian_market_news()

@app.get("/api/news/global")
def get_global_news():
    """Returns Global Macro & Geopolitics: central banks, commodities, FX, and world markets."""
    try:
        from unified_news_pipeline import unified_news_pipeline
        return _news_cached(("global",), lambda: unified_news_pipeline.get_global_macro(limit=40))
    except Exception as e:
        logger.error(f"Error serving global macro news: {e}")
        return news_service.fetch_global_macro_news()

@app.get("/api/news/feed")
def get_live_news_feed(
    category: Optional[str] = Query(None),
    source: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0)
):
    """Returns Live News Feed: continuous timeline sorted strictly by original publication timestamp."""
    try:
        from unified_news_pipeline import unified_news_pipeline
        return _news_cached(("feed", category, source, limit, offset), lambda: unified_news_pipeline.get_live_news_feed(
            category=category,
            source=source,
            limit=limit,
            offset=offset
        ))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/admin/news/audit", dependencies=[Depends(require_admin)])
def get_admin_news_audit():
    """Admin quality monitoring endpoint for connectors, deduplication, and quality metrics."""
    try:
        from unified_news_pipeline import unified_news_pipeline
        return unified_news_pipeline.get_admin_audit_metrics()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/admin/news/sync", dependencies=[Depends(require_admin)])
def trigger_news_sync():
    """Manually triggers synchronization across all configured source connectors."""
    try:
        from unified_news_pipeline import unified_news_pipeline
        res = unified_news_pipeline.sync_all_sources()
        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/news/stock-search")
def search_stock_news(
    symbol: str = Query(..., description="NSE symbol, BSE scrip code, company name, or verified alias"),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    from_date: Optional[str] = Query(None, description="YYYY-MM-DD"),
    to_date: Optional[str] = Query(None, description="YYYY-MM-DD"),
    priority: Optional[str] = Query(None, description="P0, P1, P2, P3, or ALL"),
    sentiment: Optional[str] = Query(None, description="BULLISH, BEARISH, NEUTRAL, MIXED, or ALL")
):
    """
    Stock News Finder with Strict Relevance Hierarchy:
    LEVEL 1: Exact company news (Primary or Secondary entity matches only).
    LEVEL 2: Sector-related news (Fallback only if zero exact-stock articles exist).
    LEVEL 3: No match ("No recent relevant news found for this stock or its sector.").
    """
    try:
        from stock_news_finder import stock_news_finder
        res = stock_news_finder.search_stock_news(
            symbol_or_query=symbol,
            page=page,
            limit=limit,
            from_date=from_date,
            to_date=to_date,
            priority=priority,
            sentiment=sentiment
        )
        return res
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/news/stock-autocomplete")
def autocomplete_stock_news(
    query: Optional[str] = Query("", description="Prefix or search query for symbol, BSE code, or company name"),
    limit: int = Query(10, ge=1, le=30)
):
    """
    Rapid company autocomplete for the Stock News Finder using existing company master database.
    """
    try:
        from stock_master_service import stock_master_service
        return stock_master_service.autocomplete(query=query or "", limit=limit)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# The calendar does a Yahoo lookup per company (~14 s cold), so serve it from memory and rebuild in the
# background: callers get the last good copy instantly, and only the very first call waits.
_EARNINGS_TTL = 15 * 60
_earnings_cache: Dict[str, Any] = {"data": None, "at": 0.0}
_earnings_lock = threading.Lock()


def _rebuild_earnings_cache():
    if not _earnings_lock.acquire(blocking=False):
        return                                     # a rebuild is already running
    try:
        data = news_service.get_upcoming_earnings_calendar()
        if data:
            _earnings_cache["data"], _earnings_cache["at"] = data, time.time()
    except Exception as e:
        logging.getLogger("stockgpt").warning("earnings cache rebuild failed: %s", e)
    finally:
        _earnings_lock.release()


@app.get("/api/earnings/upcoming")
def get_upcoming_earnings():
    """Returns verified upcoming earnings calendar & board meetings for Indian equities."""
    if _earnings_cache["data"] is None:
        _rebuild_earnings_cache()
        if _earnings_cache["data"] is None:        # another request is building it: wait for that one
            with _earnings_lock:
                pass
        return _earnings_cache["data"] or []
    if time.time() - _earnings_cache["at"] > _EARNINGS_TTL:
        threading.Thread(target=_rebuild_earnings_cache, name="earnings-cache", daemon=True).start()
    return _earnings_cache["data"]

@app.get("/api/admin/earnings/audit", dependencies=[Depends(require_admin)])
def get_earnings_audit_metrics():
    """Admin endpoint to monitor earnings pipeline data accuracy, provenance, and sync status."""
    try:
        from earnings_service import earnings_pipeline
        return earnings_pipeline.get_audit_metrics()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/admin/earnings/sync", dependencies=[Depends(require_admin)])
def trigger_earnings_sync():
    """Manually triggers synchronization with official exchange event calendars."""
    try:
        from earnings_service import earnings_pipeline
        count = earnings_pipeline.sync_earnings_events()
        return {"status": "SUCCESS", "message": f"Synchronized {count} corporate events from NSE"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ==================== NSE EXCHANGE DATA (admin) ====================

@app.post("/api/admin/exchange/sync", dependencies=[Depends(require_admin)])
def exchange_sync_now():
    """Poll NSE's RSS feeds once, now."""
    import exchange_feed
    return {"added": exchange_feed.collector.run_once(), "status": exchange_feed.collector.status}


def _import(kind: str, csv_text: str):
    import exchange_feed
    fn = {"insider": exchange_feed.import_insider_csv, "announcements": exchange_feed.import_announcements_csv,
          "quarters": exchange_feed.import_quarters_csv}[kind]
    try:
        return fn(csv_text)
    except exchange_feed.ExchangeError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/admin/import/insider", dependencies=[Depends(require_admin)])
def import_insider(csv_text: str = Body(..., media_type="text/csv")):
    """The CSV from NSE's website: Corporate filings > Insider trading > Download (.csv)."""
    return _import("insider", csv_text)


@app.post("/api/admin/import/announcements", dependencies=[Depends(require_admin)])
def import_announcements(csv_text: str = Body(..., media_type="text/csv")):
    """The CSV from NSE's website: Corporate filings > Announcements > Download (.csv)."""
    return _import("announcements", csv_text)


@app.post("/api/admin/import/quarters", dependencies=[Depends(require_admin)])
def import_quarters(csv_text: str = Body(..., media_type="text/csv")):
    """Quarterly results: symbol, period_end, revenue_cr, operating_profit_cr, net_profit_cr, eps."""
    return _import("quarters", csv_text)

@app.websocket("/ws/market-data")
async def websocket_market_data(websocket: WebSocket):
    """Live bidirectional WebSocket for tick-by-tick streaming"""
    await stream_manager.connect(websocket)
    try:
        while True:
            data = await websocket.receive_text()
            try:
                msg = json.loads(data)
                action = msg.get("action")
                symbols = msg.get("symbols", [])
                if action == "SUBSCRIBE":
                    await stream_manager.subscribe(websocket, symbols)
                elif action == "UNSUBSCRIBE":
                    stream_manager.unsubscribe(websocket, symbols)
            except Exception:
                pass
    except WebSocketDisconnect:
        stream_manager.disconnect(websocket)
    except Exception:
        stream_manager.disconnect(websocket)

class CopilotHistoryTurn(BaseModel):
    role: str  # "user" | "assistant"
    content: str = Field(..., max_length=8000)

class AICopilotQueryRequest(BaseModel):
    symbol: str = Field(..., max_length=40)
    timeframe: str = Field("15m", max_length=8)
    query: str = Field(..., max_length=2000)
    visible_candles: Optional[List[Dict[str, Any]]] = Field(None, max_length=2000)
    history: Optional[List[CopilotHistoryTurn]] = None


# Each Copilot answer is a paid LLM call: cap it per account (or per IP when logged out), plus an overall ceiling
# for anonymous traffic, so a script can't run up the AI bill or starve everyone else of quota.
from auth import RateLimiter, client_ip, decode_token as _decode_token
_copilot_minute = RateLimiter(15, 60)
_copilot_day = RateLimiter(300, 24 * 3600)
_copilot_anon_minute = RateLimiter(120, 60)


def _copilot_rate_limit(request: Request, authorization: Optional[str]) -> None:
    payload = None
    if authorization and authorization.lower().startswith("bearer "):
        payload = _decode_token(authorization.split(" ", 1)[1].strip())
    key = f"u{payload['uid']}" if payload else f"ip:{client_ip(request)}"
    if not payload and not _copilot_anon_minute.allow("anon"):
        raise HTTPException(status_code=429, detail="The Copilot is busy right now. Please log in or try again in a minute.")
    if not _copilot_minute.allow(key):
        raise HTTPException(status_code=429, detail="You're asking very fast - please wait a minute before the next question.")
    if not _copilot_day.allow(key):
        raise HTTPException(status_code=429, detail="Daily Copilot limit reached. Please try again tomorrow.")

def _optional_user(authorization: Optional[str], session):
    """Copilot works logged-out too; when a valid token is sent it can also read the user's own data."""
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    try:
        from auth import decode_token
        from models import User
        payload = decode_token(authorization.split(" ", 1)[1].strip())
        if not payload:
            return None
        user = session.get(User, int(payload["uid"]))
        if user and (user.token_version or 0) == int(payload.get("tv", 0)):
            return user
    except Exception:
        return None
    return None


def _copilot_inputs(req: "AICopilotQueryRequest", authorization: Optional[str]) -> Dict[str, Any]:
    """Everything the Copilot needs: knowledge-base retrieval, live tools and the chart snapshot."""
    from sqlmodel import Session as _Session
    from ai_context import build_quantitative_market_snapshot
    from models import engine as _engine
    from rag import local_rag
    from rag.live import plan_and_fetch
    from rag.retriever import LocalRAG

    symbol = market_data._normalize_symbol(req.symbol)
    history = [t.model_dump() for t in (req.history or [])][-20:]   # recent turns only (bounded prompt size)
    query = req.query.strip()
    # Follow-ups ("and its RSI?", "what about that one?") keep talking about the symbol named last turn
    search_query = query
    last_user = next((h["content"] for h in reversed(history) if h.get("role") == "user"), "")
    if last_user and re.search(r"\b(its|that|same|them|those|this one|that one|what about|and)\b", query, re.I):
        prev = [s for s in local_rag.detect_symbols(last_user, None) if s != symbol]
        if prev and not [s for s in local_rag.detect_symbols(query, None)]:
            search_query = f"{query} ({' '.join(prev[:2])})"

    live_info: Dict[str, Any] = {}
    with _Session(_engine) as session:
        user = _optional_user(authorization, session)
        user_id = user.id if user else None
        # 1) Local RAG: stored news, companies, earnings, the user's trades/journal, help guide (~1-10 ms)
        try:
            rag = local_rag.retrieve(search_query, session=session, user=user, active_symbol=symbol)
        except Exception as e:
            logger.warning(f"RAG retrieval failed: {e}")
            rag = {"intents": ["chart"], "docs": [], "sources": [], "context": ""}
        # 2) Live tools: quotes / technicals for any named symbol, screener news, earnings calendar,
        #    period trade reports, live portfolio, market overview, movers, position sizing
        try:
            live_docs, live_info = plan_and_fetch(search_query, rag, session, user, symbol, req.timeframe)
            rag = LocalRAG.prepend(rag, live_docs)
        except Exception as e:
            logger.warning(f"Live copilot tools failed: {e}")
        rag["about_active"] = live_info.get("about_active", True)
        rag["needs_login"] = live_info.get("needs_login", False)

    chart_question = "chart" in rag.get("intents", ["chart"]) and rag["about_active"]
    candles = (req.visible_candles or [])[-300:]
    if not candles or len(candles) < 10:
        try:
            candles = market_data.get_historical_candles(symbol, interval=req.timeframe, period="5d")[-300:]
        except Exception:
            candles = []
    if not candles and not rag.get("docs"):
        raise HTTPException(status_code=404, detail=f"No chart data available for {symbol} right now.")
    macro_candles = None
    if chart_question and candles:   # higher-timeframe confluence only matters for chart questions
        if req.timeframe in ["1m", "5m", "15m", "30m"]:
            macro_tf, macro_period = "1h", "1mo"
        elif req.timeframe in ["1h", "2h", "4h"]:
            macro_tf, macro_period = "1d", "6mo"
        else:
            macro_tf, macro_period = "1wk", "2y"
        try:
            macro_candles = market_data.get_historical_candles(symbol, interval=macro_tf, period=macro_period)
        except Exception:
            macro_candles = None
    snapshot = build_quantitative_market_snapshot(
        symbol=symbol, timeframe=req.timeframe, candles=candles, macro_candles=macro_candles
    ) if candles else {"symbol": symbol, "timeframe": req.timeframe, "error": "No chart data available"}
    extra = {"rag_ms": rag.get("ms"), "live_tools": live_info.get("tools", []), "live_ms": live_info.get("ms"),
             "personalised": user_id is not None}
    return {"query": query, "snapshot": snapshot, "history": history, "rag": rag,
            "user_key": f"u{user_id}" if user_id else "anon", "extra": extra}


@app.post("/api/ai/copilot")
def ai_copilot_endpoint(req: AICopilotQueryRequest, request: Request, authorization: Optional[str] = Header(default=None)):
    if not req.query or not req.query.strip():
        raise HTTPException(status_code=400, detail="Please type a question for the copilot.")
    _copilot_rate_limit(request, authorization)
    try:
        from ai_service import ai_copilot
        inp = _copilot_inputs(req, authorization)
        response = ai_copilot.generate_copilot_response(
            user_query=inp["query"], market_snapshot=inp["snapshot"], conversation_history=inp["history"],
            rag=inp["rag"], user_key=inp["user_key"])
        response.update(inp["extra"])
        return {"status": "SUCCESS", "data": response}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Copilot failed")
        raise HTTPException(status_code=500, detail=f"AI Copilot Error: {str(e)}")


@app.post("/api/ai/copilot/stream")
def ai_copilot_stream(req: AICopilotQueryRequest, request: Request, authorization: Optional[str] = Header(default=None)):
    """Server-Sent Events: status -> meta -> delta... -> [replace] -> done (or error)."""
    from fastapi.responses import StreamingResponse
    if not req.query or not req.query.strip():
        raise HTTPException(status_code=400, detail="Please type a question for the copilot.")
    _copilot_rate_limit(request, authorization)

    def sse(event: str, data: Any) -> str:
        return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"

    def events():
        from ai_service import ai_copilot
        yield sse("status", {"text": "Gathering live data…"})
        try:
            inp = _copilot_inputs(req, authorization)
        except HTTPException as e:
            yield sse("error", {"detail": e.detail})
            return
        except Exception as e:
            logger.exception("Copilot inputs failed")
            yield sse("error", {"detail": f"AI Copilot Error: {e}"})
            return
        try:
            for ev, data in ai_copilot.stream_copilot_response(
                    user_query=inp["query"], market_snapshot=inp["snapshot"], conversation_history=inp["history"],
                    rag=inp["rag"], user_key=inp["user_key"]):
                if ev == "meta":
                    data = {**data, **inp["extra"]}
                yield sse(ev, data)
        except Exception as e:
            logger.exception("Copilot stream failed")
            yield sse("error", {"detail": f"AI Copilot Error: {e}"})

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no",
                                      "Content-Encoding": "identity"})   # never gzip-buffer the token stream


@app.get("/api/ai/rag-status")
def rag_status():
    """Size of the Copilot's local knowledge base (for diagnostics)."""
    from rag import local_rag
    local_rag.ensure_ready()
    return local_rag.stats

@app.get("/api/health")
def health_check():
    """Ultra-light endpoint used by the frontend to wake the server and check liveness."""
    # `persistent_storage` lets the UI warn visitors when accounts would be wiped on the next restart
    import db_activity
    return {"status": "ok", "time": int(time.time()),
            "database": "sqlite" if IS_SQLITE else "postgresql",
            "persistent_storage": not storage_is_temporary(),
            "db_usage": db_activity.stats()}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
