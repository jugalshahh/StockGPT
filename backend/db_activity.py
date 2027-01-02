"""
Keeps a serverless Postgres (Neon's free plan) inside its monthly compute allowance.

Neon bills compute only while the database is awake, and it goes to sleep after 5 minutes without a query. The
free plan allows 100 CU-hours a month: about 400 awake hours at the smallest size (0.25 CU). A month has 744 hours,
so the database must be asleep for roughly half of them. Anything that queries it every few minutes, all day (a
browser tab polling for notifications, a background job checking a feed), keeps it awake around the clock and the
allowance runs out mid-month.

This module makes that hard to get wrong:

* Automatic read caching. Every INSERT / UPDATE / DELETE on every table is seen at the engine level, and each
  committed write bumps that table's "generation". `cached(key, tables, fn)` answers from memory until one of the
  tables it depends on is written, so a request that is polled every few seconds (notifications, news, the broker's
  "any pending orders?" check) reaches the database only when something actually changed. No writer has to
  remember to invalidate anything. The app runs as a single process, so in-process invalidation is exact.
* Awake-time accounting. Each query marks the database as awake for the next 5 minutes. The running month's total
  is stored in the database (only while it is awake anyway), so it survives restarts.
* Pacing. `background_interval(base)` stretches the off-hours schedules of background jobs when the month's usage
  runs ahead of budget, so the allowance lasts to the end of the month instead of running out.
"""
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Hashable, Iterable, Optional

logger = logging.getLogger("stockgpt.db_activity")

IDLE_SUSPEND_SECONDS = 300          # Neon suspends a compute after 5 minutes without activity
MONTH_HOURS_BUDGET = float(os.environ.get("DB_AWAKE_HOURS_BUDGET", "360"))   # 400 h at 0.25 CU, minus a margin
CACHE_TTL_SECONDS = 6 * 3600        # safety net for changes made outside this process
MAX_CACHE_KEYS = 4000
_SETTING_KEY = "db_awake_seconds:"

_WRITE_RE = re.compile(r'^\s*(?:INSERT\s+(?:OR\s+\w+\s+)?INTO|UPDATE|DELETE\s+FROM)\s+"?([A-Za-z_]\w*)"?', re.I)

_lock = threading.RLock()
_generation: Dict[str, int] = {}
_cache: "OrderedDict[Hashable, tuple]" = OrderedDict()
_state = {"last": 0.0, "wake_start": 0.0, "closed_s": 0.0, "wakes": 0, "month": "", "base_s": None,
          "persisted_at": 0.0, "cache_hits": 0, "cache_misses": 0}


# ------------------------------------------------------------------ write tracking and read cache

def table_name(model_or_name) -> str:
    name = model_or_name if isinstance(model_or_name, str) else getattr(model_or_name, "__tablename__", "")
    return str(name).lower()


def written_table(statement: str) -> Optional[str]:
    """Table an INSERT / UPDATE / DELETE statement writes to (None for reads and DDL). Pure (unit-tested)."""
    m = _WRITE_RE.match(statement or "")
    return m.group(1).lower() if m else None


def bump(tables: Iterable[str]) -> None:
    with _lock:
        for t in tables:
            t = table_name(t)
            _generation[t] = _generation.get(t, 0) + 1


def generation(table) -> int:
    return _generation.get(table_name(table), 0)


def cached(key: Hashable, tables: Iterable, fn: Callable[[], Any], ttl: float = CACHE_TTL_SECONDS) -> Any:
    """fn()'s result, reused until one of `tables` gets a committed write (or `ttl` passes)."""
    names = tuple(sorted(table_name(t) for t in tables))
    with _lock:
        gens = tuple(_generation.get(t, 0) for t in names)
        hit = _cache.get(key)
        if hit is not None and hit[0] == names and hit[1] == gens and time.time() - hit[2] < ttl:
            _cache.move_to_end(key)
            _state["cache_hits"] += 1
            return hit[3]
        _state["cache_misses"] += 1
    value = fn()
    with _lock:
        # Stored under the generations seen *before* the read: a write that committed meanwhile makes it a miss
        _cache[key] = (names, gens, time.time(), value)
        _cache.move_to_end(key)
        while len(_cache) > MAX_CACHE_KEYS:
            _cache.popitem(last=False)
    return value


def clear_cache() -> None:
    with _lock:
        _cache.clear()


# ------------------------------------------------------------------ awake-time accounting

