"""
Persistent intraday candle history.

Yahoo only serves 7 days of 1-minute and 60 days of 5/15-minute candles. Every chart load merges the fresh
window into the `stored_candle` table, so the history a user can scroll back through keeps growing for as long
as the app runs - older data + the new candles printed each trading day.

Retention keeps the database small (Neon free tier is 0.5 GB): 1m for 180 days, 5m/15m for 3 years.
"""
import logging
import time
from typing import Dict, List

from sqlalchemy import and_, delete, select

from models import StoredCandle, engine

logger = logging.getLogger("stockgpt.candles")

STORED_INTERVALS = {"1m", "5m", "15m"}
RETENTION_DAYS = {"1m": 180, "5m": 3 * 365, "15m": 3 * 365}
MAX_BARS = {"1m": 7500, "5m": 6000, "15m": 5000}   # 1m: ~20 sessions on screen
_last_prune = 0.0


def upsert(symbol: str, interval: str, candles: List[Dict]) -> int:
    """Replaces the stored window covered by `candles` with the fresh values (the latest candle may still be
    forming) and inserts any new ones. One transaction, two statements."""
    if interval not in STORED_INTERVALS or not candles:
        return 0
    rows = [{"symbol": symbol, "interval": interval, "ts": int(c["time"]), "open": float(c["open"]),
             "high": float(c["high"]), "low": float(c["low"]), "close": float(c["close"]),
             "volume": int(c.get("volume") or 0)} for c in candles]
    lo, hi = min(r["ts"] for r in rows), max(r["ts"] for r in rows)
    t = StoredCandle.__table__
    try:
        with engine.begin() as conn:
            conn.execute(delete(t).where(and_(t.c.symbol == symbol, t.c.interval == interval, t.c.ts >= lo, t.c.ts <= hi)))
            conn.execute(t.insert(), rows)
    except Exception as e:
        logger.warning("candle upsert failed for %s %s: %s", symbol, interval, e)
        return 0
    _maybe_prune()
    return len(rows)


def load(symbol: str, interval: str, limit: int = 0) -> List[Dict]:
    """Most recent `limit` stored candles, oldest first."""
    if interval not in STORED_INTERVALS:
        return []
    limit = limit or MAX_BARS.get(interval, 5000)
    t = StoredCandle.__table__
    try:
        with engine.connect() as conn:
            res = conn.execute(select(t.c.ts, t.c.open, t.c.high, t.c.low, t.c.close, t.c.volume)
                               .where(and_(t.c.symbol == symbol, t.c.interval == interval))
                               .order_by(t.c.ts.desc()).limit(limit)).all()
    except Exception as e:
        logger.warning("candle load failed for %s %s: %s", symbol, interval, e)
        return []
    return [{"time": r[0], "open": r[1], "high": r[2], "low": r[3], "close": r[4], "volume": r[5]} for r in reversed(res)]


def load_range(symbol: str, interval: str, start_ts: int, end_ts: int) -> List[Dict]:
    """Stored candles with start_ts <= time < end_ts (used by the Copilot's exact-candle lookups)."""
    t = StoredCandle.__table__
    try:
        with engine.connect() as conn:
            res = conn.execute(select(t.c.ts, t.c.open, t.c.high, t.c.low, t.c.close, t.c.volume)
                               .where(and_(t.c.symbol == symbol, t.c.interval == interval,
                                           t.c.ts >= start_ts, t.c.ts < end_ts)).order_by(t.c.ts)).all()
    except Exception:
        return []
    return [{"time": r[0], "open": r[1], "high": r[2], "low": r[3], "close": r[4], "volume": r[5]} for r in res]


def _maybe_prune():
    global _last_prune
    if time.time() - _last_prune < 6 * 3600:
        return
    _last_prune = time.time()
    t = StoredCandle.__table__
    try:
        with engine.begin() as conn:
            for interval, days in RETENTION_DAYS.items():
                conn.execute(delete(t).where(and_(t.c.interval == interval, t.c.ts < int(time.time()) - days * 86400)))
    except Exception as e:
        logger.warning("candle prune failed: %s", e)
