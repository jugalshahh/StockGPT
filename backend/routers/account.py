"""
Account routes: authentication, portfolio, orders, lifetime trade history, trading journal and watchlist.
Every route identifies the caller from the Bearer token (never from a username parameter).
"""
import logging
import secrets
from datetime import timedelta, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlmodel import Session, select

from auth import (
    create_token, decode_token, find_user_by_username, get_current_user, get_session,
    hash_password, needs_rehash, user_payload, validate_credentials, verify_password,
)
from engine import OrderExecutionError, PaperTradingEngine
from indices import INDICES, NOT_TRADABLE_MSG, is_index, resolve_index
from market_data import market_data
from models import (
    CashLedger, Order, OrderCategory, OrderProduct, OrderStatus, OrderType, Position, SavedStrategy, Trade,
    TradeJournal, User, WatchlistItem, engine, get_utc_now,
)

logger = logging.getLogger("stockgpt.account")
router = APIRouter()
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
    quantity: int
    order_type: OrderType
    price: Optional[float] = None
    product_type: OrderProduct = OrderProduct.CNC
    category: OrderCategory = OrderCategory.MARKET
    trigger_price: Optional[float] = None
    target_price: Optional[float] = None
    parent_order_id: Optional[int] = None


class AddWatchlistRequest(BaseModel):
    symbol: str
    name: str = ""
    exchange: str = "NSE"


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


def _purge_user(session: Session, user: User):
    from models import AlertEvent, StrategyAlert
    for model in (AlertEvent, StrategyAlert):
        for row in session.exec(select(model).where(model.user_id == user.id)).all():
            session.delete(row)
        session.flush()
    for model in (TradeJournal, Trade):
        for row in session.exec(select(model).where(model.user_id == user.id)).all():
            session.delete(row)
    session.flush()
    # Bracket legs reference their parent order: delete children before parents (strict FKs on Postgres)
    orders = session.exec(select(Order).where(Order.user_id == user.id)).all()
    for o in sorted(orders, key=lambda o: o.parent_order_id is None):
        session.delete(o)
        session.flush()
    for model in (Position, WatchlistItem, SavedStrategy, CashLedger):
        for row in session.exec(select(model).where(model.user_id == user.id)).all():
            session.delete(row)
    session.flush()
    session.delete(user)


def cleanup_stale_guests(max_age_hours: int = 48) -> int:
    """Deletes guest accounts inactive for more than max_age_hours. Registered users are never touched."""
    cutoff = get_utc_now() - timedelta(hours=max_age_hours)
    removed = 0
    with Session(engine) as session:
        for g in session.exec(select(User).where(User.is_guest == True)).all():  # noqa: E712
            seen = g.last_login_at or g.created_at
            if seen is not None and seen.tzinfo is None:
                seen = seen.replace(tzinfo=timezone.utc)
            if seen is not None and seen < cutoff:
                _purge_user(session, g)
                removed += 1
        session.commit()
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


@router.post("/api/auth/signup")
def signup(req: SignUpRequest, session: Session = Depends(get_session)):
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

    balance = min(max(float(req.initial_balance or 1000000.0), 10_000.0), 100_000_000.0)
    user = User(username=clean, password_hash=hash_password(req.password), salt=None, is_guest=False,
                starting_balance=balance, balance=balance, last_login_at=get_utc_now())
    session.add(user)
    session.commit()
    session.refresh(user)
    _seed_watchlist(session, user)
    return {"status": "SUCCESS", "message": "User registered successfully", "user": user_payload(user, create_token(user))}


@router.post("/api/auth/login")
def login(req: LoginRequest, session: Session = Depends(get_session)):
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
        raise HTTPException(status_code=401, detail="Incorrect password for this username.")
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
def create_guest(req: GuestSessionRequest, session: Session = Depends(get_session)):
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
    for pos in positions:
        try:
            q = market_data.get_live_quote(pos.symbol)
            if not q.get("price_unavailable"):
                live_prices[pos.symbol] = q["ltp"]
        except Exception:
            pass
    summary = trading_engine.get_portfolio_summary(user_id=user.id, live_prices=live_prices, session=session)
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
    if quote.get("price_unavailable"):
        raise HTTPException(status_code=400, detail=f"Live price for {req.symbol.upper()} is unavailable right now "
                                                    f"(the symbol may be delisted or renamed). Order not placed.")
    exec_price = req.price
    if exec_price is None or exec_price <= 0 or req.category == OrderCategory.MARKET:
        # Market orders always fill at the real live price, never a client-supplied number
        exec_price = quote["ltp"]
    try:
        order = trading_engine.place_order(
            user_id=user.id, symbol=req.symbol, quantity=req.quantity, order_type=req.order_type,
            price=exec_price, product_type=req.product_type, category=req.category,
            trigger_price=req.trigger_price, target_price=req.target_price,
            parent_order_id=req.parent_order_id, session=session,
        )
        return {"status": "SUCCESS", "message": "Order executed successfully", "order": order}
    except OrderExecutionError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("Order placement failed")
        raise HTTPException(status_code=500, detail=f"Server error: {e}")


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
    for it in items:
        try:
            quote = market_data.get_live_quote(it.symbol)
        except Exception:
            quote = {}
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
    item = WatchlistItem(symbol=sym, name=(INDICES[idx]["name"] if idx else req.name or sym),
                         exchange=(INDICES[idx]["exchange"] if idx else req.exchange), user_id=user.id)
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
