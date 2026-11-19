"""
Simple price alerts (TradingView-style conditions), evaluated by the broker clock every ~3 s in market hours.

  crossing_up    previous price < level <= current price   (needs one earlier observation)
  crossing_down  previous price > level >= current price
  above / below  current price >= level / <= level          (fires immediately if already true)
  change_up      day change % >= value   (vs previous close)
  change_down    day change % <= -value

One-shot by default; `repeat` keeps a crossing alert armed so it fires on every new crossing.
A fired alert becomes an AlertEvent (same bell, toasts and browser notifications as strategy alerts) and a
Telegram message when the user has linked a chat.
"""
from datetime import datetime, timezone
from typing import Dict, List, Optional

from sqlmodel import Session, select

CONDITIONS = {
    "crossing_up": "crosses above",
    "crossing_down": "crosses below",
    "above": "is at or above",
    "below": "is at or below",
    "change_up": "is up by at least",
    "change_down": "is down by at least",
}


def check(condition: str, value: float, prev: Optional[float], ltp: float, change_pct: Optional[float]) -> bool:
    if condition == "crossing_up":
        return prev is not None and prev < value <= ltp
    if condition == "crossing_down":
        return prev is not None and prev > value >= ltp
    if condition == "above":
        return ltp >= value
    if condition == "below":
        return ltp <= value
    if condition == "change_up":
        return change_pct is not None and change_pct >= value
    if condition == "change_down":
        return change_pct is not None and change_pct <= -abs(value)
    return False


def describe(a) -> str:
    unit = "%" if a.condition.startswith("change") else ""
    lvl = f"{a.value:g}{unit}" if unit else f"₹{a.value:,.2f}"
    return f"{a.symbol} {CONDITIONS.get(a.condition, a.condition)} {lvl}"


def evaluate(session: Session, quotes: Dict[str, Dict], now: Optional[datetime] = None) -> List[int]:
    """Check every active alert whose symbol has a quote. Returns the ids of alerts that fired."""
    from models import AlertEvent, IS_SQLITE, PriceAlert
    import notify
    now = now or datetime.now(timezone.utc)
    alerts = session.exec(select(PriceAlert).where(PriceAlert.active == True)).all()  # noqa: E712
    fired = []
    for a in alerts:
        q = quotes.get(a.symbol) or {}
        if q.get("price_unavailable") or q.get("ltp") is None:
            continue
        ltp = float(q["ltp"])
        hit = check(a.condition, a.value, a.last_price, ltp, q.get("change_percent"))
        a.last_price = ltp
        if hit:
            a.trigger_count = (a.trigger_count or 0) + 1
            a.triggered_at = now
            a.triggered_price = ltp
            if not (a.repeat and a.condition.startswith("crossing")):
                a.active = False
            up = a.condition in ("crossing_up", "above", "change_up")
            msg = f"Price alert: {describe(a)} - now ₹{ltp:,.2f}" + (f" ({q['change_percent']:+.2f}% today)" if q.get("change_percent") is not None else "")
            if a.note:
                msg += f" - {a.note}"
            session.add(AlertEvent(alert_id=0 if IS_SQLITE else None, price_alert_id=a.id, user_id=a.user_id,
                                   symbol=a.symbol, interval="price", action="CROSS_UP" if up else "CROSS_DOWN",
                                   price=ltp, reason=describe(a), bar_time=int(now.timestamp()), message=msg))
            notify.notify_user(a.user_id, "🔔 " + msg)
            fired.append(a.id)
        session.add(a)
    session.commit()
    return fired


def active_symbols(session: Session) -> List[str]:
    from models import PriceAlert
    return sorted({a.symbol for a in session.exec(select(PriceAlert).where(PriceAlert.active == True)).all()})  # noqa: E712
