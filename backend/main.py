import os
from pathlib import Path
from dotenv import load_dotenv

# Ensure environment variables are loaded immediately on backend start
load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

from fastapi import FastAPI, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from sqlmodel import Session, select
from typing import List, Optional, Dict, Any
from pydantic import BaseModel
import time
import json
import logging
import hashlib
import secrets
from datetime import datetime, timezone

from models import (
    engine, create_db_and_tables, User, Order, Position, Trade, WatchlistItem,
    OrderType, OrderProduct, OrderCategory, OrderStatus
)
from engine import PaperTradingEngine, OrderExecutionError
from market_data import market_data
from streamer import stream_manager
from backtester import backtester
from news_service import news_service

logger = logging.getLogger("stockgpt.api")

app = FastAPI(title="Indian Market Paper Trading API", version="1.0.0")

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

trading_engine = PaperTradingEngine()

# Password hashing utilities
def hash_password(password: str, salt: str) -> str:
    return hashlib.sha256((salt + password).encode("utf-8")).hexdigest()

def verify_password(password: str, salt: str, password_hash: str) -> bool:
    return hash_password(password, salt) == password_hash

class SignUpRequest(BaseModel):
    username: str
    password: str
    initial_balance: float = 1000000.0

class LoginRequest(BaseModel):
    username: str
    password: str

class GuestSessionRequest(BaseModel):
    guest_id: Optional[str] = None
    initial_balance: float = 1000000.0

class ConvertGuestRequest(BaseModel):
    guest_username: str
    new_username: str
    password: str

@app.on_event("startup")
def on_startup():
    create_db_and_tables()
    with Session(engine) as session:
        trading_engine.get_or_create_user(username="trader", initial_balance=1000000.0, session=session)
    # Warm the news database in the background so the first visitor isn't blocked by ingestion
    if os.environ.get("DISABLE_NEWS_REFRESH") != "1":
        try:
            from unified_news_pipeline import unified_news_pipeline
            unified_news_pipeline.start_background_refresh(interval_seconds=600)
        except Exception as e:
            logger.error(f"Could not start background news refresh: {e}")

def get_session():
    with Session(engine, expire_on_commit=False) as session:
        yield session

class PlaceOrderRequest(BaseModel):
    symbol: str
    quantity: int
    order_type: OrderType
    price: Optional[float] = None  # If None, automatically filled with live market LTP
    product_type: OrderProduct = OrderProduct.CNC
    category: OrderCategory = OrderCategory.MARKET
    trigger_price: Optional[float] = None
    target_price: Optional[float] = None
    parent_order_id: Optional[int] = None
    username: str = "trader"

class AddWatchlistRequest(BaseModel):
    symbol: str
    name: str = ""
    exchange: str = "NSE"
    username: str = "trader"

# ==================== MARKET DATA ENDPOINTS ====================

@app.get("/api/market/search")
def search_symbols(q: str = Query("", description="Symbol or company name prefix to search"), limit: int = 15):
    """TradingView-style autocomplete search for NSE symbols and company names"""
    return market_data.search_symbols(query=q, limit=limit)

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
    candles = market_data.get_historical_candles(symbol, interval=interval, period=period)
    return {
        "symbol": symbol.upper().replace(".NS", ""),
        "interval": interval,
        "period": period,
        "count": len(candles),
        "candles": candles
    }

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

@app.get("/api/news/critical")
def get_critical_news():
    """Returns critical and high-impact breaking news (P0/P1) for floating marquee strip."""
    try:
        from unified_news_pipeline import unified_news_pipeline
        articles = unified_news_pipeline.get_market_intelligence(limit=10)
        # Select P0/P1 or high impact
        critical = [a for a in articles if a.get("priority") in ["P0", "P1"] or a.get("impact") in ["CRITICAL", "HIGH"]]
        return critical if critical else articles[:6]
    except Exception:
        return news_service.get_critical_breaking_news()

