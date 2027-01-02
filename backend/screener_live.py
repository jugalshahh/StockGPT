"""
Live stock screener (TradingView-style) over every stock listed on NSE.

What it does
* Universe: NSE's official equity list (EQ and BE series, ~2,100 stocks), with index membership (Nifty 50, Next 50,
  Midcap 150, Smallcap 250, Microcap 250, Nifty 500 and sector indices) from NSE's index files.
* History: about three years of daily candles per stock from Yahoo Finance (one batched download at startup and
  every morning, so splits and bonuses are adjusted), cached on disk so a restart is quick.
* Live: during market hours every stock's latest quote (price, open, high, low, volume) is fetched about once a
  minute, ~150 stocks per request, and merged in; after the close the daily bars are re-read for final numbers.
* Every pass recomputes market data (change %, gap %, relative volume, turnover...), performance (1W ... 1Y, YTD),
  52-week range, ~40 technical indicators with TradingView's formulas, technical ratings, crossover ages, candle
  patterns, live market cap and the large/mid/small/micro cap bucket (by market-cap rank, SEBI style).
* Fundamentals (valuation, profitability, dividends, analyst data) come from the fundamentals table and are
  re-based on the live price (P/E, P/B, P/S, dividend yield, earnings yield).

Yahoo's NSE data is usually up to ~15 minutes behind the exchange. Nothing here places trades.
"""
import csv
import io
import json
import logging
import math
import os
import pickle
import threading
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import requests

import screener_indicators as si

logger = logging.getLogger("stockgpt.screener")

IST = timezone(timedelta(hours=5, minutes=30))
CRORE = 1e7
NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "text/csv,text/plain,*/*",
}
EQUITY_LIST_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
INDEX_URL = "https://nsearchives.nseindia.com/content/indices/{}"
INDEX_FILES = {                      # display name -> NSE constituent file
    "Nifty 50": "ind_nifty50list.csv",
    "Nifty Next 50": "ind_niftynext50list.csv",
    "Nifty 100": "ind_nifty100list.csv",
    "Nifty 200": "ind_nifty200list.csv",
    "Nifty Midcap 150": "ind_niftymidcap150list.csv",
    "Nifty Smallcap 250": "ind_niftysmallcap250list.csv",
    "Nifty Microcap 250": "ind_niftymicrocap250_list.csv",
    "Nifty 500": "ind_nifty500list.csv",
    "Nifty Bank": "ind_niftybanklist.csv",
    "Nifty IT": "ind_niftyitlist.csv",
    "Nifty Pharma": "ind_niftypharmalist.csv",
    "Nifty Auto": "ind_niftyautolist.csv",
    "Nifty FMCG": "ind_niftyfmcglist.csv",
    "Nifty Metal": "ind_niftymetallist.csv",
    "Nifty Realty": "ind_niftyrealtylist.csv",
    "Nifty Energy": "ind_niftyenergylist.csv",
    "Nifty PSU Bank": "ind_niftypsubanklist.csv",
    "Nifty Financial Services": "ind_niftyfinancelist.csv",
    "Nifty Media": "ind_niftymedialist.csv",
}
SERIES = {"EQ", "BE"}
CACHE_DIR = os.environ.get("SCREENER_CACHE_DIR", "/tmp")
HIST_CACHE = os.path.join(CACHE_DIR, "screener_history.pkl")
UNIVERSE_CACHE = os.path.join(CACHE_DIR, "screener_universe.json")
BATCH = int(os.environ.get("SCREENER_BATCH", "100"))
LIVE_INTERVAL = int(os.environ.get("SCREENER_LIVE_INTERVAL", "60"))
HISTORY_YEARS = 3
BUCKETS = (("Large cap", 100), ("Mid cap", 250), ("Small cap", 500), ("Micro cap", 10 ** 9))

# ------------------------------------------------------------------ field catalogue
# key -> (label, unit, group, kind). kind: num | pct | cr | vol | int | text | bool | list | date
F = {}


def _f(group, kind, *items):
    for key, label, unit in items:
        F[key] = (label, unit, group, kind)


_f("Market data", "num", ("price", "Price", "₹"), ("chg", "Change", "₹"), ("open", "Open", "₹"), ("high", "High", "₹"),
   ("low", "Low", "₹"), ("prev_close", "Previous close", "₹"), ("high_52w", "52W high", "₹"), ("low_52w", "52W low", "₹"))
_f("Market data", "pct", ("chg_pct", "Change %", "%"), ("gap_pct", "Gap %", "%"), ("chg_from_open_pct", "Change from open %", "%"),
   ("day_range_pct", "Day range %", "%"), ("from_high_pct", "Below 52W high", "%"), ("from_low_pct", "Above 52W low", "%"),
   ("vol_chg_pct", "Volume change %", "%"))
_f("Market data", "vol", ("volume", "Volume", ""), ("avg_vol_10", "Avg volume (10D)", ""), ("avg_vol_30", "Avg volume (30D)", ""),
   ("avg_vol_60", "Avg volume (60D)", ""))
_f("Market data", "num", ("rel_vol", "Relative volume", "x"), ("beta", "Beta", ""))
_f("Market data", "cr", ("turnover_cr", "Turnover (price × volume)", "₹ Cr"), ("market_cap_cr", "Market cap", "₹ Cr"))
_f("Market data", "int", ("cap_rank", "Market-cap rank", "#"))
_f("Market data", "bool", ("new_high_52w", "New 52W high today", ""), ("new_low_52w", "New 52W low today", ""))
_f("Performance", "pct", ("perf_1w", "Perf % 1W", "%"), ("perf_1m", "Perf % 1M", "%"), ("perf_3m", "Perf % 3M", "%"),
   ("perf_6m", "Perf % 6M", "%"), ("perf_ytd", "Perf % YTD", "%"), ("perf_1y", "Perf % 1Y", "%"), ("perf_2y", "Perf % 2Y", "%"),
   ("volatility_1w", "Volatility 1W", "%"), ("volatility_1m", "Volatility 1M", "%"))
_f("Technicals", "num", ("rating_all", "Technical rating", ""), ("rating_ma", "MA rating", ""), ("rating_osc", "Oscillators rating", ""),
   ("rsi_14", "RSI (14)", ""), ("rsi_7", "RSI (7)", ""), ("macd", "MACD (12,26)", ""), ("macd_signal", "MACD signal (9)", ""),
   ("macd_hist", "MACD histogram", ""), ("sma_10", "SMA 10", "₹"), ("sma_20", "SMA 20", "₹"), ("sma_30", "SMA 30", "₹"),
   ("sma_50", "SMA 50", "₹"), ("sma_100", "SMA 100", "₹"), ("sma_200", "SMA 200", "₹"), ("ema_10", "EMA 10", "₹"),
   ("ema_20", "EMA 20", "₹"), ("ema_30", "EMA 30", "₹"), ("ema_50", "EMA 50", "₹"), ("ema_100", "EMA 100", "₹"),
   ("ema_200", "EMA 200", "₹"), ("vwma_20", "VWMA 20", "₹"), ("hma_9", "Hull MA 9", "₹"), ("atr_14", "ATR (14)", "₹"),
   ("adx_14", "ADX (14)", ""), ("plus_di", "+DI (14)", ""), ("minus_di", "−DI (14)", ""), ("stoch_k", "Stoch %K (14,3,3)", ""),
   ("stoch_d", "Stoch %D (14,3,3)", ""), ("stochrsi_k", "Stoch RSI %K", ""), ("stochrsi_d", "Stoch RSI %D", ""),
   ("cci_20", "CCI (20)", ""), ("willr_14", "Williams %R (14)", ""), ("mom_10", "Momentum (10)", "₹"), ("roc_9", "Rate of change (9)", "%"),
   ("ao", "Awesome oscillator", ""), ("uo", "Ultimate oscillator", ""), ("mfi_14", "Money flow index (14)", ""),
   ("bb_upper", "Bollinger upper (20,2)", "₹"), ("bb_lower", "Bollinger lower (20,2)", "₹"), ("bb_basis", "Bollinger basis (20)", "₹"),
   ("bb_pctb", "Bollinger %B", ""), ("bb_width", "Bollinger width %", "%"), ("donchian_high_20", "Donchian high (20)", "₹"),
   ("donchian_low_20", "Donchian low (20)", "₹"), ("aroon_up", "Aroon up (25)", ""), ("aroon_down", "Aroon down (25)", ""),
   ("bbp", "Bull bear power", ""), ("ichi_conv", "Ichimoku conversion", "₹"), ("ichi_base", "Ichimoku base", "₹"),
   ("atr_pct", "ATR %", "%"))
