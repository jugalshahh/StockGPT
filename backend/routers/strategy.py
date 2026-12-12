"""Strategy Lab API: catalogue, validation, backtests and saved strategies."""
import json
import threading
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlmodel import Session, select

import backtest_history as history
from auth import decode_token, get_current_user, get_session
from models import BacktestRun, SavedStrategy, User, get_utc_now
from strategy import service
from strategy.sandbox import StrategyCodeError, validate_code

router = APIRouter()

# Each backtest can fetch data and run a user script (up to 20 s / 2 GB): cap how many run at once
_BACKTEST_SLOTS = threading.BoundedSemaphore(3)


class BacktestRequest(BaseModel):
    symbol: str
    interval: str = "1d"
    period: str = "1y"
    mode: str = "preset"              # preset | rules | python
    preset: Optional[str] = None
    entry_rule: str = ""
    exit_rule: str = ""
    short_entry_rule: str = ""
    short_exit_rule: str = ""
    code: str = ""
    settings: Optional[Dict[str, Any]] = None
    # backtest history (optional; nothing is saved unless save_history is true and the request is logged in)
    save_history: bool = False
    batch: str = ""                   # e.g. "night-lab-2026-12-12"
    source: str = "web"               # web | bot
    # legacy fields from the old Strategy Lab
    strategy: Optional[str] = None
    initial_capital: Optional[float] = None
    params: Optional[Dict[str, Any]] = None


class ValidateRequest(BaseModel):
    mode: str = "rules"
    entry_rule: str = ""
    exit_rule: str = ""
    code: str = ""


class SaveStrategyRequest(BaseModel):
    name: str
    kind: str = "rules"
    entry_rule: str = ""
    exit_rule: str = ""
    code: str = ""
    settings: Optional[Dict[str, Any]] = None


@router.get("/api/backtest/catalogue")
def backtest_catalogue():
    return service.catalogue()


@router.post("/api/backtest/run")
def run_backtest(req: BacktestRequest, authorization: Optional[str] = Header(default=None),
                 session: Session = Depends(get_session)):
    mode, preset = req.mode, req.preset
    settings = dict(req.settings or {})
    if req.strategy and not preset and mode == "preset":
        preset = req.strategy  # old clients
    if req.initial_capital and "initial_capital" not in settings:
        settings["initial_capital"] = req.initial_capital
    if not _BACKTEST_SLOTS.acquire(timeout=30):
        raise HTTPException(status_code=429, detail="The backtest server is busy right now. Please try again in a moment.")
    try:
        data = service.run(
            symbol=req.symbol, interval=req.interval, period=req.period, mode=mode, preset=preset,
            entry_rule=req.entry_rule, exit_rule=req.exit_rule, short_entry_rule=req.short_entry_rule,
            short_exit_rule=req.short_exit_rule, code=req.code, settings=settings,
        )
        if req.save_history:
            req.preset = preset
            data = _save_to_history(req, settings, data, authorization, session)
        return {"status": "SUCCESS", "data": data}
    except service.BacktestError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Backtest failed: {e}")
    finally:
        _BACKTEST_SLOTS.release()


@router.post("/api/backtest/validate")
def validate_strategy(req: ValidateRequest):
    """Quick syntax/safety check without fetching market data."""
    import numpy as np
    import pandas as pd
    from strategy.rules import RuleError, RuleEvaluator

    try:
        if req.mode == "python":
            validate_code(req.code)
        else:
            idx = pd.date_range("2024-01-01", periods=60, freq="B")
            c = pd.Series(100 + np.sin(np.arange(60) / 5), index=idx)
            df = pd.DataFrame({"open": c, "high": c + 1, "low": c - 1, "close": c, "volume": 1000.0})
            ev = RuleEvaluator(df)
            if req.entry_rule.strip():
                ev.evaluate(req.entry_rule)
            if req.exit_rule.strip():
                ev.evaluate(req.exit_rule)
        return {"valid": True}
    except (RuleError, StrategyCodeError) as e:
        return {"valid": False, "error": str(e)}


