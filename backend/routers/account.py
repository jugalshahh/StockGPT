"""
Account routes: authentication, portfolio, orders, lifetime trade history, trading journal and watchlist.
Every route identifies the caller from the Bearer token (never from a username parameter).
"""
import logging
import secrets
from datetime import timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlmodel import Session, select

from auth import (
    RateLimiter, client_ip, create_token, decode_token, find_user_by_username, get_current_user, get_session,
    hash_password, needs_rehash, user_payload, validate_credentials, verify_password,
)
from engine import OrderExecutionError, PaperTradingEngine
from indices import INDICES, NOT_TRADABLE_MSG, is_index, resolve_index
from market_data import market_data
from models import (
    CashLedger, Order, OrderCategory, OrderProduct, OrderStatus, OrderType, Position, Trade,
    TradeJournal, User, WatchlistItem, engine, get_utc_now, lock_user,
)

logger = logging.getLogger("stockgpt.account")
router = APIRouter()


def _quotes_for(symbols) -> Dict[str, Dict]:
    """Quotes for many symbols in one batched Yahoo request, keyed by the symbol as given. Never raises."""
    if not symbols:
        return {}
    try:
        got = market_data.get_live_quotes(symbols)
    except Exception:
        return {}
    return {s: got.get(market_data._normalize_symbol(s)) or {} for s in symbols}
trading_engine = PaperTradingEngine()

DEFAULT_WATCHLIST = [
    ("RELIANCE", "Reliance Industries Ltd"),
    ("TCS", "Tata Consultancy Services Ltd"),
    ("HDFCBANK", "HDFC Bank Ltd"),
    ("INFY", "Infosys Ltd"),
    ("ICICIBANK", "ICICI Bank Ltd"),
    ("ITC", "ITC Limited"),
    ("BHARTIARTL", "Bharti Airtel Ltd"),
    ("SBIN", "State Bank of India"),
]


# ============================================================ request models

class SignUpRequest(BaseModel):
    username: str
    password: str
    initial_balance: float = 1000000.0
    guest_token: Optional[str] = None  # carry an active guest's trades into the new account


class LoginRequest(BaseModel):
    username: str
    password: str


class GuestSessionRequest(BaseModel):
    guest_id: Optional[str] = None  # legacy, ignored
    initial_balance: float = 1000000.0


class ConvertGuestRequest(BaseModel):
    new_username: str
    password: str
    guest_username: Optional[str] = None  # legacy, ignored: identity comes from the token


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


class PlaceOrderRequest(BaseModel):
    symbol: str
    quantity: int = Field(..., ge=1, le=10_000_000)
    order_type: OrderType
    price: Optional[float] = None
    product_type: OrderProduct = OrderProduct.CNC
    category: OrderCategory = OrderCategory.MARKET
    trigger_price: Optional[float] = None
    target_price: Optional[float] = None
    parent_order_id: Optional[int] = None   # ignored: bracket legs are only ever created by the engine itself
    variety: str = "REGULAR"          # REGULAR | AMO | GTT (REGULAR becomes AMO automatically when the market is closed)
    sl_market: bool = False           # SL-M: market order once the trigger is hit


class ModifyOrderRequest(BaseModel):
    quantity: Optional[int] = Field(None, le=10_000_000)
    price: Optional[float] = None
    trigger_price: Optional[float] = None
    category: Optional[OrderCategory] = None
    sl_market: Optional[bool] = None


class AddWatchlistRequest(BaseModel):
    symbol: str = Field(..., max_length=40)
    name: str = Field("", max_length=120)
    exchange: str = Field("NSE", max_length=8)


class JournalUpsertRequest(BaseModel):
    setup: str = ""
    thesis: str = ""
    emotion: str = ""
    rating: int = 0
    followed_plan: Optional[bool] = None
    mistakes: str = ""
    lessons: str = ""
    tags: str = ""
    notes: str = ""


# ============================================================ helpers

def _seed_watchlist(session: Session, user: User):
    for sym, name in DEFAULT_WATCHLIST:
        session.add(WatchlistItem(symbol=sym, name=name, exchange="NSE", user_id=user.id))
    session.commit()


def _touch(session: Session, user: User):
    """Keeps guest accounts alive while in use (stale guests are purged after 48h)."""
    if user.is_guest:
        user.last_login_at = get_utc_now()
        session.add(user)
        session.commit()


def _user_owned_tables():
    """Every table with a user_id column that references user.id, children before parents (FK order). Discovered
    from the models, so a feature that adds a per-user table is covered automatically: the old hand-written list
    missed backtest_run, and one guest who had run a backtest made the whole cleanup fail."""
    from sqlmodel import SQLModel
    user_table = User.__tablename__
    out = []
    for t in reversed(SQLModel.metadata.sorted_tables):
        col = t.c.get("user_id")
        if col is not None and any(fk.column.table.name == user_table for fk in col.foreign_keys):
            out.append(t)
    return out