_f("Technicals", "int", ("golden_cross_days", "Golden cross (days ago)", "days"), ("death_cross_days", "Death cross (days ago)", "days"),
   ("ema_20_50_bull_days", "EMA 20 crossed above 50 (days ago)", "days"),
   ("ema_20_50_bear_days", "EMA 20 crossed below 50 (days ago)", "days"),
   ("macd_bull_days", "MACD bullish cross (days ago)", "days"), ("macd_bear_days", "MACD bearish cross (days ago)", "days"),
   ("above_sma200_days", "Crossed above SMA 200 (days ago)", "days"), ("below_sma200_days", "Crossed below SMA 200 (days ago)", "days"))
_f("Technicals", "text", ("rating_all_label", "Technical rating (label)", ""), ("rating_ma_label", "MA rating (label)", ""),
   ("rating_osc_label", "Oscillators rating (label)", ""))
_f("Technicals", "list", ("patterns", "Candle pattern (today)", ""))
_f("Valuation", "num", ("pe", "P/E", "x"), ("forward_pe", "Forward P/E", "x"), ("pb", "P/B", "x"), ("ps", "P/S", "x"),
   ("peg", "PEG", "x"), ("ev_ebitda", "EV/EBITDA", "x"), ("ev_revenue", "EV/Revenue", "x"))
_f("Valuation", "pct", ("earnings_yield", "Earnings yield", "%"))
_f("Valuation", "cr", ("enterprise_value_cr", "Enterprise value", "₹ Cr"))
_f("Profitability", "pct", ("roe", "ROE", "%"), ("roa", "ROA", "%"), ("roce", "ROCE", "%"), ("gross_margin", "Gross margin", "%"),
   ("operating_margin", "Operating margin", "%"), ("ebitda_margin", "EBITDA margin", "%"), ("profit_margin", "Net margin", "%"),
   ("fcf_margin", "FCF margin", "%"))
_f("Financials", "cr", ("revenue_cr", "Revenue (TTM)", "₹ Cr"), ("net_income_cr", "Net income (TTM)", "₹ Cr"),
   ("ebitda_cr", "EBITDA (TTM)", "₹ Cr"), ("fcf_cr", "Free cash flow", "₹ Cr"), ("total_debt_cr", "Total debt", "₹ Cr"),
   ("total_cash_cr", "Cash", "₹ Cr"), ("net_debt_cr", "Net debt", "₹ Cr"))
_f("Financials", "num", ("eps", "EPS (TTM)", "₹"), ("book_value", "Book value / share", "₹"), ("debt_to_equity", "Debt / Equity", "x"),
   ("current_ratio", "Current ratio", "x"), ("quick_ratio", "Quick ratio", "x"))
_f("Financials", "pct", ("revenue_growth", "Revenue growth (YoY)", "%"), ("earnings_growth", "Earnings growth (YoY)", "%"))
_f("Dividends", "pct", ("dividend_yield", "Dividend yield", "%"), ("payout_ratio", "Payout ratio", "%"))
_f("Dividends", "num", ("dividend_rate", "Dividend / share (annual)", "₹"))
_f("Ownership", "pct", ("promoter_pct", "Promoter holding", "%"), ("institution_pct", "Institutional holding", "%"),
   ("free_float_pct", "Free float", "%"))
_f("Ownership", "num", ("shares_cr", "Shares outstanding", "Cr"))
_f("Security info", "text", ("symbol", "Symbol", ""), ("name", "Company", ""), ("sector", "Sector", ""), ("industry", "Industry", ""),
   ("cap_bucket", "Market-cap category", ""), ("series", "NSE series", ""), ("analyst_rating", "Analyst rating", ""),
   ("next_earnings", "Next earnings date", ""))
_f("Security info", "list", ("indices", "Index", ""))
_f("Security info", "num", ("target_price", "Analyst target price", "₹"), ("analyst_mean", "Analyst score (1 buy – 5 sell)", ""))
_f("Security info", "pct", ("target_upside_pct", "Target upside", "%"))
_f("Security info", "int", ("analyst_count", "Analysts covering", ""), ("days_to_earnings", "Days to earnings", "days"),
   ("employees", "Employees", ""))

SERIES_FIELDS = {"price", "sma_10", "sma_20", "sma_30", "sma_50", "sma_100", "sma_200", "ema_10", "ema_20", "ema_30", "ema_50",
                 "ema_100", "ema_200", "vwma_20", "hma_9", "macd", "macd_signal", "macd_hist", "rsi_14", "rsi_7", "stoch_k",
                 "stoch_d", "stochrsi_k", "stochrsi_d", "cci_20", "willr_14", "mom_10", "roc_9", "ao", "uo", "mfi_14",
                 "bb_upper", "bb_lower", "bb_basis", "bb_pctb", "adx_14", "plus_di", "minus_di", "donchian_high_20",
                 "donchian_low_20", "ichi_conv", "ichi_base", "bbp", "atr_14"}
NUMERIC_KINDS = {"num", "pct", "cr", "vol", "int"}
OPS = {"gt", "gte", "lt", "lte", "between", "not_between", "eq", "in", "not_in", "is_true", "is_false",
       "above", "below", "crosses_above", "crosses_below", "crosses"}


class ScreenerError(Exception):
    pass


# ------------------------------------------------------------------ small helpers

def _now_ist() -> datetime:
    return datetime.now(IST)


def _clean(v):
    """JSON-safe scalar: NaN/inf -> None, numpy -> python, floats rounded."""
    if v is None:
        return None
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return None
        a = abs(f)
        return round(f, 2 if a >= 100 else 3 if a >= 1 else 4)
    return v


