"""Backtest history: saved backtest runs, so a result can be checked later in Strategy Lab.

Additive feature. A backtest is saved only when its request sets `save_history` and carries a
valid login (the Autopilot bot does this for its night lab). Normal Strategy Lab runs are not
saved and behave exactly as before.

Each saved run gets a short run ID (e.g. BT-7F3K2Q9X) that the bot prints in its PDF report.
The stored result is the engine's own output; only the equity curve is thinned to keep the
database small (every trade, every metric and the monthly returns are kept as returned).
"""
from __future__ import annotations

import json
import secrets
from datetime import timedelta
from typing import Any, Dict, List, Optional

RUN_ID_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"   # no 0/O, 1/I/L: easy to read and type
RETENTION_DAYS = 30
MAX_EQUITY_POINTS = 250
MAX_TRADES = 2000

SUMMARY_KEYS = (
    "strategy", "symbol", "interval", "period", "start", "end", "bars", "initial_capital", "final_capital",
    "total_net_profit", "total_return_pct", "buy_hold_return_pct", "cagr_pct", "max_drawdown_pct",
    "sharpe_ratio", "sortino_ratio", "total_trades", "winning_trades", "losing_trades", "win_rate",
    "profit_factor", "expectancy", "avg_win", "avg_loss", "largest_win", "largest_loss",
    "max_consecutive_losses", "avg_bars_held", "exposure_pct", "total_charges",
)


def new_run_id() -> str:
    return "BT-" + "".join(secrets.choice(RUN_ID_ALPHABET) for _ in range(8))


def normalise_run_id(text: str) -> str:
    t = (text or "").strip().upper().replace(" ", "")
    if t and not t.startswith("BT-"):
        t = "BT-" + t.removeprefix("BT")
    return t


def downsample(points: List[Dict[str, Any]], n: int = MAX_EQUITY_POINTS) -> List[Dict[str, Any]]:
    """Keep the first and last point, the deepest drawdown and n evenly spaced points in between."""
    if not points or len(points) <= n:
        return list(points or [])
    step = (len(points) - 1) / (n - 1)
    keep = {round(i * step) for i in range(n)}
    try:
        keep.add(min(range(len(points)), key=lambda i: float(points[i].get("drawdown") or 0)))
    except (TypeError, ValueError):
        pass
    return [points[i] for i in sorted(keep)]


def summarize(data: Dict[str, Any]) -> Dict[str, Any]:
    return {k: data.get(k) for k in SUMMARY_KEYS if k in data}


def compact_result(data: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(data)
    out["equity_curve"] = downsample(data.get("equity_curve") or [])
    if data.get("equity_curve") and len(data["equity_curve"]) > MAX_EQUITY_POINTS:
        out["equity_curve_note"] = (f"Equity curve stored at {len(out['equity_curve'])} of "
                                    f"{len(data['equity_curve'])} points; all trades and metrics are complete.")
    trades = data.get("trades") or []
    out["trades"] = trades[-MAX_TRADES:]
    return out


def request_record(req: Any) -> Dict[str, Any]:
    """The inputs needed to re-run the exact same backtest in Strategy Lab."""
    fields = ("symbol", "interval", "period", "mode", "preset", "entry_rule", "exit_rule",
              "short_entry_rule", "short_exit_rule", "code", "settings")
    rec = {f: getattr(req, f, None) for f in fields}
    rec["symbol"] = (rec.get("symbol") or "").upper().strip()
    rec["settings"] = dict(rec.get("settings") or {})
    return rec


def label_for(req: Any, data: Dict[str, Any]) -> str:
    if data.get("strategy"):
        return str(data["strategy"])[:120]
    if getattr(req, "mode", "") == "python":
        return "Python script"
    return (getattr(req, "preset", None) or "Custom rules")[:120]


def save_run(session, model, user_id: int, req: Any, data: Dict[str, Any], now) -> str:
    """Insert one run and prune this user's runs older than RETENTION_DAYS. Returns the run ID."""
    from sqlalchemy import delete

    run_id = new_run_id()
    source = (getattr(req, "source", "") or "web").lower()
    row = model(
        run_id=run_id, user_id=user_id, source=source if source in ("bot", "web") else "web",
        batch=(getattr(req, "batch", "") or "")[:80], symbol=(getattr(req, "symbol", "") or "").upper().strip(),
        mode=getattr(req, "mode", "preset") or "preset", preset=getattr(req, "preset", None) or "",
        label=label_for(req, data), interval=getattr(req, "interval", "1d"), period=getattr(req, "period", "1y"),
        request_json=json.dumps(request_record(req), default=str),
        summary_json=json.dumps(summarize(data), default=str),
        result_json=json.dumps(compact_result(data), default=str),
        created_at=now,
    )
    session.add(row)
    session.exec(delete(model).where(model.user_id == user_id,
                                     model.created_at < now - timedelta(days=RETENTION_DAYS)))
    session.commit()
    return run_id


def row_meta(r) -> Dict[str, Any]:
    created = r.created_at.isoformat() if r.created_at else None
    return {"run_id": r.run_id, "created_at": created, "source": r.source, "batch": r.batch, "symbol": r.symbol,
            "mode": r.mode, "preset": r.preset, "label": r.label, "interval": r.interval, "period": r.period,
            "summary": json.loads(r.summary_json or "{}")}


def row_full(r) -> Dict[str, Any]:
    out = row_meta(r)
    out["request"] = json.loads(r.request_json or "{}")
    out["result"] = json.loads(r.result_json or "{}")
    return out


def optional_user_id(authorization: Optional[str], session, user_model, decode_token) -> Optional[int]:
    """Same checks as auth.get_current_user, but returns None instead of raising."""
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    payload = decode_token(authorization.split(" ", 1)[1].strip())
    if not payload:
        return None
    user = session.get(user_model, int(payload["uid"]))
    if not user or (user.token_version or 0) != int(payload.get("tv", 0)):
        return None
    return user.id