@router.get("/api/strategies")
def list_strategies(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    rows = session.exec(select(SavedStrategy).where(SavedStrategy.user_id == user.id)
                        .order_by(SavedStrategy.updated_at.desc())).all()
    return [{**r.model_dump(exclude={"settings_json"}), "settings": json.loads(r.settings_json or "{}")} for r in rows]


@router.post("/api/strategies")
def save_strategy(req: SaveStrategyRequest, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    name = req.name.strip()[:80]
    if not name:
        raise HTTPException(status_code=400, detail="Give your strategy a name.")
    if req.kind == "python":
        try:
            validate_code(req.code)
        except StrategyCodeError as e:
            raise HTTPException(status_code=400, detail=str(e))
    existing = session.exec(select(SavedStrategy).where(SavedStrategy.user_id == user.id, SavedStrategy.name == name)).first()
    row = existing or SavedStrategy(user_id=user.id, name=name)
    row.kind = req.kind if req.kind in ("rules", "python") else "rules"
    row.entry_rule, row.exit_rule, row.code = req.entry_rule[:600], req.exit_rule[:600], req.code[:20000]
    row.settings_json = json.dumps(req.settings or {})
    row.updated_at = get_utc_now()
    session.add(row)
    session.commit()
    session.refresh(row)
    return {"status": "SUCCESS", "id": row.id}


@router.delete("/api/strategies/{strategy_id}")
def delete_strategy(strategy_id: int, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    row = session.get(SavedStrategy, strategy_id)
    if not row or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Strategy not found")
    session.delete(row)
    session.commit()
    return {"status": "SUCCESS"}


# ---------------------------------------------------------------- backtest history
def _save_to_history(req: BacktestRequest, settings: Dict[str, Any], data: Dict[str, Any],
                     authorization: Optional[str], session: Session) -> Dict[str, Any]:
    """Save a finished backtest; a failure here never fails the backtest itself."""
    try:
        user_id = history.optional_user_id(authorization, session, User, decode_token)
        if not user_id:
            return {**data, "history_note": "Log in to save backtests to your history."}
        req.settings = settings
        run_id = history.save_run(session, BacktestRun, user_id, req, data, get_utc_now())
        return {**data, "run_id": run_id}
    except Exception as e:  # pragma: no cover - logged, never fatal
        session.rollback()
        print(f"[backtest-history] not saved: {e}")
        return data


@router.get("/api/backtest/history/batches")
def history_batches(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    """Groups of saved runs (one per night-lab run, plus anything saved by hand)."""
    last = func.max(BacktestRun.created_at)
    rows = session.exec(
        select(BacktestRun.batch, BacktestRun.source, func.count(BacktestRun.id), func.min(BacktestRun.created_at), last)
        .where(BacktestRun.user_id == user.id)
        .group_by(BacktestRun.batch, BacktestRun.source)
        .order_by(last.desc()).limit(100)
    ).all()
    return [{"batch": b or "", "source": src, "runs": n,
             "first_at": f.isoformat() if f else None, "last_at": l.isoformat() if l else None}
            for b, src, n, f, l in rows]


@router.get("/api/backtest/history")
def history_list(batch: Optional[str] = None, symbol: Optional[str] = None,
                 limit: int = Query(300, ge=1, le=1000), offset: int = Query(0, ge=0),
                 user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    """Saved runs of the logged-in account, newest first (summaries only)."""
    q = select(BacktestRun).where(BacktestRun.user_id == user.id)
    if batch is not None:
        q = q.where(BacktestRun.batch == batch)
    if symbol:
        q = q.where(BacktestRun.symbol == symbol.upper().strip())
    rows = session.exec(q.order_by(BacktestRun.created_at.desc(), BacktestRun.id.desc())
                        .offset(offset).limit(limit)).all()
    return [history.row_meta(r) for r in rows]


@router.get("/api/backtest/history/{run_id}")
def history_get(run_id: str, session: Session = Depends(get_session)):
    """One saved run by its ID, with the exact inputs and the engine's result. Open to anyone who has the
    ID (IDs are random), so a run can be checked from any account."""
    rid = history.normalise_run_id(run_id)
    row = session.exec(select(BacktestRun).where(BacktestRun.run_id == rid)).first()
    if not row:
        raise HTTPException(status_code=404, detail=f"No saved backtest with ID {rid}.")
    return history.row_full(row)
