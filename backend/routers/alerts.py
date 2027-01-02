"""Strategy alerts API: create / list / toggle / delete alerts, preview signals, and the notification feed."""
import json
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from auth import get_current_user, get_current_user_id, get_session
import db_activity
from models import AlertEvent, StrategyAlert, User

router = APIRouter()


class AlertConfig(BaseModel):
    name: str = Field(default="", max_length=80)
    symbol: str
    interval: str = "15m"
    mode: str = "preset"
    preset: Optional[str] = None
    entry_rule: str = ""
    exit_rule: str = ""
    short_entry_rule: str = ""
    short_exit_rule: str = ""
    code: str = Field(default="", max_length=20000)
    settings: Dict[str, Any] = Field(default_factory=dict)
    action: str = "notify"           # notify | paper
    quantity: int = Field(default=1, ge=1, le=100000)
    product_type: str = "MIS"
    webhook_url: str = ""
    webhook_secret: str = Field(default="", max_length=120)


class AlertPatch(BaseModel):
    active: Optional[bool] = None
    name: Optional[str] = None
    action: Optional[str] = None
    quantity: Optional[int] = Field(default=None, ge=1, le=100000)
    webhook_url: Optional[str] = None


def _to_model(cfg: AlertConfig, user_id: int) -> StrategyAlert:
    from alerts import ALERT_INTERVALS
    from indices import resolve_index
    from market_data import market_data
    if cfg.interval not in ALERT_INTERVALS:
        raise HTTPException(status_code=400, detail=f"Timeframe must be one of {', '.join(ALERT_INTERVALS)}.")
    if cfg.mode not in ("preset", "rules", "python"):
        raise HTTPException(status_code=400, detail="Mode must be preset, rules or python.")
    if cfg.action not in ("notify", "paper"):
        raise HTTPException(status_code=400, detail="Action must be notify or paper.")
    sym = resolve_index(cfg.symbol) or cfg.symbol.upper().strip().replace(".NS", "")
    if not market_data.is_valid_nse_symbol(sym):
        raise HTTPException(status_code=400, detail=f"'{sym}' is not an NSE stock or Indian index.")
    if cfg.action == "paper" and resolve_index(sym):
        raise HTTPException(status_code=400, detail="Indices can't be traded - use 'Notify only' for index alerts.")
    if cfg.mode == "python":
        from strategy.sandbox import StrategyCodeError, validate_code
        try:
            validate_code(cfg.code)
        except StrategyCodeError as e:
            raise HTTPException(status_code=400, detail=str(e))
    if cfg.webhook_url:
        from alerts import _webhook_allowed
        err = _webhook_allowed(cfg.webhook_url.strip())
        if err:
            raise HTTPException(status_code=400, detail=err)
    label = cfg.preset if cfg.mode == "preset" else ("Python script" if cfg.mode == "python" else "Custom rules")
    return StrategyAlert(user_id=user_id, name=(cfg.name or f"{label} · {sym} {cfg.interval}")[:80], symbol=sym,
                         interval=cfg.interval, mode=cfg.mode, preset=cfg.preset, entry_rule=cfg.entry_rule,
                         exit_rule=cfg.exit_rule, short_entry_rule=cfg.short_entry_rule, short_exit_rule=cfg.short_exit_rule,
                         code=cfg.code if cfg.mode == "python" else "", settings_json=json.dumps(cfg.settings or {}),
                         action=cfg.action, quantity=cfg.quantity, product_type="CNC" if cfg.product_type == "CNC" else "MIS",
                         webhook_url=cfg.webhook_url.strip(), webhook_secret=cfg.webhook_secret)


def _out(a: StrategyAlert) -> Dict[str, Any]:
    return {"id": a.id, "name": a.name, "symbol": a.symbol, "interval": a.interval, "mode": a.mode, "preset": a.preset,
            "entry_rule": a.entry_rule, "exit_rule": a.exit_rule, "action": a.action, "quantity": a.quantity,
            "product_type": a.product_type, "webhook": bool(a.webhook_url), "active": a.active,
            "position": a.position, "trigger_count": a.trigger_count, "last_error": a.last_error,
            "settings": json.loads(a.settings_json or "{}"),
            "last_checked_at": a.last_checked_at.isoformat() if a.last_checked_at else None,
            "armed": bool(a.last_bar_ts), "created_at": a.created_at.isoformat()}