@app.get("/api/news/india")
def get_indian_news(
    sector: Optional[str] = Query(None, description="Optional sector filter"),
    priority: Optional[str] = Query(None, description="P0, P1, P2, P3"),
    sentiment: Optional[str] = Query(None, description="BULLISH, BEARISH, NEUTRAL, MIXED")
):
    """Returns Market Intelligence: verified Indian stock market news with sector & sentiment tags."""
    try:
        from unified_news_pipeline import unified_news_pipeline
        return unified_news_pipeline.get_market_intelligence(
            sector=sector,
            priority=priority,
            sentiment=sentiment,
            limit=45
        )
    except Exception as e:
        logger.error(f"Error serving market intelligence: {e}")
        return news_service.fetch_indian_market_news()

@app.get("/api/news/global")
def get_global_news():
    """Returns Global Macro & Geopolitics: central banks, commodities, FX, and world markets."""
    try:
        from unified_news_pipeline import unified_news_pipeline
        return unified_news_pipeline.get_global_macro(limit=40)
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
        return unified_news_pipeline.get_live_news_feed(
            category=category,
            source=source,
            limit=limit,
            offset=offset
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/admin/news/audit")
def get_admin_news_audit():
    """Admin quality monitoring endpoint for connectors, deduplication, and quality metrics."""
    try:
        from unified_news_pipeline import unified_news_pipeline
        return unified_news_pipeline.get_admin_audit_metrics()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/admin/news/sync")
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

@app.get("/api/earnings/upcoming")
def get_upcoming_earnings():
    """Returns verified upcoming earnings calendar & board meetings for Indian equities."""
    return news_service.get_upcoming_earnings_calendar()

@app.get("/api/admin/earnings/audit")
def get_earnings_audit_metrics():
    """Admin endpoint to monitor earnings pipeline data accuracy, provenance, and sync status."""
    try:
        from earnings_service import earnings_pipeline
        return earnings_pipeline.get_audit_metrics()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/admin/earnings/sync")
def trigger_earnings_sync():
    """Manually triggers synchronization with official exchange event calendars."""
    try:
        from earnings_service import earnings_pipeline
        count = earnings_pipeline.sync_earnings_events()
        return {"status": "SUCCESS", "message": f"Synchronized {count} corporate events from NSE"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/ipo/tracker")
def get_ipo_tracker(category: str = Query("ALL")):
    """Returns active, upcoming, and closed/listed IPOs strictly from 2025 onwards."""
    try:
        from ipo_service import ipo_pipeline
        return ipo_pipeline.get_structured_ipo_radar(filter_type=category)
    except Exception as e:
        return news_service.get_ipo_tracker_data()

@app.get("/api/admin/ipo/audit")
def get_admin_ipo_audit():
    """Admin dashboard endpoint to monitor IPO dataset verification, source metrics, and lifecycle."""
    try:
        from ipo_service import ipo_pipeline
        return ipo_pipeline.get_admin_ipo_audit()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/admin/ipo/sync")
def trigger_ipo_sync():
    """Manually triggers background sync across official exchange, SEBI filings, and live CMP feeds."""
    try:
        from ipo_service import ipo_pipeline
        count = ipo_pipeline.sync_ipo_database()
        ipo_pipeline.update_live_listed_cmps()
        return {"status": "SUCCESS", "message": f"Successfully synchronized {count} Indian IPO records"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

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
                    stream_manager.subscribe(websocket, symbols)
                elif action == "UNSUBSCRIBE":
                    stream_manager.unsubscribe(websocket, symbols)
            except Exception:
                pass
    except WebSocketDisconnect:
        stream_manager.disconnect(websocket)
    except Exception:
        stream_manager.disconnect(websocket)

# ==================== AUTHENTICATION & USER ENDPOINTS ====================

@app.get("/api/auth/check-username")
def check_username_availability(username: str = Query(...), session: Session = Depends(get_session)):
    clean_username = username.strip()
    if not clean_username:
        return {"available": False, "message": "Username cannot be empty"}
    existing = session.exec(select(User).where(User.username == clean_username)).first()
    if existing:
        return {"available": False, "message": "Username already taken. Please choose another username."}
    return {"available": True, "message": "Username is available"}

@app.post("/api/auth/signup")
def signup(req: SignUpRequest, session: Session = Depends(get_session)):
    clean_username = req.username.strip()
    if not clean_username:
        raise HTTPException(status_code=400, detail="Username cannot be empty")
    if len(req.password) < 4:
        raise HTTPException(status_code=400, detail="Password must be at least 4 characters long")

    existing = session.exec(select(User).where(User.username == clean_username)).first()
    if existing:
        raise HTTPException(
            status_code=400,
            detail=f"Username '{clean_username}' is already signed up. Please log in or pick a different username."
        )

    salt = secrets.token_hex(16)
    p_hash = hash_password(req.password, salt)

    user = User(
        username=clean_username,
        password_hash=p_hash,
        salt=salt,
        is_guest=False,
        starting_balance=req.initial_balance,
        balance=req.initial_balance,
        realized_pnl=0.0,
        total_charges_paid=0.0
    )
    session.add(user)
    session.commit()
    session.refresh(user)

    # Initialize default watchlist
    default_symbols = [
        ("RELIANCE", "Reliance Industries Ltd"),
        ("TCS", "Tata Consultancy Services Ltd"),
        ("HDFCBANK", "HDFC Bank Ltd"),
        ("INFY", "Infosys Ltd"),
        ("ICICIBANK", "ICICI Bank Ltd"),
        ("ITC", "ITC Limited"),
        ("BHARTIARTL", "Bharti Airtel Ltd"),
        ("SBIN", "State Bank of India")
    ]
    for sym, name in default_symbols:
        session.add(WatchlistItem(symbol=sym, name=name, exchange="NSE", user_id=user.id))
    session.commit()

    return {
        "status": "SUCCESS",
        "message": "User registered successfully",
        "user": {
            "id": user.id,
            "username": user.username,
            "balance": user.balance,
            "is_guest": False,
            "created_at": user.created_at
        }
    }

@app.post("/api/auth/login")
def login(req: LoginRequest, session: Session = Depends(get_session)):
    clean_username = req.username.strip()
    user = session.exec(select(User).where(User.username == clean_username)).first()
    if not user or not user.password_hash or not user.salt:
        raise HTTPException(
            status_code=401,
            detail="Invalid username or password. If you don't have an account, please Sign Up."
        )

    if not verify_password(req.password, user.salt, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid password.")

    return {
        "status": "SUCCESS",
        "message": "Login successful",
        "user": {
            "id": user.id,
            "username": user.username,
            "balance": user.balance,
            "is_guest": False,
            "created_at": user.created_at
        }
    }

@app.post("/api/auth/guest")
def create_or_resume_guest(req: GuestSessionRequest, session: Session = Depends(get_session)):
    """
    Creates an ephemeral guest session or resumes an existing one during the browser session.
    """
    guest_username = req.guest_id
    if guest_username:
        user = session.exec(select(User).where(User.username == guest_username, User.is_guest == True)).first()
        if user:
            return {
                "status": "SUCCESS",
                "user": {
                    "id": user.id,
                    "username": user.username,
                    "balance": user.balance,
                    "is_guest": True,
                    "created_at": user.created_at
                }
            }

    # Generate new unique guest id
    random_id = secrets.token_hex(4)
    guest_username = f"guest_{random_id}"
    user = User(
        username=guest_username,
        is_guest=True,
        starting_balance=req.initial_balance,
        balance=req.initial_balance,
        realized_pnl=0.0,
        total_charges_paid=0.0
    )
    session.add(user)
    session.commit()
    session.refresh(user)

    # Add default bluechip watchlist for guest
    default_symbols = [
        ("RELIANCE", "Reliance Industries Ltd"),
        ("TCS", "Tata Consultancy Services Ltd"),
        ("HDFCBANK", "HDFC Bank Ltd"),
        ("INFY", "Infosys Ltd"),
        ("TATAMOTORS", "Tata Motors Ltd"),
        ("SBIN", "State Bank of India")
    ]
    for sym, name in default_symbols:
        session.add(WatchlistItem(symbol=sym, name=name, exchange="NSE", user_id=user.id))
    session.commit()

    return {
        "status": "SUCCESS",
        "user": {
            "id": user.id,
            "username": user.username,
            "balance": user.balance,
            "is_guest": True,
            "created_at": user.created_at
        }
    }

@app.post("/api/auth/convert-guest")
def convert_guest(req: ConvertGuestRequest, session: Session = Depends(get_session)):
    """
    Converts a guest's current session, holdings, trades, and orders into a permanent registered user account!
    """
    clean_username = req.new_username.strip()
    if not clean_username:
        raise HTTPException(status_code=400, detail="Username cannot be empty")
    if len(req.password) < 4:
        raise HTTPException(status_code=400, detail="Password must be at least 4 characters")

    existing = session.exec(select(User).where(User.username == clean_username)).first()
    if existing:
        raise HTTPException(status_code=400, detail=f"Username '{clean_username}' is already taken.")

    guest_user = session.exec(select(User).where(User.username == req.guest_username, User.is_guest == True)).first()
    if not guest_user:
        raise HTTPException(status_code=404, detail="Guest session not found")

    salt = secrets.token_hex(16)
    p_hash = hash_password(req.password, salt)

    guest_user.username = clean_username
    guest_user.password_hash = p_hash
    guest_user.salt = salt
    guest_user.is_guest = False

    session.add(guest_user)
    session.commit()
    session.refresh(guest_user)

    return {
        "status": "SUCCESS",
        "message": "Account successfully converted from Guest to Registered User!",
        "user": {
            "id": guest_user.id,
            "username": guest_user.username,
            "balance": guest_user.balance,
            "is_guest": False,
            "created_at": guest_user.created_at
        }
    }

@app.post("/api/auth/guest-cleanup")
def cleanup_guest(guest_username: str = Query(...), session: Session = Depends(get_session)):
    """
    Removes guest session records when guest closes the browser.
    """
    user = session.exec(select(User).where(User.username == guest_username, User.is_guest == True)).first()
    if user:
        # Delete orders, positions, trades, watchlist items
        orders = session.exec(select(Order).where(Order.user_id == user.id)).all()
        for o in orders:
            session.delete(o)
        positions = session.exec(select(Position).where(Position.user_id == user.id)).all()
        for p in positions:
            session.delete(p)
        trades = session.exec(select(Trade).where(Trade.user_id == user.id)).all()
        for t in trades:
            session.delete(t)
        wl = session.exec(select(WatchlistItem).where(WatchlistItem.user_id == user.id)).all()
        for w in wl:
            session.delete(w)
        session.delete(user)
        session.commit()
    return {"status": "SUCCESS", "message": "Guest data cleared"}

# ==================== PAPER TRADING / PORTFOLIO ENDPOINTS ====================

@app.get("/api/user")
def get_user_profile(username: str = "trader", session: Session = Depends(get_session)):
    user = session.exec(select(User).where(User.username == username)).first()
    if not user:
        user = trading_engine.get_or_create_user(username=username, session=session)
    return user

@app.get("/api/portfolio")
def get_portfolio(username: str = "trader", session: Session = Depends(get_session)):
    user = session.exec(select(User).where(User.username == username)).first()
    if not user:
        user = trading_engine.get_or_create_user(username=username, session=session)

    # Fetch live quotes for open holdings so MTM is accurately computed
    positions = session.exec(select(Position).where(Position.user_id == user.id, Position.quantity > 0)).all()
    live_prices = {}
    for pos in positions:
        quote = market_data.get_live_quote(pos.symbol)
        live_prices[pos.symbol] = quote["ltp"]

    return trading_engine.get_portfolio_summary(user_id=user.id, live_prices=live_prices, session=session)

@app.post("/api/orders")
def place_order(req: PlaceOrderRequest, session: Session = Depends(get_session)):
    user = session.exec(select(User).where(User.username == req.username)).first()
    if not user:
        user = trading_engine.get_or_create_user(username=req.username, session=session)

    # If price was omitted, automatically fill at current live market LTP
    exec_price = req.price
    if exec_price is None or exec_price <= 0:
        quote = market_data.get_live_quote(req.symbol)
        exec_price = quote["ltp"]

    try:
        order = trading_engine.place_order(
            user_id=user.id,
            symbol=req.symbol,
            quantity=req.quantity,
            order_type=req.order_type,
            price=exec_price,
            product_type=req.product_type,
            category=req.category,
            trigger_price=req.trigger_price,
            target_price=req.target_price,
            parent_order_id=req.parent_order_id,
            session=session
        )
        return {"status": "SUCCESS", "message": "Order executed successfully", "order": order}
    except OrderExecutionError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Server error: {str(e)}")

@app.post("/api/orders/{order_id}/cancel")
def cancel_order(order_id: int, username: str = "trader", session: Session = Depends(get_session)):
    user = session.exec(select(User).where(User.username == username)).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    order = session.get(Order, order_id)
    if not order or order.user_id != user.id:
        raise HTTPException(status_code=404, detail="Order not found")
    if order.status != OrderStatus.PENDING:
        raise HTTPException(status_code=400, detail=f"Cannot cancel order in status: {order.status}")

    order.status = OrderStatus.CANCELLED
    session.add(order)
    session.commit()
    session.refresh(order)
    return {"status": "SUCCESS", "message": f"Order #{order_id} cancelled", "order": order}

@app.get("/api/orders")
def get_orders(username: str = "trader", session: Session = Depends(get_session)):
    user = session.exec(select(User).where(User.username == username)).first()
    if not user:
        return []
    orders = session.exec(
        select(Order).where(Order.user_id == user.id).order_by(Order.timestamp.desc())
    ).all()
    return orders

@app.get("/api/trades")
def get_trades(username: str = "trader", session: Session = Depends(get_session)):
    user = session.exec(select(User).where(User.username == username)).first()
    if not user:
        return []
    trades = session.exec(
        select(Trade).where(Trade.user_id == user.id).order_by(Trade.timestamp.desc())
    ).all()
    return trades

@app.get("/api/watchlist")
def get_watchlist(username: str = "trader", session: Session = Depends(get_session)):
    user = session.exec(select(User).where(User.username == username)).first()
    if not user:
        user = trading_engine.get_or_create_user(username=username, session=session)
    items = session.exec(
        select(WatchlistItem).where(WatchlistItem.user_id == user.id)
    ).all()
    
    # Enrich watchlist with live quotes!
    enriched = []
    for it in items:
        quote = market_data.get_live_quote(it.symbol)
        enriched.append({
            "id": it.id,
            "symbol": it.symbol,
            "name": it.name or it.symbol,
            "exchange": it.exchange,
            "ltp": quote["ltp"],
            "change": quote["change"],
            "change_percent": quote["change_percent"],
            "high": quote["high"],
            "low": quote["low"],
            "open": quote["open"],
            "volume": quote["volume"],
            "is_simulated": quote.get("is_simulated", False)
        })
    return enriched

@app.post("/api/watchlist")
def add_watchlist_item(req: AddWatchlistRequest, session: Session = Depends(get_session)):
    user = session.exec(select(User).where(User.username == req.username)).first()
    if not user:
        user = trading_engine.get_or_create_user(username=req.username, session=session)
    sym = req.symbol.upper().strip()

    # Reject foreign/non-NSE registered stocks (e.g. NYSE/NASDAQ stocks)
    if not market_data.is_valid_nse_symbol(sym):
        raise HTTPException(
            status_code=400,
            detail=f"Symbol '{sym}' is not registered on the National Stock Exchange of India (NSE). Only NSE equity instruments are supported."
        )

    existing = session.exec(
        select(WatchlistItem).where(WatchlistItem.user_id == user.id, WatchlistItem.symbol == sym)
    ).first()
    if existing:
        return {"status": "EXISTS", "item": existing}
    new_item = WatchlistItem(symbol=sym, name=req.name or sym, exchange=req.exchange, user_id=user.id)
    session.add(new_item)
    session.commit()
    session.refresh(new_item)
    return {"status": "SUCCESS", "item": new_item}

@app.delete("/api/watchlist/{item_id}")
def delete_watchlist_item(item_id: int, session: Session = Depends(get_session)):
    item = session.get(WatchlistItem, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Watchlist item not found")
    session.delete(item)
    session.commit()
    return {"status": "SUCCESS", "deleted_id": item_id}

@app.post("/api/portfolio/reset")
def reset_portfolio(username: str = "trader", session: Session = Depends(get_session)):
    user = session.exec(select(User).where(User.username == username)).first()
    if not user:
        user = trading_engine.get_or_create_user(username=username, session=session)
    trading_engine.reset_account(user_id=user.id, session=session)
    return {"status": "SUCCESS", "message": "Account reset back to ₹10,00,000"}

class RunBacktestRequest(BaseModel):
    symbol: str
    strategy: str = "EMA_CROSS"
    interval: str = "1d"
    period: str = "1y"
    initial_capital: float = 100000.0
    params: Optional[Dict[str, Any]] = None

@app.post("/api/backtest/run")
def run_backtest_endpoint(req: RunBacktestRequest):
    try:
        results = backtester.run_backtest(
            symbol=req.symbol,
            strategy_name=req.strategy,
            interval=req.interval,
            period=req.period,
            initial_capital=req.initial_capital,
            params=req.params or {}
        )
        return {"status": "SUCCESS", "data": results}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

class CopilotHistoryTurn(BaseModel):
    role: str  # "user" | "assistant"
    content: str

class AICopilotQueryRequest(BaseModel):
    symbol: str
    timeframe: str = "15m"
    query: str
    visible_candles: Optional[List[Dict[str, Any]]] = None
    history: Optional[List[CopilotHistoryTurn]] = None

@app.post("/api/ai/copilot")
def ai_copilot_endpoint(req: AICopilotQueryRequest):
    if not req.query or not req.query.strip():
        raise HTTPException(status_code=400, detail="Please type a question for the copilot.")
    try:
        from ai_context import build_quantitative_market_snapshot
        from ai_service import ai_copilot

        # Prefer the exact candles the user is looking at; otherwise fetch from the market provider
        candles = req.visible_candles
        if not candles or len(candles) < 10:
            candles = market_data.get_historical_candles(req.symbol, interval=req.timeframe, period="5d")
        if not candles:
            raise HTTPException(status_code=404, detail=f"No chart data available for {req.symbol.upper()} right now.")

        # Higher timeframe confluence is a nice-to-have: never fail the request because of it
        macro_tf = "1h" if req.timeframe in ["1m", "5m", "15m", "30m"] else "1d"
        macro_period = "1mo" if macro_tf == "1h" else "6mo"
        try:
            macro_candles = market_data.get_historical_candles(req.symbol, interval=macro_tf, period=macro_period)
        except Exception:
            macro_candles = None

        snapshot = build_quantitative_market_snapshot(
            symbol=req.symbol,
            timeframe=req.timeframe,
            candles=candles,
            macro_candles=macro_candles
        )

        history = [t.model_dump() for t in (req.history or [])]
        response = ai_copilot.generate_copilot_response(
            user_query=req.query,
            market_snapshot=snapshot,
            conversation_history=history
        )
        return {"status": "SUCCESS", "data": response}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"AI Copilot Error: {str(e)}")

@app.get("/api/health")
def health_check():
    """Ultra-light endpoint used by the frontend to wake the server and check liveness."""
    return {"status": "ok", "time": int(time.time())}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