def _num(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else f


def _http_csv(url: str, timeout: int = 20) -> List[Dict[str, str]]:
    resp = requests.get(url, timeout=timeout, headers=NSE_HEADERS)
    resp.raise_for_status()
    rows = []
    for raw in csv.DictReader(io.StringIO(resp.text)):
        rows.append({(k or "").strip().upper(): (v or "").strip() for k, v in raw.items()})
    return rows


def bucket_for_rank(rank: Optional[int]) -> str:
    if not rank:
        return ""
    for name, top in BUCKETS:
        if rank <= top:
            return name
    return ""


def cap_ranks(caps: Dict[str, Optional[float]]) -> Dict[str, int]:
    """Rank 1 = biggest market cap (SEBI/AMFI style: 1-100 large, 101-250 mid, 251-500 small, rest micro)."""
    ordered = sorted(((c, s) for s, c in caps.items() if c and c > 0), key=lambda x: -x[0])
    return {s: i + 1 for i, (_, s) in enumerate(ordered)}


# ------------------------------------------------------------------ universe

def load_universe() -> Dict[str, Dict[str, Any]]:
    """{symbol: {name, series, indices: [...], nse_industry}} for every NSE EQ/BE stock (cached on disk)."""
    uni: Dict[str, Dict[str, Any]] = {}
    try:
        for r in _http_csv(EQUITY_LIST_URL):
            sym = (r.get("SYMBOL") or "").upper()
            series = (r.get("SERIES") or "").upper()
            if sym and series in SERIES:
                uni[sym] = {"name": r.get("NAME OF COMPANY") or sym, "series": series, "indices": [], "nse_industry": ""}
        if len(uni) < 1000:
            raise ValueError(f"equity list looked incomplete ({len(uni)} rows)")
    except Exception as e:
        logger.warning("NSE equity list download failed (%s); using cache/catalogue", e)
        uni = {}
        try:
            with open(UNIVERSE_CACHE, encoding="utf-8") as fh:
                cached = json.load(fh)
            uni = {k: {**v, "indices": []} for k, v in cached.items()}
        except Exception:
            try:
                from market_data import market_data
                for item in market_data._nse_symbols_catalog:      # bundled NSE list
                    uni[item["symbol"]] = {"name": item.get("name") or item["symbol"], "series": "EQ", "indices": [],
                                           "nse_industry": ""}
            except Exception as e2:
                logger.error("No NSE universe available: %s", e2)

    def one(item):
        name, fname = item
        try:
            return name, _http_csv(INDEX_URL.format(fname), timeout=15)
        except Exception as e:
            logger.info("Index list %s unavailable: %s", name, e)
            return name, []

    with ThreadPoolExecutor(max_workers=6) as pool:
        for name, rows in pool.map(one, INDEX_FILES.items()):
            for r in rows:
                sym = (r.get("SYMBOL") or "").upper()
                if not sym:
                    continue
                if sym not in uni:
                    uni[sym] = {"name": r.get("COMPANY NAME") or sym, "series": (r.get("SERIES") or "EQ"), "indices": [],
                                "nse_industry": ""}
                uni[sym]["indices"].append(name)
                if r.get("INDUSTRY") and not uni[sym].get("nse_industry"):
                    uni[sym]["nse_industry"] = r["INDUSTRY"]
    try:
        with open(UNIVERSE_CACHE, "w", encoding="utf-8") as fh:
            json.dump(uni, fh)
    except Exception:
        pass
    return uni


# ------------------------------------------------------------------ Yahoo downloads

def _yahoo(sym: str) -> str:
    try:
        from indices import yahoo_ticker
        return yahoo_ticker(sym)
    except Exception:
        return f"{sym}.NS"


def _normalise_frame(df: pd.DataFrame, ticker_to_sym: Dict[str, str]) -> Dict[str, pd.DataFrame]:
    """yf.download output -> {field: DataFrame(dates x symbols)} for Open/High/Low/Close/Volume."""
    out = {}
    if df is None or df.empty:
        return out
    idx = pd.to_datetime(df.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_convert("Asia/Kolkata").tz_localize(None)
    idx = idx.normalize()
    df = df.copy()
    df.index = idx
    df = df[~df.index.duplicated(keep="last")]
    for field in ("Open", "High", "Low", "Close", "Volume"):
        if isinstance(df.columns, pd.MultiIndex):
            lv0 = df.columns.get_level_values(0)
            lv1 = df.columns.get_level_values(1)
            if field in set(lv0):
                sub = df[field]
            elif field in set(lv1):
                sub = df.xs(field, axis=1, level=1)
            else:
                continue
        else:
            if field not in df.columns or len(ticker_to_sym) != 1:
                continue
            sub = df[[field]]
            sub.columns = list(ticker_to_sym.keys())
        sub = sub.rename(columns=lambda t: ticker_to_sym.get(t, t))
        out[field.lower()] = sub.apply(pd.to_numeric, errors="coerce")
    return out


# When Yahoo last throttled a history download. Yahoo rate-limits per IP across all its endpoints, so a big history
# download that keeps going while throttled also starves the live quotes (watchlist prices showed N/A for a while
# after restarts): history downloads stop at the first sign of throttling and retry later with a growing wait.
LAST_THROTTLE = {"at": 0.0}


def yahoo_busy(within: float = 600.0) -> bool:
    """True while Yahoo is (or recently was) throttling us: live quotes backing off, or a history batch came back empty."""
    try:
        import yahoo_quotes
        if time.time() < yahoo_quotes._state.get("backoff_until", 0.0):
            return True
    except Exception:
        pass
    return time.time() - LAST_THROTTLE["at"] < within


def download(symbols: List[str], start: Optional[date] = None, period: Optional[str] = None, batch: int = 0,
             threads: int = 8, pause: float = 0.5, stop_on_throttle: bool = False) -> Dict[str, pd.DataFrame]:
    """Batched daily candles for many symbols. Failed tickers simply come back empty (NaN). With stop_on_throttle
    the download ends early (keeping what arrived) once a whole batch comes back empty or Yahoo says "too many"."""
    import yfinance as yf
    batch = batch or BATCH
    frames: Dict[str, List[pd.DataFrame]] = {k: [] for k in ("open", "high", "low", "close", "volume")}
    stopped = False
    for i in range(0, len(symbols), batch):
        chunk = symbols[i:i + batch]
        t2s = {_yahoo(s): s for s in chunk}
        for attempt in range(3):
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    kw = dict(interval="1d", auto_adjust=False, actions=False, progress=False, threads=threads,
                              group_by="column", timeout=20)
                    if start is not None:
                        kw["start"] = start.isoformat()
                    else:
                        kw["period"] = period or "5d"
                    df = yf.download(list(t2s.keys()), **kw)
                part = _normalise_frame(df, t2s)
                for k, v in part.items():
                    frames[k].append(v)
                c = part.get("close")
                if len(chunk) >= 10 and (c is None or c.empty or int((c.notna().sum() > 0).sum()) == 0):
                    LAST_THROTTLE["at"] = time.time()      # a whole batch came back empty: Yahoo is throttling
                    stopped = stop_on_throttle
                break
            except Exception as e:
                msg = str(e)
                throttled = "Rate" in type(e).__name__ or "Too Many" in msg or "429" in msg
                if throttled:
                    LAST_THROTTLE["at"] = time.time()
                    if stop_on_throttle:
                        stopped = True
                        break
                wait = 30 if throttled else 3
                logger.warning("Yahoo batch %s-%s failed (%s), retry in %ss", i, i + len(chunk), msg[:120], wait)
                time.sleep(wait)
        if stopped:
            logger.warning("Yahoo is rate-limiting: history download paused so live prices keep working")
            break
        time.sleep(pause)                                # be gentle with Yahoo
    out = {}
    for k, parts in frames.items():
        if parts:
            df = pd.concat(parts, axis=1)
            df = df.loc[:, ~df.columns.duplicated(keep="last")].sort_index()
            out[k] = df
    return out


def merge_frames(base: Dict[str, pd.DataFrame], fresh: Dict[str, pd.DataFrame]) -> Dict[str, pd.DataFrame]:
    """Overlay fresh bars on the history (fresh values win where present)."""
    if not base:
        return fresh
    out = {}
    for k in ("open", "high", "low", "close", "volume"):
        b, f = base.get(k), fresh.get(k)
        if f is None or f.empty:
            out[k] = b
        elif b is None or b.empty:
            out[k] = f
        else:
            out[k] = f.combine_first(b).sort_index()
    return out


# ------------------------------------------------------------------ computation

def _ref_index(dates: pd.DatetimeIndex, target: pd.Timestamp) -> int:
    """Row of the last bar on or before `target` (-1 when history doesn't reach back that far)."""
    i = int(dates.searchsorted(target, side="right")) - 1
    return i if i >= 0 else -1


def compute_table(frames: Dict[str, pd.DataFrame]) -> Dict[str, Dict[str, Any]]:
    """Per-symbol market data, performance and technicals from daily candles. Pure function (unit-tested)."""
    close = frames.get("close")
    if close is None or close.empty:
        return {}
    syms = list(close.columns)
    dates = close.index
    align = lambda k: frames[k].reindex(index=dates, columns=syms)        # noqa: E731
    o_raw, h_raw, l_raw, v_raw = align("open"), align("high"), align("low"), align("volume")
    c_raw = close
    # A bar with a close but a missing O/H/L (Yahoo does this on thin days) uses the close
    o_raw = o_raw.fillna(c_raw)
    h_raw = h_raw.fillna(c_raw)
    l_raw = l_raw.fillna(c_raw)
    C, O, H, L, V = (x.to_numpy(dtype=float) for x in (c_raw, o_raw, h_raw, l_raw, v_raw))
    T, N = C.shape

    # Per stock: its own last traded bar and the one before (a stock that didn't trade today keeps its last day)
    valid = ~np.isnan(C)
    has = valid.any(axis=0)
    last_i = np.where(has, T - 1 - np.argmax(valid[::-1], axis=0), -1)
    prev_valid = valid.copy()
    prev_valid[last_i[has], np.where(has)[0]] = False
    prev_valid &= np.arange(T)[:, None] < last_i[None, :]
    has_prev = prev_valid.any(axis=0)
    prev_i = np.where(has_prev, T - 1 - np.argmax(prev_valid[::-1], axis=0), -1)
    cols = np.arange(N)

    def at(A, idx):
        return np.where(idx >= 0, A[np.clip(idx, 0, T - 1), cols], np.nan)

    price, opn, hi, lo, vol = at(C, last_i), at(O, last_i), at(H, last_i), at(L, last_i), at(V, last_i)
    pc = at(C, prev_i)
    pvol = at(V, prev_i)

    # Indicators on forward-filled candles (a suspended day repeats the last close, volume 0)
    Cf = c_raw.ffill().to_numpy(dtype=float)
    Of = o_raw.where(valid, Cf).to_numpy(dtype=float)
    Hf = h_raw.where(valid, Cf).to_numpy(dtype=float)
    Lf = l_raw.where(valid, Cf).to_numpy(dtype=float)
    Vf = np.where(valid, np.nan_to_num(V), 0.0)
    Vf = np.where(np.isnan(Cf), np.nan, Vf)
    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        ind = si.compute_all(Of, Hf, Lf, Cf, Vf)

        # average volumes over the sessions before the last bar (TradingView's relative volume baseline)
        def avg_vol(n):
            outv = np.full(N, np.nan)
            for j in range(N):
                e = last_i[j]
                if e <= 0:
                    continue
                w = V[max(0, e - n):e, j]
                w = w[~np.isnan(w)]
                if len(w) >= max(1, n // 2):
                    outv[j] = w.mean()
            return outv

        av10, av30, av60 = avg_vol(10), avg_vol(30), avg_vol(60)
        last_date = dates[-1]
        year_ago = last_date - pd.DateOffset(years=1)
        win52 = dates > year_ago
        H52 = np.where(win52[:, None], H, np.nan)
        L52 = np.where(win52[:, None], L, np.nan)
        high52 = si.nanmax0(H52)
        low52 = si.nanmin0(L52)
        prior52_h = si.nanmax0(np.where((win52 & (np.arange(T) < T - 1))[:, None], H, np.nan))
        prior52_l = si.nanmin0(np.where((win52 & (np.arange(T) < T - 1))[:, None], L, np.nan))
        today_row = last_i == T - 1

        perf_ref = {
            "perf_1w": last_date - pd.Timedelta(days=7),
            "perf_1m": last_date - pd.DateOffset(months=1),
            "perf_3m": last_date - pd.DateOffset(months=3),
            "perf_6m": last_date - pd.DateOffset(months=6),
            "perf_1y": last_date - pd.DateOffset(years=1),
            "perf_2y": last_date - pd.DateOffset(years=2),
            "perf_ytd": pd.Timestamp(last_date.year, 1, 1) - pd.Timedelta(days=1),
        }
        perf = {}
        for k, tgt in perf_ref.items():
            ri = _ref_index(dates, tgt)
            if ri < 0 or (k == "perf_2y" and dates[0] > tgt + pd.Timedelta(days=7)):
                perf[k] = np.full(N, np.nan)
                continue
            ref = Cf[ri]
            first_ok = np.argmax(valid, axis=0)          # stock listed after the reference date -> no value
            perf[k] = np.where(first_ok <= ri, (price / ref - 1) * 100, np.nan)

        chg = price - pc
        chg_pct = chg / pc * 100
        res = {
            "price": price, "open": opn, "high": hi, "low": lo, "prev_close": pc, "chg": chg, "chg_pct": chg_pct,
            "gap_pct": (opn - pc) / pc * 100, "chg_from_open_pct": (price - opn) / opn * 100,
            "day_range_pct": (hi - lo) / pc * 100, "volume": vol, "avg_vol_10": av10, "avg_vol_30": av30,
            "avg_vol_60": av60, "rel_vol": vol / av10, "vol_chg_pct": (vol / pvol - 1) * 100,
            "turnover_cr": price * vol / CRORE, "high_52w": high52, "low_52w": low52,
            "from_high_pct": (1 - price / high52) * 100, "from_low_pct": (price / low52 - 1) * 100,
            "atr_pct": ind["atr_14"] / price * 100,
            **perf,
        }
    skip = {"_prev", "_patterns", "price"}
    table: Dict[str, Dict[str, Any]] = {}
    prev = ind["_prev"]
    pats = ind["_patterns"]
    for j, s in enumerate(syms):
        if not has[j]:
            continue
        row = {k: _clean(v[j]) for k, v in res.items()}
        for k, v in ind.items():
            if k not in skip:
                row[k] = _clean(v[j])
        for k in ("golden_cross_days", "death_cross_days", "ema_20_50_bull_days", "ema_20_50_bear_days", "macd_bull_days",
                  "macd_bear_days", "above_sma200_days", "below_sma200_days"):
            if row.get(k) is not None:
                row[k] = int(row[k])
        for k in ("rating_all", "rating_ma", "rating_osc"):
            row[k + "_label"] = si.rating_label(row.get(k))
        row["new_high_52w"] = bool(today_row[j] and not np.isnan(prior52_h[j]) and hi[j] > prior52_h[j])
        row["new_low_52w"] = bool(today_row[j] and not np.isnan(prior52_l[j]) and lo[j] < prior52_l[j])
        row["patterns"] = pats[j] if today_row[j] else []
        row["last_trade_date"] = dates[last_i[j]].date().isoformat()
        row["bars"] = int(valid[:, j].sum())
        row["_prev"] = {k: _clean(v[j]) for k, v in prev.items()}
        row["_prev"]["price"] = _clean(pc[j])
        table[s] = row
    return table


_SKIP_COLUMNS = {"detail_json", "summary"}       # large text the screener never shows (statements, profile)


def fundamentals_rows() -> Dict[str, Dict[str, Any]]:
    """Latest fundamentals snapshot per symbol (all rows, not only the Nifty 500), with the extra Yahoo fields.
    Selects only the columns the screener uses: the statements JSON is most of the table's size, and reading it
    every time was most of the database traffic."""
    from sqlmodel import Session, select
    from models import Fundamentals, engine
    cols = [c for c in Fundamentals.__table__.columns if c.name not in _SKIP_COLUMNS]
    out = {}
    with Session(engine) as s:
        for row in s.exec(select(*cols)).all():
            d = dict(zip([c.name for c in cols], row))
            extra = {}
            try:
                extra = json.loads(d.pop("extra_json", "") or "{}")
            except Exception:
                pass
            d["_extra"] = extra
            out[d["symbol"]] = d
    return out


def fundamentals_changed_since(ts: float) -> bool:
    """True when the fundamentals refresher (same process) wrote anything after `ts`. No database query, so the
    screener doesn't keep a serverless Postgres awake re-reading an unchanged table."""
    try:
        import fundamentals
        return getattr(fundamentals, "LAST_WRITE", {}).get("ts", time.time()) > ts
    except Exception:
        return True


def merge_fundamentals(row: Dict[str, Any], f: Optional[Dict[str, Any]], q: Optional[Dict[str, Any]] = None) -> None:
    """Adds valuation/profitability fields, re-based on the live price as TradingView shows them.

    f: fundamentals snapshot (Yahoo company data, refreshed daily); q: fields from the live quote, used when a stock
    has no snapshot yet (EPS, book value, shares, dividend, analyst rating)."""
    f = f or {}
    q = q or {}
    x = f.get("_extra") or {}
    price = row.get("price")
    for k in ("forward_pe", "peg", "roe", "roa", "roce", "profit_margin", "operating_margin", "revenue_growth",
              "earnings_growth", "debt_to_equity", "current_ratio", "beta", "promoter_pct", "institution_pct",
              "revenue_cr", "net_income_cr", "ev_ebitda", "employees"):
        if f.get(k) is not None:
            row[k] = f[k]
    for k in ("gross_margin", "ebitda_margin", "ebitda_cr", "fcf_cr", "total_debt_cr", "total_cash_cr", "quick_ratio",
              "payout_ratio", "target_price", "analyst_mean", "analyst_count", "analyst_rating", "ev_revenue",
              "next_earnings"):
        if x.get(k) is not None:
            row[k] = x[k]
    if not row.get("analyst_rating") and q.get("q_analyst"):
        row["analyst_rating"] = q["q_analyst"]
    if f.get("industry"):
        row["industry"] = f["industry"]
    if (not row.get("name") or row.get("name") == row.get("symbol")) and (f.get("name") or q.get("q_name")):
        row["name"] = f.get("name") or q.get("q_name")
    # shares: Yahoo's count (snapshot, then quote), else implied by the snapshot's market cap and price
    shares = _num(x.get("shares")) or _num(q.get("q_shares"))
    if not shares and f.get("market_cap_cr") and f.get("price"):
        shares = f["market_cap_cr"] * CRORE / f["price"]
    if shares:
        row["shares_cr"] = _clean(shares / CRORE)
        if price:
            row["market_cap_cr"] = _clean(shares * price / CRORE)
    if not row.get("market_cap_cr"):
        row["market_cap_cr"] = f.get("market_cap_cr") or _clean(q.get("q_market_cap_cr"))
    fl = _num(x.get("float_shares"))
    if fl and shares:
        row["free_float_pct"] = _clean(min(100.0, fl / shares * 100))
    eps = _num(f.get("eps")) if f.get("eps") is not None else _num(q.get("q_eps"))
    bv = _num(f.get("book_value")) if f.get("book_value") is not None else _num(q.get("q_book"))
    dr = _num(x.get("dividend_rate")) if x.get("dividend_rate") is not None else _num(q.get("q_div_rate"))
    if eps is not None:
        row["eps"] = eps
    if bv is not None:
        row["book_value"] = bv
    if dr is not None:
        row["dividend_rate"] = dr
    if price:
        row["pe"] = _clean(price / eps) if eps and eps > 0 else (None if eps is not None else f.get("pe"))
        row["earnings_yield"] = _clean(eps / price * 100) if eps is not None else None
        row["pb"] = _clean(price / bv) if bv and bv > 0 else (None if bv is not None else f.get("pb"))
        row["dividend_yield"] = _clean(dr / price * 100) if dr is not None else f.get("dividend_yield")
        tp = _num(x.get("target_price"))
        if tp:
            row["target_upside_pct"] = _clean((tp / price - 1) * 100)
    else:
        for k in ("pe", "pb", "dividend_yield"):
            if f.get(k) is not None:
                row[k] = f[k]
    mc, rev = row.get("market_cap_cr"), _num(f.get("revenue_cr"))
    if mc and rev and rev > 0:
        row["ps"] = _clean(mc / rev)
    debt, cash = _num(x.get("total_debt_cr")), _num(x.get("total_cash_cr"))
    if debt is not None or cash is not None:
        row["net_debt_cr"] = _clean((debt or 0) - (cash or 0))
        if mc:
            row["enterprise_value_cr"] = _clean(mc + (debt or 0) - (cash or 0))
    fcf = _num(x.get("fcf_cr"))
    if fcf is not None and rev:
        row["fcf_margin"] = _clean(fcf / rev * 100)
    ne = x.get("next_earnings")
    if ne:
        try:
            row["days_to_earnings"] = (date.fromisoformat(ne) - _now_ist().date()).days
        except ValueError:
            pass


def apply_quote_prev_close(row: Dict[str, Any], qx: Dict[str, Any]) -> None:
    """Without enough history (first minutes after start-up, new listings) use Yahoo's official previous close."""
    pc, price = _num(qx.get("q_prev_close")), row.get("price")
    if row.get("prev_close") is not None or not pc or price is None or qx.get("q_date") != row.get("last_trade_date"):
        return
    row["prev_close"] = pc
    row["chg"] = _clean(price - pc)
    row["chg_pct"] = _clean((price / pc - 1) * 100)
    if row.get("open") is not None:
        row["gap_pct"] = _clean((row["open"] / pc - 1) * 100)
    if row.get("high") is not None and row.get("low") is not None:
        row["day_range_pct"] = _clean((row["high"] - row["low"]) / pc * 100)


# ------------------------------------------------------------------ filtering

def _cmp(v, op, a=None, b=None) -> bool:
    if op == "gt":
        return v > a
    if op == "gte":
        return v >= a
    if op == "lt":
        return v < a
    if op == "lte":
        return v <= a
    if op == "eq":
        return v == a
    if op == "between":
        return a <= v <= b
    if op == "not_between":
        return not (a <= v <= b)
    raise ScreenerError(f"Unknown operator {op}")


def validate_filter(f: Dict[str, Any]) -> Dict[str, Any]:
    field, op = f.get("field"), f.get("op", "gte")
    if field not in F:
        raise ScreenerError(f"Unknown filter field: {field}")
    if op not in OPS:
        raise ScreenerError(f"Unknown operator: {op}")
    kind = F[field][3]
    out = {"field": field, "op": op}
    if op in ("in", "not_in"):
        vals = f.get("values") or []
        if not isinstance(vals, list) or not vals:
            raise ScreenerError(f"{F[field][0]}: pick at least one value")
        out["values"] = [str(x) for x in vals][:200]
        return out
    if op in ("is_true", "is_false"):
        return out
    if op in ("above", "below", "crosses_above", "crosses_below", "crosses"):
        ref = f.get("ref")
        if ref is not None and ref not in F:
            raise ScreenerError(f"Unknown comparison field: {ref}")
        if op.startswith("cross"):
            if field not in SERIES_FIELDS or (ref is not None and ref not in SERIES_FIELDS):
                raise ScreenerError("Crossings work between price, moving averages and oscillators")
        out["ref"] = ref
        val = _num(f.get("value"))
        if ref is None and val is None:
            raise ScreenerError(f"{F[field][0]}: give a field or a value to compare with")
        out["value"] = val if val is not None else 0.0
        return out
    if kind not in NUMERIC_KINDS:
        raise ScreenerError(f"{F[field][0]} is not numeric")
    a, b = _num(f.get("value")), _num(f.get("value2"))
    if op in ("between", "not_between"):
        if a is None or b is None:
            raise ScreenerError(f"{F[field][0]}: give both ends of the range")
        a, b = min(a, b), max(a, b)
    elif a is None:
        raise ScreenerError(f"{F[field][0]}: give a value")
    out.update(value=a, value2=b)
    return out


def row_matches(row: Dict[str, Any], flt: Dict[str, Any]) -> bool:
    field, op = flt["field"], flt["op"]
    v = row.get(field)
    if op in ("in", "not_in"):
        vals = set(flt["values"])
        have = set(v) if isinstance(v, list) else ({str(v)} if v not in (None, "") else set())
        hit = bool(have & vals)
        return hit if op == "in" else not hit
    if op == "is_true":
        return bool(v)
    if op == "is_false":
        return v is False
    if v is None:
        return False                     # like TradingView: a stock without the value is left out
    if op in ("above", "below", "crosses_above", "crosses_below", "crosses"):
        ref, pct = flt.get("ref"), flt.get("value") or 0.0
        if op in ("above", "below"):
            r = row.get(ref) if ref else pct
            if r is None:
                return False
            if ref:
                r = r * (1 + pct / 100.0)
            return v > r if op == "above" else v < r
        prev = row.get("_prev") or {}
        pv = prev.get(field)
        r, pr = (row.get(ref), prev.get(ref)) if ref else (pct, pct)
        if pv is None or r is None or pr is None:
            return False
        up = pv <= pr and v > r
        down = pv >= pr and v < r
        return up if op == "crosses_above" else down if op == "crosses_below" else (up or down)
    if not isinstance(v, (int, float)):
        return False
    return _cmp(v, op, flt.get("value"), flt.get("value2"))


def _sort_key(v):
    if isinstance(v, str):
        return (0, v.lower())
    if isinstance(v, bool):
        return (0, int(v))
    if isinstance(v, list):
        return (0, ",".join(v).lower())
    return (0, v)


def apply_screen(rows: List[Dict[str, Any]], filters: List[Dict[str, Any]], sectors=None, industries=None, indices=None,
                 buckets=None, symbols=None, q: str = "", sort: str = "market_cap_cr", order: str = "desc") -> List[Dict[str, Any]]:
    """Pure filtering + sorting (unit-tested). Missing sort values always go last."""
    flts = [validate_filter(f) for f in (filters or [])]
    if sort not in F and sort not in ("symbol", "name"):
        raise ScreenerError(f"Cannot sort by {sort}")
    secs, inds, idxs, bks = (set(x or []) for x in (sectors, industries, indices, buckets))
    syms = {s.upper() for s in (symbols or [])} if symbols is not None else None
    ql = (q or "").strip().lower()
    out = []
    for r in rows:
        if syms is not None and r["symbol"] not in syms:
            continue
        if secs and r.get("sector") not in secs:
            continue
        if inds and r.get("industry") not in inds:
            continue
        if idxs and not (set(r.get("indices") or []) & idxs):
            continue
        if bks and r.get("cap_bucket") not in bks:
            continue
        if ql and ql not in r["symbol"].lower() and ql not in (r.get("name") or "").lower():
            continue
        if all(row_matches(r, f) for f in flts):
            out.append(r)
    have = [r for r in out if r.get(sort) not in (None, "", [])]
    have.sort(key=lambda r: _sort_key(r[sort]), reverse=order != "asc")
    return have + [r for r in out if r.get(sort) in (None, "", [])]


# ------------------------------------------------------------------ sectors (one taxonomy: NSE's)

_SECTOR_RULES = (
    (("auto",), "Automobile and Auto Components"),
    (("bank", "credit", "capital markets", "insurance", "asset management", "financial", "mortgage"), "Financial Services"),
    (("software", "information technology", "computer", "it services", "semiconductor"), "Information Technology"),
    (("drug", "pharma", "medical", "health", "biotech", "diagnostic"), "Healthcare"),
    (("oil", "gas", "coal", "refining", "petroleum"), "Oil Gas & Consumable Fuels"),
    (("utilities", "renewable", "power"), "Power"),
    (("steel", "aluminum", "aluminium", "copper", "metal", "mining", "gold", "silver"), "Metals & Mining"),
    (("chemical", "agricultural inputs", "fertili"), "Chemicals"),
    (("building materials", "cement"), "Construction Materials"),
    (("engineering & construction", "infrastructure", "construction"), "Construction"),
    (("real estate",), "Realty"),
    (("telecom",), "Telecommunication"),
    (("textile", "apparel"), "Textiles"),
    (("entertainment", "broadcasting", "publishing", "advertising", "media"), "Media Entertainment & Publication"),
    (("packaged foods", "beverages", "tobacco", "household", "personal products", "confectioner", "farm products",
      "food distribution", "grocery"), "Fast Moving Consumer Goods"),
    (("furnishings", "appliances", "consumer electronics", "footwear", "luxury", "recreational", "leisure products"),
     "Consumer Durables"),
    (("restaurant", "lodging", "resorts", "leisure", "travel", "retail", "internet content", "education", "gambling",
      "personal services"), "Consumer Services"),
    (("machinery", "electrical equipment", "aerospace", "defense", "industrial", "tools", "metal fabrication",
      "electronic components", "pollution", "security & protection"), "Capital Goods"),
    (("paper", "lumber", "forest"), "Forest Materials"),
    (("trucking", "shipping", "airline", "airport", "railroad", "freight", "logistics", "staffing", "consulting", "waste",
      "rental", "business services"), "Services"),
    (("conglomerate",), "Diversified"),
)
_YAHOO_SECTOR = {
    "technology": "Information Technology", "healthcare": "Healthcare", "financial services": "Financial Services",
    "energy": "Oil Gas & Consumable Fuels", "utilities": "Power", "real estate": "Realty", "basic materials": "Chemicals",
    "industrials": "Capital Goods", "consumer defensive": "Fast Moving Consumer Goods",
    "consumer cyclical": "Consumer Services", "communication services": "Telecommunication",
}
NSE_SECTORS = sorted({s for _, s in _SECTOR_RULES})


def nse_sector(industry: str = "", sector: str = "") -> str:
    """Map Yahoo's industry/sector onto NSE's sector names so the Sector filter has one consistent list."""
    if sector in NSE_SECTORS:
        return sector
    ind = (industry or "").lower()
    for keys, name in _SECTOR_RULES:
        if any(k in ind for k in keys):
            return name
    return _YAHOO_SECTOR.get((sector or "").lower(), sector or "")


# ------------------------------------------------------------------ live quotes (batched)

QUOTE_URL = "https://query1.finance.yahoo.com/v7/finance/quote"
QUOTE_FIELDS = ("regularMarketPrice,regularMarketOpen,regularMarketDayHigh,regularMarketDayLow,regularMarketVolume,"
                "regularMarketPreviousClose,regularMarketTime,marketCap,sharesOutstanding,epsTrailingTwelveMonths,"
                "bookValue,trailingAnnualDividendRate,averageAnalystRating,fiftyTwoWeekHigh,fiftyTwoWeekLow,"
                "longName,shortName")
QUOTE_BATCH = 150


ANALYST_LABELS = {"strong buy": "Strong buy", "strong_buy": "Strong buy", "buy": "Buy", "outperform": "Buy",
                  "hold": "Neutral", "neutral": "Neutral", "underperform": "Sell", "sell": "Strong sell",
                  "strong sell": "Strong sell", "strong_sell": "Strong sell"}


def analyst_label(raw: str) -> str:
    return ANALYST_LABELS.get((raw or "").strip().lower(), "")


def parse_quotes(results: List[Dict[str, Any]], y2s: Dict[str, str]) -> Tuple[Dict[str, Dict[str, float]], Dict[str, Dict]]:
    """Yahoo quote JSON -> ({symbol: today's bar}, {symbol: extra}). Pure (unit-tested)."""
    bars, extra = {}, {}
    for q in results or []:
        sym = y2s.get(q.get("symbol"))
        if not sym:
            continue
        price = _num(q.get("regularMarketPrice"))
        ts = q.get("regularMarketTime")
        if price is None or not ts:
            continue
        try:
            day = datetime.fromtimestamp(int(ts), IST).date()
        except (TypeError, ValueError, OSError):
            continue
        o = _num(q.get("regularMarketOpen")) or price
        bars[sym] = {"date": day.isoformat(), "open": o, "high": _num(q.get("regularMarketDayHigh")) or max(o, price),
                     "low": _num(q.get("regularMarketDayLow")) or min(o, price), "close": price,
                     "volume": _num(q.get("regularMarketVolume")) or 0.0,
                     "prev_close": _num(q.get("regularMarketPreviousClose"))}
        rating = q.get("averageAnalystRating") or ""
        extra[sym] = {"q_market_cap_cr": (_num(q.get("marketCap")) or 0) / CRORE or None,
                      "q_shares": _num(q.get("sharesOutstanding")), "q_eps": _num(q.get("epsTrailingTwelveMonths")),
                      "q_book": _num(q.get("bookValue")), "q_div_rate": _num(q.get("trailingAnnualDividendRate")),
                      "q_analyst": analyst_label(rating.split("-", 1)[-1]) if "-" in rating else "",
                      "q_name": q.get("longName") or q.get("shortName") or "",
                      "q_prev_close": _num(q.get("regularMarketPreviousClose")), "q_date": day.isoformat()}
    return bars, extra


def fetch_quotes(symbols: List[str]) -> Tuple[Dict[str, Dict[str, float]], Dict[str, Dict]]:
    """Latest quote for every symbol with one Yahoo request per ~150 symbols (instead of one per symbol)."""
    from yfinance.data import YfData
    data = YfData()
    bars, extra = {}, {}

    def one(chunk):
        y2s = {_yahoo(s): s for s in chunk}
        for attempt in range(2):
            try:
                js = data.get_raw_json(QUOTE_URL, params={"symbols": ",".join(y2s), "fields": QUOTE_FIELDS,
                                                          "formatted": "false", "lang": "en-US", "region": "IN"},
                                       timeout=20)
                return parse_quotes(((js or {}).get("quoteResponse") or {}).get("result") or [], y2s)
            except Exception as e:
                if attempt:
                    logger.info("Quote batch failed: %s", str(e)[:160])
                time.sleep(2)
        return {}, {}

    chunks = [symbols[i:i + QUOTE_BATCH] for i in range(0, len(symbols), QUOTE_BATCH)]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for b, x in pool.map(one, chunks):
            bars.update(b)
            extra.update(x)
    return bars, extra


def bars_to_frames(bars: Dict[str, Dict[str, float]]) -> Dict[str, pd.DataFrame]:
    """{symbol: bar} -> {field: DataFrame(date x symbol)} ready for merge_frames. Pure (unit-tested)."""
    out = {}
    for k in ("open", "high", "low", "close", "volume"):
        recs: Dict[pd.Timestamp, Dict[str, float]] = {}
        for s, b in bars.items():
            recs.setdefault(pd.Timestamp(b["date"]), {})[s] = b[k]
        if recs:
            out[k] = pd.DataFrame.from_dict(recs, orient="index").sort_index()
    return out


# ------------------------------------------------------------------ engine

class LiveScreener:
    def __init__(self):
        self._lock = threading.RLock()
        self.universe: Dict[str, Dict[str, Any]] = {}
        self.frames: Dict[str, pd.DataFrame] = {}
        self.quote_extra: Dict[str, Dict[str, Any]] = {}
        self._table: Dict[str, Dict[str, Any]] = {}
        self.rows: List[Dict[str, Any]] = []
        self.by_symbol: Dict[str, Dict[str, Any]] = {}
        self.history_loaded_at: Optional[datetime] = None
        self.last_live_at: Optional[datetime] = None
        self.last_compute_at: Optional[datetime] = None
        self.last_sweep_seconds: Optional[float] = None
        self.live_source = ""
        self.phase = "starting"
        self.error = ""
        self._fund_cache: Tuple[float, Dict[str, Dict[str, Any]]] = (0.0, {})
        self._started = False
        self.last_history_try = 0.0

    # ---- lifecycle
    def start(self):
        if self._started:
            return
        self._started = True
        threading.Thread(target=self._loop, name="screener-live", daemon=True).start()

    def _loop(self):
        time.sleep(int(os.environ.get("SCREENER_START_DELAY", "25")))
        logging.getLogger("yfinance").setLevel(logging.CRITICAL)    # one line per failed ticker otherwise
        try:
            self.phase = "loading stock list"
            self.universe = load_universe()
            logger.warning("Screener universe: %s NSE stocks", len(self.universe))
            self._load_cache()
            self.live_sweep()                        # prices for every stock within a minute of start-up
            self.load_history(only_missing=self._cache_fresh())
        except Exception as e:
            self.error = str(e)[:300]
            logger.exception("Screener start-up failed")
        last_reload_day = _now_ist().date()
        last_closed_sweep = time.time()
        last_bar_sweep = 0.0
        while True:
            try:
                from market_clock import is_market_open, is_trading_day
                now = _now_ist()
                after_close = is_trading_day(now) and (15, 30) <= (now.hour, now.minute) < (16, 30)
                if now.date() != last_reload_day and (now.hour, now.minute) >= (8, 30):
                    last_reload_day = now.date()
                    self.universe = load_universe() or self.universe
                    self.load_history()              # picks up splits/bonuses (Yahoo re-adjusts old bars)
                elif (len(self.with_history()) < len(self.universe) * 0.95
                      and time.time() - self.last_history_try > getattr(self, "_gap_wait", 900)
                      and not yahoo_busy()):
                    self.load_history(only_missing=True)       # Yahoo throttled part of the download: fill gaps
                elif is_market_open(now):
                    t0 = time.time()
                    self.live_sweep()
                    time.sleep(max(5.0, LIVE_INTERVAL - (time.time() - t0)))
                    continue
                elif after_close and time.time() - last_bar_sweep > 600:
                    last_bar_sweep = time.time()     # final closing prices and full-day volume
                    self.live_sweep(full_bars=True)
                elif time.time() - last_closed_sweep > 3 * 3600:
                    last_closed_sweep = time.time()
                    self.live_sweep()
                else:
                    self.recompute(fund_only=True)
            except Exception as e:
                self.error = str(e)[:300]
                logger.exception("Screener loop error")
            time.sleep(30)

    def _cache_fresh(self) -> bool:
        return bool(self.history_loaded_at and datetime.now(timezone.utc) - self.history_loaded_at < timedelta(hours=20))

    def _load_cache(self):
        try:
            with open(HIST_CACHE, "rb") as fh:
                data = pickle.load(fh)
            self.frames = data["frames"]
            self.history_loaded_at = data["at"]
            logger.warning("Screener history cache loaded (%s stocks)", self.frames["close"].shape[1])
        except Exception:
            pass

    def _save_cache(self):
        try:
            tmp = HIST_CACHE + ".tmp"
            with open(tmp, "wb") as fh:
                pickle.dump({"frames": self.frames, "at": self.history_loaded_at}, fh, protocol=pickle.HIGHEST_PROTOCOL)
            os.replace(tmp, HIST_CACHE)
        except Exception as e:
            logger.info("Could not cache screener history: %s", e)

    def symbols(self) -> List[str]:
        return sorted(self.universe.keys())

    def with_history(self, min_bars: int = 30) -> set:
        close = self.frames.get("close") if self.frames else None
        if close is None or close.empty:
            return set()
        counts = close.notna().sum()
        return set(counts[counts >= min_bars].index)

    def load_history(self, only_missing: bool = False):
        """Three years of daily bars. Yahoo throttles big bursts, so stocks that come back empty are retried in
        smaller, slower batches; whatever arrives is kept (merged), and the loop fills remaining gaps later."""
        syms = self.symbols()
        if not syms:
            return
        t0 = time.time()
        start = _now_ist().date() - timedelta(days=int(365.25 * HISTORY_YEARS) + 10)
        todo = [x for x in syms if x not in self.with_history()] if only_missing else syms
        if not todo:
            return
        self.phase = "loading history" if not self._table else self.phase
        got_any = False
        missing_before = len(todo)
        for attempt in range(4):
            if attempt:
                if yahoo_busy(within=120):
                    break                                # throttled: stop now, the loop retries later (longer wait)
                time.sleep(20 * attempt)
            kw = {} if attempt == 0 and not only_missing else {"batch": 40, "threads": 3, "pause": 2.0}
            frames = download(todo, start=start, stop_on_throttle=True, **kw)
            close = frames.get("close")
            if close is not None and not close.empty:
                got = set(close.columns[close.notna().sum() >= 30])
                if got:
                    got_any = True
                    with self._lock:
                        self.frames = merge_frames(self.frames, frames) if self.frames else frames
                todo = [x for x in todo if x not in got]
            if len(todo) <= max(20, len(syms) * 0.02):
                break
        if got_any:
            self.history_loaded_at = datetime.now(timezone.utc)
            self._save_cache()
        self.last_history_try = time.time()
        # Gap-filling passes that barely make progress back off (15 min, 30, 60 ... up to 6 h) instead of retrying
        # every 15 minutes while Yahoo is throttling, which kept the throttle (and N/A prices) going
        gained = missing_before - len(todo)
        if only_missing and gained < max(20, missing_before * 0.05):
            self._gap_wait = min(getattr(self, "_gap_wait", 900) * 2, 6 * 3600)
        else:
            self._gap_wait = 900
        logger.warning("Screener history: %s of %s stocks have history (%s still missing) after %.0fs",
                       len(self.with_history()), len(syms), len(todo), time.time() - t0)
        self.recompute()

    def live_sweep(self, full_bars: bool = False):
        """Refresh today's bar for every stock: batched quotes (fast); daily-bar download as the fallback."""
        syms = self.symbols()
        if not syms:
            return
        t0 = time.time()
        fresh, source = {}, ""
        if not full_bars:
            try:
                bars, extra = fetch_quotes(syms)
                if len(bars) >= len(syms) * 0.6:
                    fresh, source = bars_to_frames(bars), "quotes"
                    self.quote_extra = {**self.quote_extra, **extra}
                else:
                    logger.warning("Quote sweep returned %s of %s stocks; falling back to daily bars", len(bars), len(syms))
            except Exception as e:
                logger.warning("Quote sweep failed (%s); falling back to daily bars", str(e)[:160])
        if not fresh:
            fresh, source = download(syms, period="5d"), "daily bars"
        if fresh.get("close") is not None and not fresh["close"].empty:
            with self._lock:
                self.frames = merge_frames(self.frames, fresh)
            self.last_live_at = datetime.now(timezone.utc)
            self.live_source = source
        self.last_sweep_seconds = round(time.time() - t0, 1)
        self.recompute()

    def _fundamentals(self) -> Dict[str, Dict[str, Any]]:
        """Re-read the table only when the refresher changed it (and at most every 5 minutes)."""
        at, cached = self._fund_cache
        if not cached or (time.time() - at > 300 and fundamentals_changed_since(at)):
            try:
                cached = fundamentals_rows()
                self._fund_cache = (time.time(), cached)
            except Exception as e:
                logger.warning("Screener could not read fundamentals: %s", e)
        return cached

    def recompute(self, fund_only: bool = False):
        if fund_only and (time.time() - self._fund_cache[0] < 300 or not fundamentals_changed_since(self._fund_cache[0])):
            return
        t0 = time.time()
        if not fund_only or not self._table:
            with self._lock:
                frames = dict(self.frames)
            if frames.get("close") is not None:
                self._table = compute_table(frames)
        table = self._table
        funds = self._fundamentals()
        rows = []
        for sym in set(self.universe) | set(table):
            u = self.universe.get(sym, {})
            f = funds.get(sym) or {}
            row = dict(table.get(sym) or {})
            row.update(symbol=sym, name=u.get("name") or sym, series=u.get("series") or "",
                       indices=list(u.get("indices") or []))
            qx = self.quote_extra.get(sym) or {}
            apply_quote_prev_close(row, qx)
            merge_fundamentals(row, f, qx)
            row["sector"] = u.get("nse_industry") or nse_sector(f.get("industry") or "", f.get("sector") or "")
            row.pop("bars", None)
            rows.append(row)
        ranks = cap_ranks({r["symbol"]: r.get("market_cap_cr") for r in rows})
        for r in rows:
            r["cap_rank"] = ranks.get(r["symbol"])
            r["cap_bucket"] = bucket_for_rank(r["cap_rank"])
        with self._lock:
            self.rows = rows
            self.by_symbol = {r["symbol"]: r for r in rows}
            self.last_compute_at = datetime.now(timezone.utc)
            if table:
                self.phase = "live"
        logger.info("Screener recomputed %s rows in %.1fs", len(rows), time.time() - t0)

    # ---- API helpers
    def status(self) -> Dict[str, Any]:
        try:
            from market_clock import is_market_open
            mo = is_market_open()
        except Exception:
            mo = None
        close = self.frames.get("close") if self.frames else None
        rows = self.rows
        iso = lambda d: d.isoformat() if d else None                 # noqa: E731
        return {"phase": self.phase, "market_open": mo, "universe": len(self.universe),
                "priced": sum(1 for r in rows if r.get("price") is not None),
                "with_fundamentals": sum(1 for r in rows if r.get("roe") is not None or r.get("profit_margin") is not None),
                "last_bar_date": close.index[-1].date().isoformat() if close is not None and len(close) else None,
                "history_bars": int(close.shape[0]) if close is not None else 0,
                "with_history": len(self.with_history()),
                "history_loaded_at": iso(self.history_loaded_at), "last_live_at": iso(self.last_live_at),
                "last_compute_at": iso(self.last_compute_at), "sweep_seconds": self.last_sweep_seconds,
                "live_source": self.live_source, "error": self.error,
                "source": "Yahoo Finance (NSE prices, usually up to ~15 min delayed; fundamentals from company filings)"}

    def screen(self, body: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            rows = list(self.rows)
        limit = max(1, min(int(body.get("limit") or 100), 500))
        offset = max(0, int(body.get("offset") or 0))
        res = apply_screen(rows, body.get("filters") or [], body.get("sectors"), body.get("industries"),
                           body.get("indices"), body.get("buckets"), body.get("symbols"), body.get("q") or "",
                           body.get("sort") or "market_cap_cr", body.get("order") or "desc")
        want = body.get("columns")
        keep = (set(want) | {"symbol", "name", "sector", "price", "chg", "chg_pct", "cap_bucket", "last_trade_date"}) if want else None
        page = []
        for r in res[offset:offset + limit]:
            page.append({k: v for k, v in r.items() if k != "_prev" and (keep is None or k in keep)})
        return {"total": len(res), "universe_count": len(rows), "offset": offset, "results": page, "status": self.status()}

    def meta(self) -> Dict[str, Any]:
        with self._lock:
            rows = list(self.rows)
        groups: Dict[str, List[str]] = {}
        for k, (_, _, g, _) in F.items():
            groups.setdefault(g, []).append(k)
        idx_count: Dict[str, int] = {}
        for r in rows:
            for i in r.get("indices") or []:
                idx_count[i] = idx_count.get(i, 0) + 1
        return {
            "fields": {k: {"label": v[0], "unit": v[1], "group": v[2], "kind": v[3], "series": k in SERIES_FIELDS}
                       for k, v in F.items()},
            "groups": groups,
            "sectors": sorted({r["sector"] for r in rows if r.get("sector")}),
            "industries": sorted({r["industry"] for r in rows if r.get("industry")}),
            "indices": [i for i in INDEX_FILES if i in idx_count] or list(INDEX_FILES),
            "buckets": [b for b, _ in BUCKETS],
            "patterns": ["Bullish engulfing", "Bearish engulfing", "Hammer", "Hanging man", "Inverted hammer",
                         "Shooting star", "Bullish marubozu", "Bearish marubozu", "Doji"],
            "ratings": [x[2] for x in si.LABELS],
            "analyst_ratings": sorted({r["analyst_rating"] for r in rows if r.get("analyst_rating")}),
            "status": self.status(),
        }


live = LiveScreener()


def background_enabled() -> bool:
    return os.environ.get("DISABLE_SCREENER") != "1"
