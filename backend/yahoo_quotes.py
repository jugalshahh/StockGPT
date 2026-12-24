"""
Batched Yahoo Finance quotes: one request returns price, previous close, open/high/low and volume for up to ~150
symbols. Used for every live price in the app (watchlist ticks, orders, alerts, F&O, Copilot) and by the screener.

Why: yfinance 1.x deprecates Ticker.fast_info (one request per symbol, plus a DeprecationWarning per call). Polling
a watchlist that way meant N requests every few seconds, which also invites Yahoo throttling. Requests go through
yfinance's own session, which handles Yahoo's cookie/crumb. When Yahoo answers 429 the module backs off briefly so
callers fall back to cached prices instead of hammering it.
"""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List

logger = logging.getLogger("stockgpt.quotes")

QUOTE_URL = "https://query1.finance.yahoo.com/v7/finance/quote"
BATCH = 150
BACKOFF_SECONDS = 30
PRICE_FIELDS = ("regularMarketPrice,regularMarketPreviousClose,regularMarketOpen,regularMarketDayHigh,"
                "regularMarketDayLow,regularMarketVolume,regularMarketTime")

_state = {"backoff_until": 0.0}
_lock = threading.Lock()


class QuotesUnavailable(Exception):
    pass


def _throttled(e: Exception) -> bool:
    s = f"{type(e).__name__} {e}"
    return "429" in s or "Too Many" in s or "RateLimit" in s


def _one(chunk: List[str], fields: str, timeout: float) -> List[Dict]:
    from yfinance.data import YfData
    try:
        js = YfData().get_raw_json(QUOTE_URL, params={"symbols": ",".join(chunk), "fields": fields,
                                                      "formatted": "false", "lang": "en-US", "region": "IN"},
                                   timeout=timeout)
    except Exception as e:
        if _throttled(e):
            with _lock:
                _state["backoff_until"] = time.time() + BACKOFF_SECONDS
        raise
    return ((js or {}).get("quoteResponse") or {}).get("result") or []


def fetch(tickers: List[str], fields: str = PRICE_FIELDS, timeout: float = 10, workers: int = 3) -> List[Dict]:
    """Raw quote results for Yahoo tickers ('RELIANCE.NS', '^NSEI', ...). Raises QuotesUnavailable when every
    request failed (or Yahoo asked us to back off); partial results are returned when only some batches fail."""
    tickers = [t for t in dict.fromkeys(tickers) if t]
    if not tickers:
        return []
    if time.time() < _state["backoff_until"]:
        raise QuotesUnavailable("Yahoo is throttling quote requests; backing off")
    chunks = [tickers[i:i + BATCH] for i in range(0, len(tickers), BATCH)]
    if len(chunks) == 1:
        try:
            return _one(chunks[0], fields, timeout)
        except Exception as e:
            raise QuotesUnavailable(str(e)[:200]) from e
    out: List[Dict] = []
    errors: List[Exception] = []
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="yq") as pool:
        for fut in [pool.submit(_one, c, fields, timeout) for c in chunks]:
            try:
                out.extend(fut.result())
            except Exception as e:
                errors.append(e)
    if errors and not out:
        raise QuotesUnavailable(str(errors[0])[:200]) from errors[0]
    if errors:
        logger.info("Quote batches: %s of %s failed (%s)", len(errors), len(chunks), str(errors[0])[:120])
    return out


def price_fields(q: Dict) -> Dict:
    """One quote result -> {ltp, prev_close, open, high, low, volume, time} (None where Yahoo has no value)."""
    def num(k):
        v = q.get(k)
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        return f if f == f and f not in (float("inf"), float("-inf")) else None
    return {"ltp": num("regularMarketPrice"), "prev_close": num("regularMarketPreviousClose"),
            "open": num("regularMarketOpen"), "high": num("regularMarketDayHigh"), "low": num("regularMarketDayLow"),
            "volume": num("regularMarketVolume") or 0, "time": q.get("regularMarketTime")}
