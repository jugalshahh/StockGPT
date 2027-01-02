"""Price alerts and Telegram notification settings."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, select

import notify
import price_alerts
from auth import get_current_user, get_session, get_current_user_id
from models import PriceAlert, TelegramLink, User

router = APIRouter()
MAX_ALERTS = 100


class PriceAlertIn(BaseModel):
    symbol: str
    condition: str = "crossing_up"
    value: float = Field(gt=0)
    note: str = ""
    repeat: bool = False


def _out(a: PriceAlert):
    return {**a.model_dump(), "description": price_alerts.describe(a)}


@router.get("/api/price-alerts")
def list_price_alerts(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    rows = session.exec(select(PriceAlert).where(PriceAlert.user_id == user.id).order_by(PriceAlert.created_at.desc())).all()
    return {"alerts": [_out(a) for a in rows], "conditions": price_alerts.CONDITIONS}


@router.post("/api/price-alerts")
def create_price_alert(req: PriceAlertIn, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    from market_data import market_data
    from indices import is_index
    sym = req.symbol.upper().replace(".NS", "").strip()
    if req.condition not in price_alerts.CONDITIONS:
        raise HTTPException(status_code=400, detail="Unknown condition")
    if not (is_index(sym) or market_data.is_valid_nse_symbol(sym)):
        raise HTTPException(status_code=400, detail=f"{sym} is not a valid NSE symbol")
    if req.condition.startswith("change") and req.value > 50:
        raise HTTPException(status_code=400, detail="Day change alerts take a percentage up to 50")
    n = len(session.exec(select(PriceAlert.id).where(PriceAlert.user_id == user.id, PriceAlert.active == True)).all())  # noqa: E712
    if n >= MAX_ALERTS:
        raise HTTPException(status_code=400, detail=f"Up to {MAX_ALERTS} active price alerts")
    last = None
    try:
        q = market_data.get_live_quote(sym)
        last = None if q.get("price_unavailable") else q.get("ltp")
    except Exception:
        pass
    a = PriceAlert(user_id=user.id, symbol=sym, condition=req.condition, value=round(req.value, 2),
                   note=req.note.strip()[:140], repeat=req.repeat and req.condition.startswith("crossing"), last_price=last)
    session.add(a)
    session.commit()
    session.refresh(a)
    warn = None
    if last is not None and price_alerts.check(a.condition, a.value, None, last, None) and a.condition in ("above", "below"):
        warn = f"{sym} is already at ₹{last:,.2f}, so this fires on the next check."
    return {"status": "SUCCESS", "alert": _out(a), "message": f"Alert set: {price_alerts.describe(a)}", "warning": warn}


@router.patch("/api/price-alerts/{alert_id}")
def toggle_price_alert(alert_id: int, active: bool, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    a = session.get(PriceAlert, alert_id)
    if not a or a.user_id != user.id:
        raise HTTPException(status_code=404, detail="Alert not found")
    a.active = active
    if active:
        a.last_price = None                     # re-arm: crossing needs a fresh observation first
    session.add(a)
    session.commit()
    return {"status": "SUCCESS", "alert": _out(a)}


@router.delete("/api/price-alerts/{alert_id}")
def delete_price_alert(alert_id: int, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    a = session.get(PriceAlert, alert_id)
    if not a or a.user_id != user.id:
        raise HTTPException(status_code=404, detail="Alert not found")
    session.delete(a)
    session.commit()
    return {"status": "SUCCESS"}


# ------------------------------------------------------------------ Telegram

@router.get("/api/notify/telegram")
def telegram_status(user_id: int = Depends(get_current_user_id)):
    """Polled every few seconds while the Telegram panel waits for the user to link: answered from memory until a
    link row changes."""
    import db_activity
    from models import engine

    def load():
        with Session(engine) as session:
            link = session.exec(select(TelegramLink).where(TelegramLink.user_id == user_id)).first()
            return {"linked": bool(link and link.chat_id), "tg_username": link.tg_username if link and link.chat_id else "",
                    "notify_orders": link.notify_orders if link else True}

    status = db_activity.cached(("telegram_status", user_id), [TelegramLink], load)
    return {"enabled": notify.enabled(), "bot": notify.bot_username(), **status}


@router.post("/api/notify/telegram/link")
def telegram_link(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    if not notify.enabled():
        raise HTTPException(status_code=400, detail="Telegram isn't configured on this server (TELEGRAM_BOT_TOKEN).")
    bot = notify.bot_username()
    if not bot:
        raise HTTPException(status_code=502, detail="Couldn't reach Telegram. Try again in a minute.")
    code = notify.new_link_code(session, user.id)
    return {"url": f"https://t.me/{bot}?start={code}", "bot": bot, "expires_in_minutes": 15}


class TelegramPrefs(BaseModel):
    notify_orders: Optional[bool] = None


@router.patch("/api/notify/telegram")
def telegram_prefs(req: TelegramPrefs, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    link = session.exec(select(TelegramLink).where(TelegramLink.user_id == user.id)).first() or TelegramLink(user_id=user.id)
    if req.notify_orders is not None:
        link.notify_orders = req.notify_orders
    session.add(link)
    session.commit()
    return {"status": "SUCCESS"}


@router.delete("/api/notify/telegram")
def telegram_unlink(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    link = session.exec(select(TelegramLink).where(TelegramLink.user_id == user.id)).first()
    if link:
        link.chat_id = None
        session.add(link)
        session.commit()
    return {"status": "SUCCESS"}


@router.post("/api/notify/telegram/test")
def telegram_test(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    link = session.exec(select(TelegramLink).where(TelegramLink.user_id == user.id)).first()
    if not link or not link.chat_id:
        raise HTTPException(status_code=400, detail="Connect Telegram first")
    if not notify.send_telegram(link.chat_id, f"✅ Test from StockGPT: alerts for '{user.username}' will arrive here."):
        raise HTTPException(status_code=502, detail="Telegram didn't accept the message")
    return {"status": "SUCCESS", "message": "Test message sent"}
