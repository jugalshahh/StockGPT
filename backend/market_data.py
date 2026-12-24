import asyncio
import time
import random
import csv
import io
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Any
import threading
from concurrent.futures import ThreadPoolExecutor

import requests
import yfinance as yf

from indices import INDICES, resolve_index, is_index, yahoo_ticker, search_indices, catalog_item, current_symbol

# Fallback reference prices for top Indian NSE equities if network is constrained
NSE_DEFAULT_BASE_PRICES = {
    "RELIANCE": 1210.0,
    "TCS": 2465.0,
    "HDFCBANK": 1680.0,
    "INFY": 1820.0,
    "ICICIBANK": 1260.0,
    "TMPV": 400.0,
    "SBIN": 790.0,
    "BHARTIARTL": 1650.0,
    "ITC": 490.0,
    "KOTAKBANK": 1810.0,
    "LT": 3650.0
}

_CANDLE_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="candles")
logger = logging.getLogger("stockgpt.market_data")

# NSE's official list of every listed equity (updated by NSE daily). The bundled nse_symbols.csv is only a
# snapshot, so newer listings (e.g. SPICEJET, which moved to NSE in 2024) are merged in from here at runtime.
NSE_EQUITY_LIST_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
_SYMBOL_RE = re.compile(r"^[A-Z0-9&-]{2,20}$")