def _preview_or_400(cfg_alert) -> Dict[str, Any]:
    from alerts import preview
    from strategy.service import BacktestError
    try:
        return preview(cfg_alert)
    except (BacktestError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/api/alerts/preview")
def preview_alert(cfg: AlertConfig, user: User = Depends(get_current_user)):
    """Dry run: the signals this alert would have fired on recent closed bars (nothing is saved)."""
    return _preview_or_400(_to_model(cfg, user.id))


@router.get("/api/alerts")
def list_alerts(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    rows = session.exec(select(StrategyAlert).where(StrategyAlert.user_id == user.id)
                        .order_by(StrategyAlert.created_at.desc())).all()
    from alerts import alert_runner
    return {"alerts": [_out(a) for a in rows], "runner_last_cycle": alert_runner.last_cycle}


@router.post("/api/alerts")
def create_alert(cfg: AlertConfig, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    from alerts import MAX_ACTIVE_ALERTS, run_alert
    active = session.exec(select(StrategyAlert).where(StrategyAlert.user_id == user.id, StrategyAlert.active == True)).all()  # noqa: E712
    if len(active) >= MAX_ACTIVE_ALERTS:
        raise HTTPException(status_code=400, detail=f"You can have up to {MAX_ACTIVE_ALERTS} active alerts. Pause or delete one first.")
    alert = _to_model(cfg, user.id)
    prev = _preview_or_400(alert)            # proves the script runs on live data before saving
    session.add(alert)
    session.commit()
    session.refresh(alert)
    try:
        run_alert(session, alert)            # arms it on the latest closed bar (history is never fired)
    except Exception as e:
        alert.last_error = str(e)[:300]
        session.add(alert)
        session.commit()
    return {"status": "SUCCESS", "alert": _out(alert), "preview": prev}


@router.patch("/api/alerts/{alert_id}")
def update_alert(alert_id: int, patch: AlertPatch, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    a = session.get(StrategyAlert, alert_id)
    if not a or a.user_id != user.id:
        raise HTTPException(status_code=404, detail="Alert not found")
    if patch.active is not None:
        if patch.active and not a.active:
            a.last_bar_ts = 0       # re-arm on resume so signals missed while paused are not fired late
        a.active = patch.active
    if patch.name:
        a.name = patch.name[:80]
    if patch.action in ("notify", "paper"):
        a.action = patch.action
    if patch.quantity:
        a.quantity = patch.quantity
    if patch.webhook_url is not None:
        url = patch.webhook_url.strip()
        if url:
            from alerts import _webhook_allowed
            err = _webhook_allowed(url)
            if err:
                raise HTTPException(status_code=400, detail=err)
        a.webhook_url = url
    session.add(a)
    session.commit()
    session.refresh(a)
    return {"status": "SUCCESS", "alert": _out(a)}


@router.delete("/api/alerts/{alert_id}")
def delete_alert(alert_id: int, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    a = session.get(StrategyAlert, alert_id)
    if not a or a.user_id != user.id:
        raise HTTPException(status_code=404, detail="Alert not found")
    for e in session.exec(select(AlertEvent).where(AlertEvent.alert_id == a.id)).all():
        session.delete(e)
    session.flush()
    session.delete(a)
    session.commit()
    return {"status": "SUCCESS"}


@router.get("/api/alerts/{alert_id}/signals")
def alert_signals(alert_id: int, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    """Recent signals of a saved alert (for chart markers)."""
    a = session.get(StrategyAlert, alert_id)
    if not a or a.user_id != user.id:
        raise HTTPException(status_code=404, detail="Alert not found")
    return _preview_or_400(a)


@router.get("/api/alert-events")
def alert_events(after_id: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
                 user_id: int = Depends(get_current_user_id)):
    """Notification feed. Poll with after_id = the newest id you have. Polled every few seconds by every open tab,
    so the answer comes from memory until an alert event is written (db_activity.cached)."""
    def load():
        from models import engine
        with Session(engine) as session:
            q = select(AlertEvent).where(AlertEvent.user_id == user_id)
            if after_id:
                q = q.where(AlertEvent.id > after_id)
            rows = session.exec(q.order_by(AlertEvent.id.desc()).limit(limit)).all()
            unread = len(session.exec(select(AlertEvent.id).where(AlertEvent.user_id == user_id, AlertEvent.read == False)).all())  # noqa: E712
            return {"unread": unread, "events": [
                {"id": e.id, "alert_id": e.alert_id or None, "price_alert_id": e.price_alert_id, "symbol": e.symbol,
                 "interval": e.interval, "action": e.action, "price": e.price, "reason": e.reason,
                 "bar_time": e.bar_time, "message": e.message, "order_id": e.order_id,
                 "order_status": e.order_status, "webhook_status": e.webhook_status, "read": e.read,
                 "created_at": e.created_at.isoformat()} for e in rows]}

    return db_activity.cached(("alert_events", user_id, after_id, limit), [AlertEvent], load)


@router.post("/api/alert-events/read")
def mark_events_read(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    for e in session.exec(select(AlertEvent).where(AlertEvent.user_id == user.id, AlertEvent.read == False)).all():  # noqa: E712
        e.read = True
        session.add(e)
    session.commit()
    return {"status": "SUCCESS"}