def _purge_user(session: Session, user: User):
    from sqlalchemy import delete, update
    order_t = Order.__table__
    # Bracket legs reference their parent order (strict FKs on Postgres): detach them first
    session.execute(update(order_t).where(order_t.c.user_id == user.id).values(parent_order_id=None))
    for t in _user_owned_tables():
        session.execute(delete(t).where(t.c.user_id == user.id))
    session.flush()
    session.delete(user)


def cleanup_stale_guests(max_age_hours: int = 48) -> int:
    """Deletes guest accounts inactive for more than max_age_hours. Registered users are never touched."""
    cutoff = get_utc_now() - timedelta(hours=max_age_hours)
    removed = 0
    with Session(engine) as session:
        stale = []
        for g in session.exec(select(User).where(User.is_guest == True)).all():  # noqa: E712
            seen = g.last_login_at or g.created_at
            if seen is not None and seen.tzinfo is None:
                seen = seen.replace(tzinfo=timezone.utc)
            if seen is not None and seen < cutoff:
                stale.append(g.id)
    for gid in stale:                              # one transaction per guest: one bad row can't block the rest
        with Session(engine) as session:
            try:
                g = session.get(User, gid)
                if g is not None:
                    _purge_user(session, g)
                    session.commit()
                    removed += 1
            except Exception as e:
                session.rollback()
                logger.warning("Could not remove guest %s: %s", gid, str(e)[:200])
    return removed


# ============================================================ auth

@router.get("/api/auth/check-username")
def check_username_availability(username: str = Query(...), session: Session = Depends(get_session)):
    clean = username.strip()
    if len(clean) < 3:
        return {"available": False, "message": "Username must be at least 3 characters"}
    if find_user_by_username(session, clean):
        return {"available": False, "message": "Username already taken. Please choose another username."}
    return {"available": True, "message": "Username is available"}


# New accounts per client IP (and overall) - stops scripts from flooding the database with throwaway accounts
_signup_per_ip = RateLimiter(40, 3600)
_guest_per_ip = RateLimiter(40, 3600)
_new_accounts_total = RateLimiter(600, 3600)


def _account_creation_allowed(limiter: RateLimiter, request: Request) -> None:
    if not limiter.allow(client_ip(request)) or not _new_accounts_total.allow("all"):
        raise HTTPException(status_code=429, detail="Too many new accounts from this network. Please try again later.")


@router.post("/api/auth/signup")
def signup(req: SignUpRequest, request: Request, session: Session = Depends(get_session)):
    clean = validate_credentials(req.username, req.password)
    if find_user_by_username(session, clean):
        raise HTTPException(status_code=400,
                            detail=f"Username '{clean}' is already registered. Please log in or pick another username.")

    # If the visitor was trading as a guest, upgrade that account in place so nothing is lost
    payload = decode_token(req.guest_token) if req.guest_token else None
    guest = session.get(User, int(payload["uid"])) if payload else None
    if guest is not None and guest.is_guest:
        guest.username = clean
        guest.password_hash = hash_password(req.password)
        guest.salt = None
        guest.is_guest = False
        guest.token_version = (guest.token_version or 0) + 1
        guest.last_login_at = get_utc_now()
        session.add(guest)
        session.commit()
        session.refresh(guest)
        return {"status": "SUCCESS", "message": "Account created", "user": user_payload(guest, create_token(guest))}

    _account_creation_allowed(_signup_per_ip, request)
    balance = min(max(float(req.initial_balance or 1000000.0), 10_000.0), 100_000_000.0)
    user = User(username=clean, password_hash=hash_password(req.password), salt=None, is_guest=False,
                starting_balance=balance, balance=balance, last_login_at=get_utc_now())
    session.add(user)
    session.commit()
    session.refresh(user)
    _seed_watchlist(session, user)
    return {"status": "SUCCESS", "message": "User registered successfully", "user": user_payload(user, create_token(user))}


# Simple in-memory brute-force guard: per (username, client IP), max failures in a rolling window
_LOGIN_MAX_FAILURES = 8
_LOGIN_WINDOW_SECONDS = 15 * 60
_LOGIN_MAX_FAILURES_PER_ACCOUNT = 40   # from all addresses together: X-Forwarded-For can be forged per request
_login_failures: Dict[tuple, List[float]] = {}


def _login_key(req: LoginRequest, request: Request) -> tuple:
    return ((req.username or "").strip().lower(), client_ip(request))