class MarketDataProvider:
    def __init__(self):
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._last_fetch_time: Dict[str, float] = {}
        self._cache_ttl = 5.0  # 5-second cache for REST queries to prevent rate-limits
        self._simulated_ticks: Dict[str, float] = {}
        self._nse_symbols_catalog: List[Dict[str, str]] = []
        self._load_nse_catalog()

    def _load_nse_catalog(self):
        """Loads all NSE listed symbols and company names for fast autocomplete and search."""
        catalog = []
        seen = set()
        csv_path = os.path.join(os.path.dirname(__file__), "nse_symbols.csv")
        if os.path.exists(csv_path):
            try:
                with open(csv_path, mode="r", encoding="utf-8") as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        sym = (row.get("SYMBOL") or "").strip().upper()
                        name = (row.get("NAME OF COMPANY") or sym).strip()
                        if sym and sym not in seen:
                            seen.add(sym)
                            catalog.append({
                                "symbol": sym,
                                "name": name,
                                "exchange": "NSE"
                            })
            except Exception as e:
                print(f"Error loading NSE CSV catalog: {e}")

        # Ensure top default stocks are included
        for sym, _ in NSE_DEFAULT_BASE_PRICES.items():
            if sym not in seen:
                seen.add(sym)
                catalog.append({
                    "symbol": sym,
                    "name": f"{sym} Limited",
                    "exchange": "NSE"
                })

        self._nse_symbols_catalog = catalog
        self._yahoo_symbol_checks: Dict[str, bool] = {}

    @staticmethod
    def _catalog_rows(text: str) -> List[Dict[str, str]]:
        rows = []
        for raw in csv.DictReader(io.StringIO(text)):
            row = {(k or "").strip().upper(): (v or "").strip() for k, v in raw.items()}
            sym = row.get("SYMBOL", "").upper()
            if sym:
                rows.append({"symbol": sym, "name": row.get("NAME OF COMPANY") or sym, "exchange": "NSE"})
        return rows

    def refresh_nse_catalog(self) -> int:
        """Merges NSE's current equity list into the search catalog. Returns how many symbols were added."""
        resp = requests.get(NSE_EQUITY_LIST_URL, timeout=20, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                          "Chrome/124.0 Safari/537.36",
            "Accept": "text/csv,text/plain,*/*",
        })
        resp.raise_for_status()
        rows = self._catalog_rows(resp.text)
        if len(rows) < 1000:      # not the real list (blocked / error page): keep what we have
            raise ValueError(f"NSE equity list looked incomplete ({len(rows)} rows)")
        known = {item["symbol"] for item in self._nse_symbols_catalog}
        new_items = [r for r in rows if r["symbol"] not in known]
        if new_items:
            self._nse_symbols_catalog = self._nse_symbols_catalog + new_items   # swap in one step (readers see either)
            try:   # keep the bundled file current too (other services read it at startup)
                csv_path = os.path.join(os.path.dirname(__file__), "nse_symbols.csv")
                with open(csv_path, "w", encoding="utf-8", newline="") as f:
                    f.write(resp.text)
            except Exception:
                pass
        return len(new_items)

    def start_catalog_refresh(self, interval_seconds: int = 24 * 3600) -> None:
        """Background: refresh the NSE symbol list now and then once a day."""
        def loop():
            while True:
                try:
                    added = self.refresh_nse_catalog()
                    logger.warning(f"NSE symbol list refreshed: {added} new listings added")
                except Exception as e:
                    logger.warning(f"NSE symbol list refresh failed (using bundled list): {e}")
                time.sleep(interval_seconds)
        threading.Thread(target=loop, name="nse-catalog", daemon=True).start()

    def _lookup_unlisted_symbol(self, q: str) -> Optional[Dict[str, str]]:
        """A symbol missing from the catalog may still be a real NSE listing: confirm it with Yahoo (cached)."""
        if not _SYMBOL_RE.match(q) or q in INDICES:
            return None
        if q not in self._yahoo_symbol_checks:
            if len(self._yahoo_symbol_checks) > 5000:
                self._yahoo_symbol_checks.clear()
            self._yahoo_symbol_checks[q] = self.is_valid_nse_symbol(q)
        if not self._yahoo_symbol_checks[q]:
            return None
        item = {"symbol": q, "name": q, "exchange": "NSE"}
        if all(i["symbol"] != q for i in self._nse_symbols_catalog):
            self._nse_symbols_catalog = self._nse_symbols_catalog + [item]
        return item

    def search_symbols(self, query: str, limit: int = 15) -> List[Dict[str, str]]:
        """
        TradingView-style symbol search:
        Matches stocks where symbol or name starts with query, or contains query.
        Exact/prefix matches on symbol come first.
        """
        q = query.strip().upper()
        if not q:
            headline = [catalog_item(s) for s in ("NIFTY50", "BANKNIFTY", "SENSEX")]
            return (headline + self._nse_symbols_catalog)[:limit]

        index_hits = search_indices(q)

        exact_matches = []
        prefix_sym_matches = []
        prefix_name_matches = []
        contains_sym_matches = []
        contains_name_matches = []

        for item in self._nse_symbols_catalog:
            sym = item["symbol"]
            name_upper = item["name"].upper()

            if sym == q:
                exact_matches.append(item)
            elif sym.startswith(q):
                prefix_sym_matches.append(item)
            elif name_upper.startswith(q):
                prefix_name_matches.append(item)
            elif q in sym:
                contains_sym_matches.append(item)
            elif q in name_upper:
                contains_name_matches.append(item)

        if not (exact_matches or index_hits or prefix_sym_matches or prefix_name_matches
                or contains_sym_matches or contains_name_matches) and len(q) >= 3:
            found = self._lookup_unlisted_symbol(q)
            if found:
                exact_matches.append(found)

        # An exact stock symbol beats an index alias (e.g. "IT" vs NIFTY IT is fine, "ITC" stays first)
        results = (
            exact_matches +
            index_hits +
            prefix_sym_matches +
            prefix_name_matches +
            contains_sym_matches +
            contains_name_matches
        )

        for r in results:
            r.setdefault("type", "EQUITY")
            r.setdefault("tradable", True)
        return results[:limit]

    def is_index(self, symbol: str) -> bool:
        return is_index(symbol)

    def _normalize_symbol(self, symbol: str) -> str:
        idx = resolve_index(symbol)
        if idx:
            return idx
        return current_symbol(symbol)

    def is_valid_nse_symbol(self, symbol: str) -> bool:
        """
        Validates if symbol is registered on the National Stock Exchange of India (NSE).
        Checks built-in NSE list first, then queries yfinance for {symbol}.NS.
        Rejects non-NSE symbols (e.g. NYSE/NASDAQ symbols like AAPL, TSLA, MSFT).
        """
        clean_sym = self._normalize_symbol(symbol)
        if clean_sym in NSE_DEFAULT_BASE_PRICES or clean_sym in INDICES:
            return True
        try:
            ticker = yf.Ticker(yahoo_ticker(clean_sym))
            hist = ticker.history(period="1d", timeout=3)
            return not hist.empty
        except Exception:
            return False

    def is_market_open(self) -> bool:
        """
        NSE trading hours: 09:15 to 15:30 IST, Monday (0) to Friday (4).
        """
        # One source of truth for the session (includes NSE trading holidays): market_clock
        import market_clock
        return market_clock.is_market_open()

    def _fetch_quote_fields(self, symbols: List[str]) -> Dict[str, Dict[str, Any]]:
        """{symbol: {ltp, prev_close, open, high, low, volume}} for many symbols in one Yahoo request."""
        import yahoo_quotes
        t2s = {yahoo_ticker(s): s for s in symbols}
        out: Dict[str, Dict[str, Any]] = {}
        for q in yahoo_quotes.fetch(list(t2s)):
            sym = t2s.get(q.get("symbol"))
            f = yahoo_quotes.price_fields(q)
            if sym and f["ltp"]:
                out[sym] = f
        return out

    def _history_quote_fields(self, symbol: str) -> Dict[str, Any]:
        """Fallback from daily bars. 5 days so the previous close is a real previous session even after a weekend
        or holiday (with 2 days a single returned bar used to make 'previous close' equal today's open)."""
        hist = yf.Ticker(yahoo_ticker(symbol)).history(period="5d", timeout=4)
        if hist is None or hist.empty:
            return {}
        hist = hist.dropna(subset=["Close"])
        if hist.empty:
            return {}
        last = hist.iloc[-1]
        prev = float(hist.iloc[-2]["Close"]) if len(hist) > 1 else None
        return {"ltp": float(last["Close"]), "prev_close": prev, "open": float(last["Open"]), "high": float(last["High"]),
                "low": float(last["Low"]), "volume": int(last["Volume"] or 0)}

    def _store_quote(self, clean_sym: str, f: Dict[str, Any], now: float) -> Dict[str, Any]:
        ltp = round(float(f["ltp"]), 2)
        prev_close = round(float(f["prev_close"]), 2) if f.get("prev_close") else ltp
        open_price = round(float(f["open"]), 2) if f.get("open") else ltp
        day_high = round(float(f["high"]), 2) if f.get("high") else max(ltp, open_price)
        day_low = round(float(f["low"]), 2) if f.get("low") else min(ltp, open_price)
        change = round(ltp - prev_close, 2)
        change_pct = round((change / prev_close) * 100, 2) if prev_close > 0 else 0.0
        quote = {
            "symbol": clean_sym,
            "ltp": ltp,
            "prev_close": prev_close,
            "open": open_price,
            "high": day_high,
            "low": day_low,
            "change": change,
            "change_percent": change_pct,
            "volume": int(f.get("volume") or 0),
            "timestamp": int(now),
            "is_simulated": False,
            "is_index": clean_sym in INDICES,
            "tradable": clean_sym not in INDICES,
        }
        self._cache[clean_sym] = quote
        self._last_fetch_time[clean_sym] = now
        self._simulated_ticks[clean_sym] = ltp
        return quote

    def get_live_quotes(self, symbols, allow_simulation: bool = False) -> Dict[str, Dict[str, Any]]:
        """Quotes for many symbols with ONE Yahoo request (per ~150) instead of one per symbol. Fresh cached quotes
        are reused; anything the batch misses goes through get_live_quote's per-symbol fallbacks."""
        now = time.time()
        clean = list(dict.fromkeys(self._normalize_symbol(str(s)) for s in symbols if s))
        stale = [s for s in clean if not (s in self._cache and now - self._last_fetch_time.get(s, 0) < self._cache_ttl)]
        if stale:
            try:
                for sym, f in self._fetch_quote_fields(stale).items():
                    self._store_quote(sym, f, now)
            except Exception as e:
                logger.info("Batched quotes failed (%s); using per-symbol fallback", str(e)[:120])
        return {s: self.get_live_quote(s, allow_simulation) for s in clean}

    def get_live_quote(self, symbol: str, allow_simulation: bool = False) -> Dict[str, Any]:
        """
        Fetches live quote for an NSE stock.
        Returns: { symbol, ltp, open, high, low, close, change, change_percent, volume, timestamp, is_simulated }
        When market is closed, returns authentic closing quote without simulation or artificial drift.
        """
        clean_sym = self._normalize_symbol(symbol)
        now = time.time()

        # Check cache
        if clean_sym in self._cache and (now - self._last_fetch_time.get(clean_sym, 0) < self._cache_ttl):
            cached = self._cache[clean_sym]
            if allow_simulation and self.is_market_open():
                return self._apply_micro_tick(clean_sym, cached)
            return cached

        # Fetch from Yahoo Finance: the batched quote endpoint first (yahoo_quotes.py), the chart endpoint as the
        # fallback. (Ticker.fast_info is deprecated in yfinance 1.x: one request and one warning per call.)
        try:
            fields = {}
            try:
                fields = self._fetch_quote_fields([clean_sym]).get(clean_sym) or {}
            except Exception as e:
                logger.debug("Batched quote for %s failed: %s", clean_sym, e)
            if not fields.get("ltp"):
                fields = self._history_quote_fields(clean_sym)
            if not fields.get("ltp"):
                raise ValueError("No price data returned from ticker")
            quote = self._store_quote(clean_sym, fields, now)
            if allow_simulation and self.is_market_open():
                return self._apply_micro_tick(clean_sym, quote)
            return quote

        except Exception:
            # A failed Yahoo call must not replace a real price with a placeholder: reuse the last good quote
            # (marked stale) so the watchlist and chart don't flash N/A or a made-up number for one tick
            if clean_sym in self._cache and now - self._last_fetch_time.get(clean_sym, 0) <= 120:
                stale = dict(self._cache[clean_sym])
                stale["stale"] = True
                return stale
            # No real price yet: placeholder that the UI shows as N/A and orders refuse
            base_price = NSE_DEFAULT_BASE_PRICES.get(clean_sym, 1000.0)
            if clean_sym not in self._simulated_ticks:
                self._simulated_ticks[clean_sym] = base_price

            current_sim_price = self._simulated_ticks[clean_sym]
            change = round(current_sim_price - base_price, 2)
            change_pct = round((change / base_price) * 100, 2)

            fallback_quote = {
                "symbol": clean_sym,
                "ltp": current_sim_price,
                "prev_close": base_price,
                "open": base_price,
                "high": max(base_price, current_sim_price),
                "low": min(base_price, current_sim_price),
                "change": change,
                "change_percent": change_pct,
                "volume": 0,
                "timestamp": int(now),
                "is_simulated": True,
                "price_unavailable": True,  # placeholder price: never trade on it
                "is_index": clean_sym in INDICES,
                "tradable": clean_sym not in INDICES,
            }
            return fallback_quote

    def _apply_micro_tick(self, symbol: str, quote: Dict[str, Any]) -> Dict[str, Any]:
        """
        Creates micro price variation for active testing ONLY when market is open.
        When market is closed, this returns the authentic quote directly with zero drift.
        """
        if not self.is_market_open():
            return quote
        current = self._simulated_ticks.get(symbol, quote["ltp"])
        # Random step between -0.15% and +0.15%
        delta_pct = (random.random() - 0.495) * 0.003
        new_price = round(max(1.0, current * (1 + delta_pct)), 2)
        self._simulated_ticks[symbol] = new_price

        q = dict(quote)
        q["ltp"] = new_price
        q["high"] = max(q["high"], new_price)
        q["low"] = min(q["low"], new_price)
        q["change"] = round(new_price - q["prev_close"], 2)
        q["change_percent"] = round((q["change"] / q["prev_close"]) * 100, 2) if q["prev_close"] > 0 else 0.0
        q["timestamp"] = int(time.time())
        q["is_simulated"] = True
        return q

    _CANDLE_TTL = {"1m": 20, "2m": 30, "5m": 60, "15m": 120, "30m": 180, "1h": 300, "2h": 300, "4h": 600, "1d": 900, "1wk": 3600,
                   "1mo": 3600, "1y": 3600}
    # Short Yahoo window used to top up an already-cached series (instead of re-downloading 7-60 days)
    _INCREMENTAL_PERIOD = {"1m": "1d", "5m": "5d", "15m": "5d", "1h": "5d", "1d": "5d"}

    # Per-thread "were the last candles simulated?" flag: callers read it right after their own call, so it must
    # not be overwritten by another request running at the same moment.
    _tl = threading.local()

    @property
    def _last_candles_synthetic(self) -> bool:
        return getattr(self._tl, "synthetic", False)

    @_last_candles_synthetic.setter
    def _last_candles_synthetic(self, v: bool) -> None:
        self._tl.synthetic = bool(v)

    def _candle_state(self):
        if not hasattr(self, "_candle_cache"):
            self._candle_cache: Dict[tuple, tuple] = {}
        if not hasattr(self, "_candle_lock"):
            self._candle_lock = threading.Lock()
            self._candle_inflight: Dict[tuple, threading.Event] = {}
        return self._candle_cache

    def get_historical_candles(self, symbol: str, interval: str = "5m", period: str = "5d",
                               allow_stale: bool = False) -> List[Dict[str, Any]]:
        """Cached candles.

        * fresh cache (within the interval's TTL): returned immediately
        * expired cache: topped up with a short Yahoo window (1-5 days) merged into the cached series, not a full
          re-download; with allow_stale=True (the chart) the cached series is returned at once and topped up in
          the background (stale-while-revalidate)
        * nothing cached: full fetch; identical concurrent requests share one download
        """
        cache = self._candle_state()
        key = (self._normalize_symbol(symbol), interval, period)
        hit = cache.get(key)
        if hit and time.time() - hit[0] < self._CANDLE_TTL.get(interval, 120):
            self._last_candles_synthetic = False
            return list(hit[1])
        if hit and allow_stale:
            self._refresh_async(key, symbol, interval, period)
            self._last_candles_synthetic = False
            return list(hit[1])
        return list(self._refresh_candles(key, symbol, interval, period))

    def _refresh_async(self, key, symbol, interval, period) -> None:
        with self._candle_lock:
            if key in self._candle_inflight:
                return
        _CANDLE_POOL.submit(self._refresh_candles, key, symbol, interval, period)

    def _refresh_candles(self, key, symbol, interval, period) -> List[Dict[str, Any]]:
        cache = self._candle_state()
        with self._candle_lock:
            ev = self._candle_inflight.get(key)
            owner = ev is None
            if owner:
                ev = self._candle_inflight[key] = threading.Event()
        if not owner:                                   # someone is already fetching exactly this: share it
            ev.wait(30)
            hit = cache.get(key)
            if hit:
                self._last_candles_synthetic = False
                return hit[1]
        try:
            hit = cache.get(key)
            if hit and interval in self._INCREMENTAL_PERIOD:
                candles = self._top_up(key[0], interval, hit[1])
            else:
                candles = self._fetch_historical_candles(symbol, interval, period)
            if candles and not self._last_candles_synthetic:
                with self._candle_lock:
                    cache[key] = (time.time(), candles)
                    if len(cache) > 500:  # bound memory
                        for k in sorted(cache, key=lambda k: cache[k][0])[:100]:
                            cache.pop(k, None)
            elif hit:                                    # Yahoo hiccup: keep serving what we had
                self._last_candles_synthetic = False
                return hit[1]
            return candles
        finally:
            if owner:
                with self._candle_lock:
                    self._candle_inflight.pop(key, None)
                ev.set()

    @staticmethod
    def _merge(base: List[Dict[str, Any]], fresh: List[Dict[str, Any]], cap: int = 0) -> List[Dict[str, Any]]:
        """base + fresh by candle time; fresh wins (the newest bar may still be forming)."""
        if not fresh:
            return list(base)
        first = fresh[0]["time"]
        out = [c for c in base if c["time"] < first] + list(fresh)
        return out[-cap:] if cap and len(out) > cap else out

    def _top_up(self, clean_sym: str, interval: str, cached: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Fetch only the last 1-5 days and merge them into the cached series."""
        import candle_store
        fresh = self._fetch_yahoo_candles(clean_sym, interval, self._INCREMENTAL_PERIOD[interval])
        if not fresh or self._last_candles_synthetic:
            self._last_candles_synthetic = False
            return cached
        if interval in candle_store.STORED_INTERVALS:
            _CANDLE_POOL.submit(candle_store.upsert, clean_sym, interval, fresh)
        return self._merge(cached, fresh, candle_store.MAX_BARS.get(interval, 0) or max(len(cached), len(fresh)))

    # Longest history Yahoo serves per interval (asking for more returns nothing)
    _YAHOO_MAX_PERIOD = {"1m": "7d", "2m": "60d", "5m": "60d", "15m": "60d", "30m": "60d", "1h": "730d",
                         "2h": "730d", "4h": "730d"}
    _PERIOD_DAYS = {"1d": 1, "5d": 5, "7d": 7, "1mo": 31, "60d": 60, "3mo": 92, "6mo": 183, "1y": 365, "2y": 730,
                    "730d": 730, "5y": 1826, "10y": 3652, "max": 100000}

    def _fetch_historical_candles(self, symbol: str, interval: str = "5m", period: str = "5d") -> List[Dict[str, Any]]:
        """Fresh Yahoo window merged into the stored candle history (1m/5m/15m), so charts show older data plus
        every new candle printed since - far beyond Yahoo's 7-day (1m) / 60-day (5m, 15m) limits."""
        import candle_store
        clean_sym = self._normalize_symbol(symbol)
        fresh = self._fetch_yahoo_candles(clean_sym, interval, period)
        synthetic = self._last_candles_synthetic
        if interval not in candle_store.STORED_INTERVALS:
            return fresh
        stored = candle_store.load(clean_sym, interval)
        if fresh and not synthetic:
            # The database write happens in the background: the chart never waits for it
            _CANDLE_POOL.submit(candle_store.upsert, clean_sym, interval, fresh)
            return self._merge(stored, fresh, candle_store.MAX_BARS.get(interval, 0))
        if stored:
            self._last_candles_synthetic = False
            return stored
        return fresh

    def _fetch_yahoo_candles(
        self,
        symbol: str,
        interval: str = "5m",
        period: str = "5d"
    ) -> List[Dict[str, Any]]:
        """
        Fetches OHLCV historical candle data formatted for TradingView Lightweight Charts:
        Format: [ { "time": 1690000000, "open": 100.0, "high": 105.0, "low": 98.0, "close": 103.0, "volume": 5000 }, ... ]
        Intervals: 1m, 5m, 15m, 1h, 2h, 4h, 1d
        """
        clean_sym = self._normalize_symbol(symbol)
        self._last_candles_synthetic = False
        try:
            ticker = yf.Ticker(yahoo_ticker(clean_sym))

            # For 2h and 4h, fetch 1h data and aggregate
            fetch_interval = interval
            aggregate_hours = 1
            if interval == "2h":
                fetch_interval = "1h"
                aggregate_hours = 2
            elif interval == "4h":
                fetch_interval = "1h"
                aggregate_hours = 4
            elif interval == "1y":
                fetch_interval = "1mo"   # Yahoo has no yearly bars: build them from monthly ones

            # Never ask for more history than Yahoo keeps for this interval (it would return nothing)
            max_period = self._YAHOO_MAX_PERIOD.get(interval)
            if max_period and self._PERIOD_DAYS.get(period, 0) > self._PERIOD_DAYS[max_period]:
                period = max_period
            df = ticker.history(period=period, interval=fetch_interval)

            if df.empty and max_period and period != max_period:
                # e.g. "1m for today" before 09:15 or on a holiday is empty: widen to the full window.
                # (The old code fell back to DAILY candles here, so the 1m chart showed daily bars.)
                df = ticker.history(period=max_period, interval=fetch_interval)

            if df.empty:
                self._last_candles_synthetic = True
                return self._generate_synthetic_candles(clean_sym, count=60, interval=interval)

            # Drop any rows containing NaN in OHLC values (common with current/unfinalized trading days in yfinance)
            df = df.dropna(subset=["Open", "High", "Low", "Close"])

            if df.empty:
                self._last_candles_synthetic = True
                return self._generate_synthetic_candles(clean_sym, count=60, interval=interval)

            raw_candles = []
            for idx, row in df.iterrows():
                t_val = int(idx.timestamp()) if hasattr(idx, "timestamp") else int(time.time())
                raw_candles.append({
                    "time": t_val,
                    "open": round(float(row["Open"]), 2),
                    "high": round(float(row["High"]), 2),
                    "low": round(float(row["Low"]), 2),
                    "close": round(float(row["Close"]), 2),
                    "volume": int(row["Volume"]) if "Volume" in row else 0
                })

            if interval == "1y" and raw_candles:
                ist = timezone(timedelta(hours=5, minutes=30))
                years: Dict[int, Dict[str, Any]] = {}
                for c in raw_candles:
                    y = datetime.fromtimestamp(c["time"], ist).year
                    bar = years.get(y)
                    if bar is None:
                        years[y] = dict(c)
                    else:
                        bar["high"] = max(bar["high"], c["high"])
                        bar["low"] = min(bar["low"], c["low"])
                        bar["close"] = c["close"]
                        bar["volume"] += c["volume"]
                return [years[y] for y in sorted(years)]

            if aggregate_hours > 1 and raw_candles:
                # Build 2h/4h bars from 1h bars per trading day (like TradingView/Kite): buckets restart at each
                # session open, so a candle never mixes the end of one day with the start of the next
                ist = timezone(timedelta(hours=5, minutes=30))
                agg_candles = []

                def flush(bars):
                    for j in range(0, len(bars), aggregate_hours):
                        chunk = bars[j:j + aggregate_hours]
                        agg_candles.append({
                            "time": chunk[0]["time"],
                            "open": chunk[0]["open"],
                            "high": max(c["high"] for c in chunk),
                            "low": min(c["low"] for c in chunk),
                            "close": chunk[-1]["close"],
                            "volume": sum(c["volume"] for c in chunk),
                        })

                day_bars: List[Dict[str, Any]] = []
                current_day = None
                for c in raw_candles:
                    d = datetime.fromtimestamp(c["time"], ist).date()
                    if d != current_day and day_bars:
                        flush(day_bars)
                        day_bars = []
                    current_day = d
                    day_bars.append(c)
                if day_bars:
                    flush(day_bars)
                return agg_candles

            return raw_candles
        except Exception:
            self._last_candles_synthetic = True
            return self._generate_synthetic_candles(clean_sym, count=60, interval=interval)

    def _generate_synthetic_candles(self, symbol: str, count: int = 60, interval: str = "5m") -> List[Dict[str, Any]]:
        """
        Generates realistic candlestick history for testing when offline.
        """
        base = NSE_DEFAULT_BASE_PRICES.get(symbol, 1000.0)
        now = int(time.time())
        step_seconds = 300  # 5 min candles
        candles = []
        current_close = base

        for i in range(count, 0, -1):
            t = now - (i * step_seconds)
            open_p = current_close
            change = (random.random() - 0.49) * (base * 0.005)
            close_p = round(open_p + change, 2)
            high_p = round(max(open_p, close_p) + (random.random() * base * 0.003), 2)
            low_p = round(min(open_p, close_p) - (random.random() * base * 0.003), 2)
            vol = random.randint(10000, 150000)
            candles.append({
                "time": t,
                "open": open_p,
                "high": high_p,
                "low": low_p,
                "close": close_p,
                "volume": vol
            })
            current_close = close_p
        return candles

market_data = MarketDataProvider()
