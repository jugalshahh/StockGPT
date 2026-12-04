"""F&O (options) API: option chain with Greeks, orders, positions, exits and strategy payoff."""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlmodel import Session, select

import fno
from auth import get_current_user, get_session
from models import FnoPosition, FnoTrade, User

router = APIRouter()


class FnoOrder(BaseModel):
    underlying: str
    expiry: str
    strike: float
    opt_type: str
    side: str
    lots: int = Field(default=1, ge=1, le=500)


class Leg(BaseModel):
    underlying: str
    expiry: str
    strike: float = Field(..., gt=0)
    type: str
    side: str
    lots: int = Field(default=1, ge=1, le=500)
    price: Optional[float] = Field(None, ge=0)


class PayoffRequest(BaseModel):
    legs: List[Leg] = Field(..., max_length=12)


def _err(e: Exception):
    raise HTTPException(status_code=400, detail=str(e))


@router.get("/api/fno/underlyings")
def underlyings():
    return {"indices": [{"symbol": k, "lot_size": v[1], "step": v[2], "weekly": v[3]} for k, v in fno.INDEX_SPECS.items()],
            "stocks": fno.FNO_STOCKS}


@router.get("/api/fno/chain")
def option_chain(underlying: str = Query("NIFTY"), expiry: Optional[str] = None, width: int = Query(15, ge=5, le=40)):
    try:
        return fno.chain(underlying, expiry, width)
    except fno.FnoError as e:
        _err(e)


@router.post("/api/fno/orders")
def fno_order(req: FnoOrder, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    try:
        r = fno.place(session, user, req.underlying, req.expiry, req.strike, req.opt_type, req.side, req.lots)
    except fno.FnoError as e:
        _err(e)
    name = fno.contract_name(req.underlying.upper(), req.expiry, req.strike, req.opt_type.upper())
    return {"status": "SUCCESS",
            "message": f"{req.side.upper()} {req.lots} lot(s) {name} @ ₹{r['price']:,.2f} (charges ₹{r['charges']['total']:,.2f}"
                       + (f", margin blocked ₹{r['margin']:,.0f}" if r["margin"] else "") + ")",
            "price": r["price"], "charges": r["charges"], "margin": r["margin"]}


@router.get("/api/fno/positions")
def fno_positions(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    fno.settle_expired(session, user.id)
    return fno.positions(session, user.id)


@router.post("/api/fno/positions/{pos_id}/exit")
def fno_exit(pos_id: int, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    p = session.get(FnoPosition, pos_id)
    if not p or p.user_id != user.id or p.quantity == 0:
        raise HTTPException(status_code=404, detail="Open position not found")
    lots = int(abs(p.quantity) / p.lot_size)
    try:
        r = fno.place(session, user, p.underlying, p.expiry, p.strike, p.opt_type, "SELL" if p.quantity > 0 else "BUY", lots)
    except fno.FnoError as e:
        _err(e)
    return {"status": "SUCCESS", "message": f"Exited {fno.contract_name(p.underlying, p.expiry, p.strike, p.opt_type)} @ ₹{r['price']:,.2f}"}


@router.post("/api/fno/payoff")
def strategy_payoff(req: PayoffRequest):
    try:
        return fno.payoff([l.model_dump() for l in req.legs])
    except fno.FnoError as e:
        _err(e)


@router.get("/api/fno/trades")
def fno_trades(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    rows = session.exec(select(FnoTrade).where(FnoTrade.user_id == user.id).order_by(FnoTrade.timestamp.desc()).limit(300)).all()
    return [{**r.model_dump(), "contract": fno.contract_name(r.underlying, r.expiry, r.strike, r.opt_type)} for r in rows]