def _recent_failures(key: tuple) -> List[float]:
    import time as _t
    cutoff = _t.time() - _LOGIN_WINDOW_SECONDS
    recent = [t for t in _login_failures.get(key, []) if t > cutoff]
    if recent:
        _login_failures[key] = recent
    else:
        _login_failures.pop(key, None)
    return recent


@router.post("/api/auth/login")
def login(req: LoginRequest, request: Request, session: Session = Depends(get_session)):
    import time as _t
    key = _login_key(req, request)
    if len(_recent_failures(key)) >= _LOGIN_MAX_FAILURES or \
            len(_recent_failures((key[0], "*"))) >= _LOGIN_MAX_FAILURES_PER_ACCOUNT:
        raise HTTPException(status_code=429, detail="Too many failed login attempts. Please wait 15 minutes and try again.")
    if len(_login_failures) > 50_000:          # keep memory bounded
        _login_failures.clear()
    user = find_user_by_username(session, req.username)
    if not user or user.is_guest or not user.password_hash:
        # Availability is already public via /check-username, so saying "no such account" leaks nothing new -
        # and it tells people the truth when the server's storage was reset instead of "wrong password".
        from models import storage_is_temporary
        msg = f"No account named '{(req.username or '').strip()}' exists on this server."
        msg += (" This server is in temporary-storage mode, so accounts are erased whenever it restarts - "
                "please sign up again." if storage_is_temporary() else " Please check the spelling or sign up.")
        raise HTTPException(status_code=401, detail=msg)
    if not verify_password(req.password, user):
        _login_failures.setdefault(key, []).append(_t.time())
        _login_failures.setdefault((key[0], "*"), []).append(_t.time())
        raise HTTPException(status_code=401, detail="Incorrect password for this username.")
    _login_failures.pop(key, None)
    if needs_rehash(user):
        user.password_hash = hash_password(req.password)  # silently upgrade legacy sha256 hashes
        user.salt = None
    user.last_login_at = get_utc_now()
    session.add(user)
    session.commit()
    session.refresh(user)
    return {"status": "SUCCESS", "message": "Login successful", "user": user_payload(user, create_token(user))}


@router.get("/api/auth/me")
def auth_me(user: User = Depends(get_current_user)):
    return {"status": "SUCCESS", "user": user_payload(user)}


@router.post("/api/auth/guest")
def create_guest(req: GuestSessionRequest, request: Request, session: Session = Depends(get_session)):
    _account_creation_allowed(_guest_per_ip, request)
    balance = min(max(float(req.initial_balance or 1000000.0), 10_000.0), 100_000_000.0)
    user = User(username=f"guest_{secrets.token_hex(4)}", is_guest=True, starting_balance=balance,
                balance=balance, last_login_at=get_utc_now())
    session.add(user)
    session.commit()
    session.refresh(user)
    _seed_watchlist(session, user)
    return {"status": "SUCCESS", "user": user_payload(user, create_token(user))}


@router.post("/api/auth/convert-guest")
def convert_guest(req: ConvertGuestRequest, user: User = Depends(get_current_user),
                  session: Session = Depends(get_session)):
    if not user.is_guest:
        raise HTTPException(status_code=400, detail="This account is already registered.")
    clean = validate_credentials(req.new_username, req.password)
    if find_user_by_username(session, clean):
        raise HTTPException(status_code=400, detail=f"Username '{clean}' is already taken.")
    user.username = clean
    user.password_hash = hash_password(req.password)
    user.salt = None
    user.is_guest = False
    user.token_version = (user.token_version or 0) + 1
    session.add(user)
    session.commit()
    session.refresh(user)
    return {"status": "SUCCESS", "message": "Guest account saved permanently.",
            "user": user_payload(user, create_token(user))}


@router.post("/api/auth/change-password")
def change_password(req: ChangePasswordRequest, user: User = Depends(get_current_user),
                    session: Session = Depends(get_session)):
    if not verify_password(req.current_password, user):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    validate_credentials(user.username, req.new_password)
    user.password_hash = hash_password(req.new_password)
    user.salt = None
    user.token_version = (user.token_version or 0) + 1  # signs out other devices
    session.add(user)
    session.commit()
    session.refresh(user)
    return {"status": "SUCCESS", "user": user_payload(user, create_token(user))}


@router.post("/api/auth/guest-cleanup")
def legacy_guest_cleanup():
    """Kept for old cached clients. Guests now expire server-side instead of on tab close."""
    return {"status": "SUCCESS"}


# ============================================================ portfolio & orders

@router.get("/api/user")
def get_user_profile(user: User = Depends(get_current_user)):
    return user_payload(user)