def _month(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m")


def note_activity(t: Optional[float] = None) -> None:
    t = time.time() if t is None else t
    with _lock:
        month = _month(t)
        if month != _state["month"]:              # new month: the allowance starts again
            _state.update(month=month, closed_s=0.0, wakes=0, base_s=None, wake_start=t, last=0.0)
        last = _state["last"]
        if not last or t - last > IDLE_SUSPEND_SECONDS:
            if last:
                _state["closed_s"] += (last - _state["wake_start"]) + IDLE_SUSPEND_SECONDS
            _state["wake_start"] = t
            _state["wakes"] += 1
        _state["last"] = t


def awake_seconds(now: Optional[float] = None) -> float:
    """This month's awake time: the stored total from earlier runs plus this process's wake periods."""
    now = time.time() if now is None else now
    with _lock:
        s = _state["closed_s"]
        if _state["last"]:
            s += min(now, _state["last"] + IDLE_SUSPEND_SECONDS) - _state["wake_start"]
        return s + (_state["base_s"] or 0.0)


def db_awake(now: Optional[float] = None, margin: float = 60.0) -> bool:
    """True when the database was used recently enough that a query now costs (almost) nothing extra."""
    now = time.time() if now is None else now
    return bool(_state["last"]) and now - _state["last"] < IDLE_SUSPEND_SECONDS - margin


def pace(now: Optional[float] = None) -> float:
    """Awake hours used so far / hours the budget allows by now (1.0 = exactly on budget)."""
    now = time.time() if now is None else now
    d = datetime.fromtimestamp(now, timezone.utc)
    start = d.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    nxt = start.replace(year=start.year + 1, month=1) if start.month == 12 else start.replace(month=start.month + 1)
    elapsed = (d - start).total_seconds() / (nxt - start).total_seconds()
    allowed_h = max(MONTH_HOURS_BUDGET * elapsed, 24.0)   # don't over-react to the first day of the month
    return (awake_seconds(now) / 3600.0) / allowed_h


def background_interval(base_seconds: float, now: Optional[float] = None) -> float:
    """Off-hours interval for a background job, stretched (up to 8x) when usage runs ahead of the monthly budget."""
    now = time.time() if now is None else now
    used_h = awake_seconds(now) / 3600.0
    if used_h >= MONTH_HOURS_BUDGET:
        factor = 8.0
    else:
        factor = min(max(pace(now), 1.0), 4.0)
    return base_seconds * factor


def stats() -> Dict[str, Any]:
    now = time.time()
    with _lock:
        return {"month": _state["month"] or _month(now), "awake_hours": round(awake_seconds(now) / 3600.0, 2),
                "budget_hours": MONTH_HOURS_BUDGET, "pace": round(pace(now), 2), "wakes": _state["wakes"],
                "awake_now": db_awake(now, margin=0), "history_loaded": _state["base_s"] is not None,
                "cache_hits": _state["cache_hits"], "cache_misses": _state["cache_misses"]}


# ------------------------------------------------------------------ wiring

def install(engine) -> None:
    """Hook an SQLAlchemy engine: every statement counts as activity, committed writes bump table generations."""
    from sqlalchemy import event

    if getattr(engine, "_db_activity_installed", False):
        return
    engine._db_activity_installed = True

    @event.listens_for(engine, "before_cursor_execute")
    def _before(conn, cursor, statement, parameters, context, executemany):
        note_activity()
        t = written_table(statement)
        if t:
            conn.info.setdefault("_dba_written", set()).add(t)

    @event.listens_for(engine, "commit")
    def _commit(conn):
        tables = conn.info.pop("_dba_written", None)
        if tables:
            bump(tables)

    @event.listens_for(engine, "rollback")
    def _rollback(conn):
        conn.info.pop("_dba_written", None)


def _sync_total(engine) -> None:
    """Load the stored month total once, then store the running total every 10 minutes. Only runs right after
    other queries (the database is awake anyway), so it never wakes it by itself."""
    from sqlmodel import Session
    from models import AppSetting
    now = time.time()
    if not _state["last"] or now - _state["last"] > 20:
        return
    key = _SETTING_KEY + (_state["month"] or _month(now))
    with Session(engine) as s:
        row = s.get(AppSetting, key)
        if _state["base_s"] is None:
            with _lock:
                _state["base_s"] = float(row.value) if row else 0.0
            return
        if now - _state["persisted_at"] < 600:
            return
        total = awake_seconds(now)
        if row is None:
            row = AppSetting(key=key, value=f"{total:.0f}")
        elif float(row.value or 0) < total:
            row.value = f"{total:.0f}"
        s.add(row)
        s.commit()
        _state["persisted_at"] = now


def start_budget_tracker(engine) -> None:
    def loop():
        while True:
            time.sleep(15)
            try:
                _sync_total(engine)
            except Exception as e:
                logger.debug("db awake-time sync failed: %s", e)
    threading.Thread(target=loop, name="db-budget", daemon=True).start()
