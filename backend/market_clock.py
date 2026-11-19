"""NSE session clock (IST). One place for market hours, the MIS cut-off and the next session open."""
from datetime import datetime, time as dtime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
OPEN = dtime(9, 15)
CLOSE = dtime(15, 30)
MIS_CUTOFF = dtime(15, 20)      # Zerodha squares off equity intraday (MIS) positions from 15:20


def now_ist() -> datetime:
    return datetime.now(IST)


def is_trading_day(d) -> bool:
    """Mon-Fri. (Exchange holidays aren't modelled: on a holiday prices simply don't move.)"""
    return d.weekday() < 5


def session_bounds(d) -> tuple:
    day = d.date() if isinstance(d, datetime) else d
    return (datetime.combine(day, OPEN, tzinfo=IST), datetime.combine(day, CLOSE, tzinfo=IST))


def is_market_open(now: datetime = None) -> bool:
    now = now or now_ist()
    if not is_trading_day(now):
        return False
    o, c = session_bounds(now)
    return o <= now <= c


def pricing_time(now: datetime = None) -> datetime:
    """The moment prices are 'as of'. During the session it is now; once the market shuts it stays pinned to the
    last close (15:30 of the latest trading day), exactly like a real exchange where nothing moves after the bell."""
    now = now or now_ist()
    if is_market_open(now):
        return now
    d = now
    while True:
        if is_trading_day(d):
            _, c = session_bounds(d)
            if c <= now:
                return c
        d = d - timedelta(days=1)


def after_mis_cutoff(now: datetime = None) -> bool:
    now = now or now_ist()
    return is_trading_day(now) and now.time() >= MIS_CUTOFF


def today_open(now: datetime = None) -> datetime:
    return session_bounds(now or now_ist())[0]


def next_open(now: datetime = None) -> datetime:
    now = now or now_ist()
    d = now
    o, _ = session_bounds(d)
    if is_trading_day(d) and now < o:
        return o
    d = d + timedelta(days=1)
    while not is_trading_day(d):
        d += timedelta(days=1)
    return session_bounds(d)[0]


def start_of_today_utc(now: datetime = None) -> datetime:
    now = now or now_ist()
    return datetime.combine(now.date(), dtime(0, 0), tzinfo=IST).astimezone(timezone.utc)