@router.get("/api/portfolio")
def get_portfolio(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    _touch(session, user)
    positions = session.exec(select(Position).where(Position.user_id == user.id, Position.quantity > 0)).all()
    live_prices: Dict[str, float] = {}
    prev_closes: Dict[str, float] = {}
    quotes = _quotes_for([p.symbol for p in positions])
    for pos in positions:
        try:
            q = quotes.get(pos.symbol) or {"price_unavailable": True}
            if not q.get("price_unavailable"):
                live_prices[pos.symbol] = q["ltp"]
                if q.get("prev_close"):
                    prev_closes[pos.symbol] = q["prev_close"]
        except Exception:
            pass
    summary = trading_engine.get_portfolio_summary(user_id=user.id, live_prices=live_prices, session=session,
                                                   prev_closes=prev_closes)
    summary["account_cycle"] = user.account_cycle or 1
    summary["capital"] = user.starting_balance  # starting cash + every paper-cash top-up
    return summary


@router.post("/api/orders")
def place_order(req: PlaceOrderRequest, user: User = Depends(get_current_user),
                session: Session = Depends(get_session)):
    idx = resolve_index(req.symbol)
    if idx:
        raise HTTPException(status_code=400, detail=NOT_TRADABLE_MSG.format(name=INDICES[idx]["name"]))
    quote = market_data.get_live_quote(req.symbol)
    if quote.get("price_unavailable") or quote.get("stale"):
        raise HTTPException(status_code=400, detail=f"Live price for {req.symbol.upper()} is unavailable right now "
                                                    f"(the data feed didn't respond, or the symbol may be delisted or "
                                                    f"renamed). Order not placed - please try again in a few seconds.")
    ltp = float(quote["ltp"])
    exec_price = req.price
    if exec_price is None or exec_price <= 0 or req.category == OrderCategory.MARKET:
        # Market orders always fill at the real live price, never a client-supplied number
        exec_price = ltp
    if req.category == OrderCategory.SL and req.sl_market:
        exec_price = req.trigger_price or ltp
    import market_clock
    was_open = market_clock.is_market_open()
    try:
        order = trading_engine.place_order(
            user_id=user.id, symbol=req.symbol, quantity=req.quantity, order_type=req.order_type,
            price=exec_price, product_type=req.product_type, category=req.category,
            trigger_price=req.trigger_price, target_price=req.target_price,
            # Never from the client: a "child" order skipped the cash/holdings checks, the market-hours (AMO) and
            # 15:20 MIS cutoffs, and could cancel another user's bracket legs through the OCO link
            parent_order_id=None, session=session, ltp=ltp,
            variety=req.variety, sl_market=req.sl_market,
        )
        if order.status == OrderStatus.COMPLETED:
            msg = f"Executed: {order.order_type.value} {order.quantity} {order.symbol} @ ₹{order.executed_price:,.2f}"
        elif order.variety == "AMO":
            nxt = market_clock.next_open()
            msg = ("Market is closed, so this was placed as an After-Market Order (AMO). " if not was_open and req.variety == "REGULAR"
                   else "AMO placed. ") + f"It executes at the next open ({nxt.strftime('%a %d %b, %H:%M')} IST)."
        elif order.variety == "GTT":
            msg = f"GTT active for 1 year: triggers at ₹{order.trigger_price:,.2f}, then places a limit order at ₹{order.price:,.2f}."
        elif order.category == OrderCategory.SL:
            msg = (f"Stop-loss {'(SL-M) ' if order.sl_market else ''}order open: triggers at ₹{order.trigger_price:,.2f}"
                   + ("" if order.sl_market else f", limit ₹{order.price:,.2f}") + ". Valid for today.")
        else:
            msg = f"Limit order open at ₹{order.price:,.2f} (market ₹{ltp:,.2f}). It fills when the price reaches your limit; valid for today."
        return {"status": "SUCCESS", "message": msg, "order": order}
    except OrderExecutionError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("Order placement failed")
        raise HTTPException(status_code=500, detail=f"Server error: {e}")


@router.patch("/api/orders/{order_id}")
def modify_order(order_id: int, req: ModifyOrderRequest, user: User = Depends(get_current_user),
                 session: Session = Depends(get_session)):
    """Modify an open order (quantity, limit price, trigger, type) like Kite's 'Modify'."""
    import market_clock
    order = session.get(Order, order_id)
    if not order or order.user_id != user.id:
        raise HTTPException(status_code=404, detail="Order not found")
    if order.status != OrderStatus.PENDING:
        raise HTTPException(status_code=400, detail="Only open (pending) orders can be modified.")
    q = market_data.get_live_quote(order.symbol)
    ltp = None if (q.get("price_unavailable") or q.get("stale")) else float(q["ltp"])
    lock_user(session, user.id)   # same row lock as order placement, so checks below can't race a fill
    old_value = (order.quantity or 0) * (order.price or 0)
    if req.quantity is not None:
        if req.quantity <= 0:
            raise HTTPException(status_code=400, detail="Quantity must be positive.")
        if order.order_type == OrderType.SELL and order.parent_order_id is None:
            held = sum(p.quantity for p in session.exec(select(Position).where(Position.user_id == user.id,
                                                                               Position.symbol == order.symbol)).all())
            others = 0 if order.variety == "GTT" else max(
                0, trading_engine.pending_sell_qty(session, user.id, order.symbol) - order.quantity)
            if req.quantity > held - others:
                raise HTTPException(status_code=400, detail=f"You hold {held} shares of {order.symbol}"
                                                            + (f" and {others} are in other pending sell orders." if others else "."))
        order.quantity = req.quantity
    if req.category is not None and not order.triggered:
        if req.category == OrderCategory.SL and order.variety != "REGULAR":
            raise HTTPException(status_code=400, detail="Only regular orders can be stop-loss orders.")
        if req.category == OrderCategory.SL and not (req.trigger_price or order.trigger_price):
            raise HTTPException(status_code=400, detail="A stop-loss order needs a trigger price.")
        order.category = req.category
    if req.sl_market is not None:
        order.sl_market = req.sl_market
    if req.price is not None:
        if req.price <= 0:
            raise HTTPException(status_code=400, detail="Price must be positive.")
        order.price = round(req.price, 2)
    if req.trigger_price is not None:
        if order.category == OrderCategory.SL and not order.triggered and ltp is not None:
            if order.order_type == OrderType.SELL and req.trigger_price >= ltp:
                raise HTTPException(status_code=400, detail=f"Sell stop-loss trigger must be below ₹{ltp:,.2f}.")
            if order.order_type == OrderType.BUY and req.trigger_price <= ltp:
                raise HTTPException(status_code=400, detail=f"Buy stop-loss trigger must be above ₹{ltp:,.2f}.")
        order.trigger_price = round(req.trigger_price, 2)
        if order.variety == "GTT" and (order.tag or "").startswith("gtt") and ltp is not None:
            order.tag = "gtt-up" if order.trigger_price > ltp else "gtt-down"
    if order.category == OrderCategory.MARKET and order.variety == "REGULAR":
        raise HTTPException(status_code=400, detail="An open order can't be changed to MARKET here - cancel it and place a market order.")
    if order.category == OrderCategory.SL and not order.triggered and not order.sl_market and order.trigger_price:
        if order.order_type == OrderType.SELL and order.price > order.trigger_price:
            raise HTTPException(status_code=400, detail="For a sell SL order the limit price must be at or below the trigger.")
        if order.order_type == OrderType.BUY and order.price < order.trigger_price:
            raise HTTPException(status_code=400, detail="For a buy SL order the limit price must be at or above the trigger.")
    # A bigger or pricier pending buy blocks more cash: the same free-cash check as a new order
    if order.order_type == OrderType.BUY and order.parent_order_id is None and order.variety != "GTT" \
            and (order.quantity or 0) * (order.price or 0) > old_value:
        session.flush()
        blocked = trading_engine.blocked_margin(session, user.id)
        if blocked > (user.balance or 0) + 0.01:
            session.rollback()
            raise HTTPException(status_code=400, detail=f"Insufficient funds for the modified order: ₹{blocked:,.2f} "
                                                        f"would be blocked, cash is ₹{user.balance or 0:,.2f}.")
    order.updated_at = get_utc_now()
    session.add(order)
    session.commit()
    filled = False
    if ltp is not None and market_clock.is_market_open() and order.variety != "AMO":
        filled = trading_engine.process_order(session, order, ltp)   # a modified limit may now be marketable
    session.refresh(order)
    return {"status": "SUCCESS", "message": "Order modified" + (" and executed" if filled else ""), "order": order}


@router.get("/api/holdings")
def get_holdings(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    """Delivery holdings (settled T+1) with today's change; T1 shares bought today are flagged."""
    summary = get_portfolio(user, session)
    rows = [p for p in summary["positions"] if p["product_type"] == "CNC"]
    return {"holdings": rows, "invested": round(sum(r["invested_value"] for r in rows), 2),
            "current": round(sum(r["current_value"] for r in rows), 2),
            "day_change": round(sum(r["day_change"] or 0 for r in rows), 2)}


@router.post("/api/orders/{order_id}/cancel")
def cancel_order(order_id: int, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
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


@router.get("/api/orders")
def get_orders(limit: int = Query(300, ge=1, le=2000), user: User = Depends(get_current_user),
               session: Session = Depends(get_session)):
    return session.exec(select(Order).where(Order.user_id == user.id)
                        .order_by(Order.timestamp.desc()).limit(limit)).all()


@router.get("/api/trades")
def get_trades(scope: str = Query("all", description="all = lifetime history, current = since last reset"),
               limit: int = Query(2000, ge=1, le=10000), user: User = Depends(get_current_user),
               session: Session = Depends(get_session)):
    q = select(Trade).where(Trade.user_id == user.id)
    if scope == "current":
        q = q.where(Trade.account_cycle == (user.account_cycle or 1))
    trades = session.exec(q.order_by(Trade.timestamp.desc()).limit(limit)).all()
    journals: Dict[int, TradeJournal] = {}
    ids = [t.id for t in trades]
    if ids:
        for j in session.exec(select(TradeJournal).where(TradeJournal.trade_id.in_(ids))).all():
            journals[j.trade_id] = j
    out = []
    for t in trades:
        d = t.model_dump()
        j = journals.get(t.id)
        d["journal"] = j.model_dump() if j else None
        d["has_journal"] = j is not None
        d["is_current_cycle"] = (t.account_cycle or 1) == (user.account_cycle or 1)
        out.append(d)
    return out


class ChargesRequest(BaseModel):
    action: str
    quantity: int
    price: float
    product_type: str = "MIS"


@router.post("/api/charges/estimate")
def estimate_charges(req: ChargesRequest):
    """Zerodha-style equity charges for one order (used by bar replay and the order ticket)."""
    from taxes import calculate_indian_charges
    if req.quantity <= 0 or req.price <= 0 or req.action.upper() not in ("BUY", "SELL") or req.product_type.upper() not in ("CNC", "MIS"):
        raise HTTPException(status_code=400, detail="action BUY/SELL, product CNC/MIS, positive quantity and price")
    c = calculate_indian_charges(req.action.upper(), req.quantity, req.price, req.product_type.upper(),
                                 include_dp=req.action.upper() == "SELL" and req.product_type.upper() == "CNC")
    return {k: round(getattr(c, k), 2) for k in ("turnover", "brokerage", "stt", "exchange_charges", "sebi_charges",
                                                  "stamp_duty", "gst", "dp_charges", "total_charges", "net_amount")}


_LEADERBOARD = {"at": 0.0, "rows": []}


def _compute_leaderboard(session: Session) -> List[Dict]:
    """Registered traders ranked by return on their own capital (cash + holdings at live prices)."""
    users = session.exec(select(User).where(User.is_guest == False)).all()  # noqa: E712
    rows, symbols = [], set()
    holdings: Dict[int, List[Position]] = {}
    for u in users:
        n = len(session.exec(select(Trade.id).where(Trade.user_id == u.id, Trade.account_cycle == (u.account_cycle or 1))).all())
        if n == 0:
            continue
        pos = session.exec(select(Position).where(Position.user_id == u.id, Position.quantity > 0)).all()
        holdings[u.id] = pos
        symbols.update(p.symbol for p in pos)
        rows.append({"user": u, "trades": n})
    prices = {}
    quotes = _quotes_for(list(symbols))
    for sym in symbols:
        try:
            q = quotes.get(sym) or {"price_unavailable": True}
            if not q.get("price_unavailable"):
                prices[sym] = q["ltp"]
        except Exception:
            pass
    out = []
    for r in rows:
        u = r["user"]
        value = u.balance + sum(p.quantity * prices.get(p.symbol, p.avg_price) for p in holdings[u.id])
        capital = u.starting_balance or 1.0
        out.append({"username": u.username, "return_pct": round((value / capital - 1) * 100, 2),
                    "pnl": round(value - capital, 2), "trades": r["trades"]})
    out.sort(key=lambda x: -x["return_pct"])
    for i, r in enumerate(out):
        r["rank"] = i + 1
    return out


@router.get("/api/leaderboard")
def leaderboard(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    """Top registered paper traders this account cycle. Cached for 5 minutes."""
    import time as _t
    if _t.time() - _LEADERBOARD["at"] > 300:
        _LEADERBOARD["rows"] = _compute_leaderboard(session)
        _LEADERBOARD["at"] = _t.time()
    rows = _LEADERBOARD["rows"]
    me = next((r for r in rows if r["username"] == user.username), None)
    return {"top": rows[:20], "me": me, "participants": len(rows),
            "note": "Registered accounts with at least one trade since their last reset. Return = account value vs capital put in.",
            "updated_at": _LEADERBOARD["at"]}


@router.get("/api/portfolio/analytics")
def portfolio_analytics(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    """XIRR, time-weighted return vs NIFTY 50, drawdown, volatility, beta and sector split for this account cycle."""
    import analytics
    import fno
    summary = get_portfolio(user, session)
    try:
        fno_pos = fno.positions(session, user.id)
    except Exception:
        fno_pos = None
    return analytics.portfolio_analytics(session, user, summary, fno_pos)


@router.post("/api/portfolio/reset")
def reset_portfolio(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    trading_engine.reset_account(user_id=user.id, initial_balance=user.starting_balance or 1000000.0, session=session)
    session.refresh(user)
    session.add(CashLedger(user_id=user.id, kind="RESET", amount=0.0, balance_after=user.balance,
                           note="Account reset: positions closed, cash restored to capital"))
    session.commit()
    return {"status": "SUCCESS", "message": "Account reset. Your past trades and journal entries are kept in history."}


MAX_DEPOSIT = 10_000_000.0        # ₹1 crore per top-up
MAX_TOTAL_CASH = 1_000_000_000.0  # ₹100 crore cash ceiling


class AddFundsRequest(BaseModel):
    amount: float
    note: Optional[str] = None


@router.post("/api/portfolio/add-funds")
def add_funds(req: AddFundsRequest, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    """Tops up virtual cash. Trades, positions, orders and journal are untouched; the deposit is added to the
    account's capital too, so P&L and returns stay honest (a deposit is never counted as profit)."""
    amount = round(float(req.amount or 0), 2)
    user = lock_user(session, user.id) or user   # row lock so a concurrent fill can't overwrite the top-up
    if amount < 1000:
        raise HTTPException(status_code=400, detail="Minimum top-up is ₹1,000.")
    if amount > MAX_DEPOSIT:
        raise HTTPException(status_code=400, detail="Maximum top-up is ₹1,00,00,000 (1 crore) at a time.")
    if (user.balance or 0) + amount > MAX_TOTAL_CASH:
        raise HTTPException(status_code=400, detail="Cash balance can't exceed ₹100 crore.")
    user.balance = round((user.balance or 0) + amount, 2)
    user.starting_balance = round((user.starting_balance or 0) + amount, 2)
    session.add(user)
    session.add(CashLedger(user_id=user.id, kind="DEPOSIT", amount=amount, balance_after=user.balance,
                           note=(req.note or "Paper cash top-up")[:200]))
    session.commit()
    session.refresh(user)
    return {"status": "SUCCESS", "message": f"Added ₹{amount:,.0f} paper cash.",
            "cash_balance": user.balance, "capital": user.starting_balance}


@router.get("/api/portfolio/ledger")
def cash_ledger(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    rows = session.exec(select(CashLedger).where(CashLedger.user_id == user.id)
                        .order_by(CashLedger.created_at.desc()).limit(200)).all()
    deposits = sum(r.amount for r in rows if r.kind == "DEPOSIT")
    return {"capital": user.starting_balance, "total_deposits": round(deposits, 2),
            "entries": [{"kind": r.kind, "amount": r.amount, "balance_after": r.balance_after, "note": r.note,
                         "created_at": r.created_at.isoformat()} for r in rows]}


# ============================================================ trading journal

@router.get("/api/journal/{trade_id}")
def get_journal(trade_id: int, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    trade = session.get(Trade, trade_id)
    if not trade or trade.user_id != user.id:
        raise HTTPException(status_code=404, detail="Trade not found")
    j = session.exec(select(TradeJournal).where(TradeJournal.trade_id == trade_id)).first()
    return {"trade": trade, "journal": j}


@router.put("/api/journal/{trade_id}")
def upsert_journal(trade_id: int, req: JournalUpsertRequest, user: User = Depends(get_current_user),
                   session: Session = Depends(get_session)):
    trade = session.get(Trade, trade_id)
    if not trade or trade.user_id != user.id:
        raise HTTPException(status_code=404, detail="Trade not found")
    data = req.model_dump()
    data["rating"] = max(0, min(5, int(data.get("rating") or 0)))
    for k in ("setup", "emotion", "tags"):
        data[k] = (data[k] or "").strip()[:200]
    for k in ("thesis", "mistakes", "lessons", "notes"):
        data[k] = (data[k] or "").strip()[:5000]
    j = session.exec(select(TradeJournal).where(TradeJournal.trade_id == trade_id)).first()
    if j is None:
        j = TradeJournal(trade_id=trade_id, user_id=user.id, **data)
    else:
        for k, v in data.items():
            setattr(j, k, v)
        j.updated_at = get_utc_now()
    session.add(j)
    session.commit()
    session.refresh(j)
    return {"status": "SUCCESS", "journal": j}


@router.delete("/api/journal/{trade_id}")
def delete_journal(trade_id: int, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    j = session.exec(select(TradeJournal).where(TradeJournal.trade_id == trade_id,
                                                TradeJournal.user_id == user.id)).first()
    if j:
        session.delete(j)
        session.commit()
    return {"status": "SUCCESS"}


@router.get("/api/journal-stats")
def journal_stats(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    """What actually makes money: realized P&L grouped by setup, emotion and plan adherence."""
    rows = session.exec(select(Trade, TradeJournal).join(TradeJournal, TradeJournal.trade_id == Trade.id)
                        .where(Trade.user_id == user.id)).all()
    closed = session.exec(select(Trade).where(Trade.user_id == user.id, Trade.realized_pnl != 0)).all()

    def bucket(key_fn):
        out: Dict[str, Dict[str, Any]] = {}
        for t, j in rows:
            if not t.realized_pnl:
                continue  # only closing legs carry P&L
            key = key_fn(j) or "Unlabelled"
            b = out.setdefault(key, {"trades": 0, "wins": 0, "pnl": 0.0})
            b["trades"] += 1
            b["pnl"] = round(b["pnl"] + t.realized_pnl, 2)
            b["wins"] += 1 if t.realized_pnl > 0 else 0
        for b in out.values():
            b["win_rate"] = round(100 * b["wins"] / b["trades"], 1) if b["trades"] else 0
        return out

    wins = [t.realized_pnl for t in closed if t.realized_pnl > 0]
    losses = [t.realized_pnl for t in closed if t.realized_pnl < 0]
    total = session.exec(select(func.count()).select_from(Trade).where(Trade.user_id == user.id)).one()
    return {
        "total_trades": total,
        "journaled_trades": len(rows),
        "closed_trades": len(closed),
        "net_realized_pnl": round(sum(t.realized_pnl for t in closed), 2),
        "win_rate": round(100 * len(wins) / len(closed), 1) if closed else 0,
        "avg_win": round(sum(wins) / len(wins), 2) if wins else 0,
        "avg_loss": round(sum(losses) / len(losses), 2) if losses else 0,
        "profit_factor": round(sum(wins) / abs(sum(losses)), 2) if losses else None,
        "by_setup": bucket(lambda j: j.setup),
        "by_emotion": bucket(lambda j: j.emotion),
        "by_plan": bucket(lambda j: None if j.followed_plan is None else ("Followed plan" if j.followed_plan else "Broke plan")),
    }


# ============================================================ watchlist

@router.get("/api/watchlist")
def get_watchlist(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    items = session.exec(select(WatchlistItem).where(WatchlistItem.user_id == user.id)).all()
    enriched = []
    quotes = _quotes_for([it.symbol for it in items])
    for it in items:
        quote = quotes.get(it.symbol) or {}
        enriched.append({
            "id": it.id, "symbol": it.symbol, "name": it.name or it.symbol, "exchange": it.exchange,
            "ltp": quote.get("ltp"), "change": quote.get("change"), "change_percent": quote.get("change_percent"),
            "high": quote.get("high"), "low": quote.get("low"), "open": quote.get("open"),
            "volume": quote.get("volume"), "is_simulated": quote.get("is_simulated", False),
            "price_unavailable": bool(quote.get("price_unavailable")),
            "is_index": is_index(it.symbol), "tradable": not is_index(it.symbol),
        })
    return enriched


@router.post("/api/watchlist")
def add_watchlist_item(req: AddWatchlistRequest, user: User = Depends(get_current_user),
                       session: Session = Depends(get_session)):
    idx = resolve_index(req.symbol)
    sym = idx or req.symbol.upper().strip()
    if not idx and not market_data.is_valid_nse_symbol(sym):
        raise HTTPException(status_code=400, detail=f"Symbol '{sym}' is not an NSE-listed equity or Indian index.")
    existing = session.exec(select(WatchlistItem).where(WatchlistItem.user_id == user.id,
                                                        WatchlistItem.symbol == sym)).first()
    if existing:
        return {"status": "EXISTS", "item": existing}
    count = session.exec(select(func.count()).select_from(WatchlistItem).where(WatchlistItem.user_id == user.id)).one()
    if count >= 200:
        raise HTTPException(status_code=400, detail="Your watchlist is full (200 symbols). Remove some first.")
    item = WatchlistItem(symbol=sym, name=(INDICES[idx]["name"] if idx else req.name or sym),
                         exchange=(INDICES[idx]["exchange"] if idx else "NSE"), user_id=user.id)
    session.add(item)
    session.commit()
    session.refresh(item)
    return {"status": "SUCCESS", "item": item}


@router.delete("/api/watchlist/{item_id}")
def delete_watchlist_item(item_id: int, user: User = Depends(get_current_user),
                          session: Session = Depends(get_session)):
    item = session.get(WatchlistItem, item_id)
    if not item or item.user_id != user.id:
        raise HTTPException(status_code=404, detail="Watchlist item not found")
    session.delete(item)
    session.commit()
    return {"status": "SUCCESS", "deleted_id": item_id}
