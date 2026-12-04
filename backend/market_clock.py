"""NSE session clock (IST). One place for market hours, the MIS cut-off and the next session open."""
from datetime import date, datetime, time as dtime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
OPEN = dtime(9, 15)
CLOSE = dtime(15, 30)
MIS_CUTOFF = dtime(15, 20)      # Zerodha squares off equity intraday (MIS) positions from 15:20


def now_ist() -> datetime:
    return datetime.now(IST)


# NSE trading holidays (equity + F&O), from NSE circular NSE/FAOP/71777 (12 Dec 2025) plus the 15 Jan 2026
# Maharashtra municipal election closure added later. Add each new year's list when NSE publishes it (December).
NSE_HOLIDAYS = {
    date(2026, 1, 15), date(2026, 1, 26), date(2026, 3, 3), date(2026, 3, 26), date(2026, 3, 31),
    date(2026, 4, 3), date(2026, 4, 14), date(2026, 5, 1), date(2026, 5, 28), date(2026, 6, 26),
    date(2026, 9, 14), date(2026, 10, 2), date(2026, 10, 20), date(2026, 11, 10), date(2026, 11, 24),
    date(2026, 12, 25),
}
# Fixed-date national holidays NSE closes for every year (covers years whose full list isn't published yet):
# Republic Day, Maharashtra Day, Independence Day, Gandhi Jayanti, Christmas
FIXED_HOLIDAYS = {(1, 26), (5, 1), (8, 15), (10, 2), (12, 25)}


def is_trading_day(d) -> bool:
    """Mon-Fri and not an NSE trading holiday."""
    day = d.date() if isinstance(d, datetime) else d
    return day.weekday() < 5 and day not in NSE_HOLIDAYS and (day.month, day.day) not in FIXED_HOLIDAYS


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
