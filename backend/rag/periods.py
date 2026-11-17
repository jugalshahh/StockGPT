"""
Natural-language time periods -> (start, end, label) in IST.

Understands: today, yesterday, this/last week, this/last month, this/last year, YTD, last/past N days|weeks|months,
"in October [2026]", "on 5 Nov", "since 1 Nov", "from 1 Nov to 15 Nov", "between 2026-10-01 and 2026-10-31",
DD/MM/YYYY and ISO dates, "lifetime / all time / ever".
"""
import re
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

IST = timezone(timedelta(hours=5, minutes=30))

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_MONTH_RX = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_DATE_RX = (r"(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{1,2}(?:st|nd|rd|th)?\s+" + _MONTH_RX +
            r"(?:,?\s+\d{4})?|" + _MONTH_RX + r"\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{4})?)")

Period = Tuple[datetime, datetime, str]


def _day_start(d: datetime) -> datetime:
    return d.replace(hour=0, minute=0, second=0, microsecond=0)


def _month_num(word: str) -> int:
    return _MONTHS[word[:3].lower()]


def parse_date(text: str, now: Optional[datetime] = None) -> Optional[datetime]:
    now = now or datetime.now(IST)
    t = text.strip().lower().replace(",", "")
    t = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", t)
    try:
        if re.fullmatch(r"\d{4}-\d{1,2}-\d{1,2}", t):
            y, m, d = map(int, t.split("-"))
            return datetime(y, m, d, tzinfo=IST)
        m = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})", t)
        if m:  # Indian convention: DD/MM/YYYY
            d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            y = y + 2000 if y < 100 else y
            return datetime(y, mo, d, tzinfo=IST)
        m = re.fullmatch(r"(\d{1,2})\s+([a-z]+)(?:\s+(\d{4}))?", t)
        if m and m.group(2)[:3] in _MONTHS:
            y = int(m.group(3)) if m.group(3) else now.year
            dt = datetime(y, _month_num(m.group(2)), int(m.group(1)), tzinfo=IST)
            return dt.replace(year=y - 1) if not m.group(3) and dt > now + timedelta(days=1) else dt
        m = re.fullmatch(r"([a-z]+)\s+(\d{1,2})(?:\s+(\d{4}))?", t)
        if m and m.group(1)[:3] in _MONTHS:
            y = int(m.group(3)) if m.group(3) else now.year
            dt = datetime(y, _month_num(m.group(1)), int(m.group(2)), tzinfo=IST)
            return dt.replace(year=y - 1) if not m.group(3) and dt > now + timedelta(days=1) else dt
    except ValueError:
        return None
    return None


def parse_period(text: str, now: Optional[datetime] = None, future: bool = False) -> Optional[Period]:
    """Returns (start, end, label) or None when the text names no period. `future=True` reads
    "this week"/"next week" forward (used for earnings calendars)."""
    now = now or datetime.now(IST)
    q = text.lower()
    today = _day_start(now)
    end_today = today + timedelta(days=1)

    if re.search(r"\b(life ?time|all[- ]time|ever|since (?:i )?(?:start|join|sign)\w*|overall|entire history)\b", q):
        return datetime(2000, 1, 1, tzinfo=IST), end_today, "lifetime"

    m = re.search(r"\b(?:between|from)\s+" + _DATE_RX + r"\s+(?:and|to|till|until|-)\s+" + _DATE_RX, q)
    if m:
        parts = [g for g in m.groups() if g and re.search(r"\d", g)]
        if len(parts) >= 2:
            a, b = parse_date(parts[0], now), parse_date(parts[1], now)
            if a and b:
                a, b = min(a, b), max(a, b)
                return a, b + timedelta(days=1), f"{a:%d %b %Y} – {b:%d %b %Y}"
    m = re.search(r"\bsince\s+" + _DATE_RX, q)
    if m:
        a = parse_date(m.group(1), now)
        if a:
            return a, end_today, f"since {a:%d %b %Y}"
    m = re.search(r"\bon\s+" + _DATE_RX, q)
    if m:
        a = parse_date(m.group(1), now)
        if a:
            return a, a + timedelta(days=1), f"{a:%d %b %Y}"

    if re.search(r"\btoday\b|\bthis session\b", q):
        return today, end_today, "today"
    if re.search(r"\btomorrow\b", q):
        return end_today, end_today + timedelta(days=1), "tomorrow"
    if re.search(r"\byesterday\b", q):
        return today - timedelta(days=1), today, "yesterday"

    m = re.search(r"\b(?:last|past|previous|recent)\s+(\d{1,3})\s+(day|week|month|year)s?\b", q)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        days = {"day": 1, "week": 7, "month": 30, "year": 365}[unit] * n
        if future:
            return today, today + timedelta(days=days), f"next {n} {unit}{'s' if n > 1 else ''}"
        return today - timedelta(days=days - 1), end_today, f"last {n} {unit}{'s' if n > 1 else ''}"
    m = re.search(r"\bnext\s+(\d{1,3})\s+(day|week|month)s?\b", q)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        days = {"day": 1, "week": 7, "month": 30}[unit] * n
        return today, today + timedelta(days=days), f"next {n} {unit}{'s' if n > 1 else ''}"

    week_start = today - timedelta(days=today.weekday())
    if re.search(r"\bnext week\b", q):
        return week_start + timedelta(days=7), week_start + timedelta(days=14), "next week"
    if re.search(r"\b(this|current) week\b|\bweek so far\b", q):
        return (today, week_start + timedelta(days=7), "this week") if future else (week_start, end_today, "this week")
    if re.search(r"\b(last|previous|past) week\b", q):
        return week_start - timedelta(days=7), week_start, "last week"

    month_start = today.replace(day=1)
    if re.search(r"\bnext month\b", q):
        nm = (month_start + timedelta(days=32)).replace(day=1)
        return nm, (nm + timedelta(days=32)).replace(day=1), f"{nm:%B %Y}"
    if re.search(r"\b(this|current) month\b|\bmonth so far\b|\bmtd\b", q):
        nm = (month_start + timedelta(days=32)).replace(day=1)
        return (today, nm, f"{month_start:%B %Y}") if future else (month_start, end_today, f"{month_start:%B %Y} (month to date)")
    if re.search(r"\b(last|previous|past) month\b", q):
        pm = (month_start - timedelta(days=1)).replace(day=1)
        return pm, month_start, f"{pm:%B %Y}"

    if re.search(r"\b(this year|ytd|year to date)\b", q):
        ys = today.replace(month=1, day=1)
        return ys, end_today, f"{ys.year} year to date"
    if re.search(r"\b(last|previous) year\b", q):
        ys = today.replace(year=today.year - 1, month=1, day=1)
        return ys, ys.replace(year=ys.year + 1), f"{ys.year}"

    m = re.search(r"\b(?:in|during|for|of)\s+" + _MONTH_RX + r"(?:\s+(\d{4}))?\b", q)
    if m:
        mo = _month_num(m.group(1))
        y = int(m.group(2)) if m.group(2) else now.year
        if not m.group(2) and mo > now.month and not future:
            y -= 1
        ms = datetime(y, mo, 1, tzinfo=IST)
        return ms, (ms + timedelta(days=32)).replace(day=1), f"{ms:%B %Y}"
    return None
