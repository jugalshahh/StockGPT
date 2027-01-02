"""
Fundamentals and stock screener.

Source: Yahoo Finance (company filings as reported to Yahoo). One snapshot row per stock is kept in the database and
refreshed at most once a day, so the screener answers instantly from Postgres instead of calling Yahoo per request.

Universe: NSE's official Nifty 500 list (falls back to companies already tagged from it). Any other NSE symbol is
fetched on demand the first time someone opens its fundamentals.

Units: percentages are percent numbers (15.2 means 15.2%), money in rupee crore, debt/equity a plain ratio
(Yahoo reports it as a percentage, so 9.83 there becomes 0.10 here).
"""
import csv
import io
import json
import logging
import math
import os
import threading
import time
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

import requests
from sqlmodel import Session, or_, select

from models import AppSetting, CompanyMetadata, Fundamentals, engine

logger = logging.getLogger("stockgpt.fundamentals")
CRORE = 1e7
STALE_AFTER = timedelta(hours=24)
# Wall-clock time of the last write to the fundamentals table in this process. The live screener checks it before
# re-reading the table, so it doesn't query (and wake) the database when nothing changed.
LAST_WRITE = {"ts": 0.0}
NIFTY500_URL = "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv"

# Numeric fields that the screener can filter and sort on (field -> label, unit)
SCREEN_FIELDS: Dict[str, tuple] = {
    "market_cap_cr": ("Market cap", "₹ Cr"),
    "price": ("Price", "₹"),
    "pe": ("P/E", "x"),
    "forward_pe": ("Forward P/E", "x"),
    "pb": ("P/B", "x"),
    "peg": ("PEG", "x"),
    "ev_ebitda": ("EV/EBITDA", "x"),
    "dividend_yield": ("Dividend yield", "%"),
    "roe": ("ROE", "%"),
    "roa": ("ROA", "%"),
    "roce": ("ROCE", "%"),
    "profit_margin": ("Net margin", "%"),
    "operating_margin": ("Operating margin", "%"),
    "revenue_growth": ("Revenue growth (YoY)", "%"),
    "earnings_growth": ("Earnings growth (YoY)", "%"),
    "debt_to_equity": ("Debt / Equity", "x"),
    "current_ratio": ("Current ratio", "x"),
    "beta": ("Beta", ""),
    "promoter_pct": ("Promoter holding", "%"),
    "institution_pct": ("Institutional holding", "%"),
    "from_high_pct": ("Below 52W high", "%"),
}


class FundamentalsError(Exception):
    pass


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _num(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else f


def _pct(v) -> Optional[float]:
    """Yahoo fraction (0.456) -> percent (45.6)."""
    f = _num(v)
    return None if f is None else round(f * 100, 2)


def _r(v, d=2) -> Optional[float]:
    f = _num(v)
    return None if f is None else round(f, d)


def _clean_symbol(symbol: str) -> str:
    return (symbol or "").upper().replace(".NS", "").replace(".BO", "").strip()


# ------------------------------------------------------------------ parsing

def _market_cap_cr(info: Dict, price: Optional[float], pe: Optional[float]) -> Optional[float]:
    """Market cap in crore. Yahoo sometimes omits `marketCap` (seen for RELIANCE and TCS), which used to drop
    the biggest companies from the screener, so fall back to shares x price, then P/E x net income."""
    mc = _num(info.get("marketCap"))
    if not mc and price:
        shares = _num(info.get("sharesOutstanding")) or _num(info.get("impliedSharesOutstanding"))
        if shares:
            mc = shares * price
    if not mc and pe:
        ni = _num(info.get("netIncomeToCommon"))
        if ni and ni > 0:
            mc = pe * ni
    return _r(mc / CRORE, 0) if mc and mc > 0 else None


def estimate_market_cap_cr(row: Dict) -> Optional[float]:
    """Fallback for stored snapshots without a market cap: P/E x net income (both in our columns)."""
    pe, ni = row.get("pe"), row.get("net_income_cr")
    if pe and ni and pe > 0 and ni > 0:
        return round(pe * ni, 0)
    return None


def _epoch_date(v) -> Optional[str]:
    try:
        return datetime.fromtimestamp(int(v), timezone(timedelta(hours=5, minutes=30))).date().isoformat() if v else None
    except (TypeError, ValueError, OSError, OverflowError):
        return None


_ANALYST = {"strong_buy": "Strong buy", "buy": "Buy", "hold": "Neutral", "underperform": "Sell", "sell": "Strong sell"}


def parse_extra(info: Dict) -> Dict:
    """Extra Yahoo fields for the live screener, stored as JSON (new fields need no schema change). Pure function."""
    def cr(k):
        v = _num(info.get(k))
        return None if v is None else round(v / CRORE, 0)

    now = _utcnow().timestamp()
    earn = None
    for k in ("earningsTimestampStart", "earningsTimestamp", "earningsTimestampEnd"):
        v = _num(info.get(k))
        if v and v > now - 86400:
            earn = _epoch_date(v)
            break
    analysts = _num(info.get("numberOfAnalystOpinions"))
    out = {
        "shares": _num(info.get("sharesOutstanding")) or _num(info.get("impliedSharesOutstanding")),
        "float_shares": _num(info.get("floatShares")),
        "gross_margin": _pct(info.get("grossMargins")),
        "ebitda_margin": _pct(info.get("ebitdaMargins")),
        "ebitda_cr": cr("ebitda"),
        "fcf_cr": cr("freeCashflow"),
        "total_debt_cr": cr("totalDebt"),
        "total_cash_cr": cr("totalCash"),
        "quick_ratio": _r(info.get("quickRatio")),
        "payout_ratio": _pct(info.get("payoutRatio")),
        "dividend_rate": _r(info.get("dividendRate") or info.get("trailingAnnualDividendRate")),
        "ev_revenue": _r(info.get("enterpriseToRevenue")),
        "target_price": _r(info.get("targetMeanPrice")),
        "analyst_mean": _r(info.get("recommendationMean")),
        "analyst_count": int(analysts) if analysts else None,
        "analyst_rating": _ANALYST.get((info.get("recommendationKey") or "").lower(), ""),
        "next_earnings": earn,
    }
    return {k: v for k, v in out.items() if v not in (None, "")}


def parse_info(info: Dict) -> Dict:
    """Map Yahoo's `info` dict to our snapshot columns (pure function, unit-tested)."""
    price = _num(info.get("currentPrice")) or _num(info.get("regularMarketPrice")) or _num(info.get("previousClose"))
    # Dividend yield: derive from the dividend rate when possible (Yahoo switched dividendYield between a fraction
    # and a percent across versions; dividendRate / price is unambiguous)
    div_rate = _num(info.get("dividendRate")) or _num(info.get("trailingAnnualDividendRate"))
    if div_rate is not None and price:
        dy = round(div_rate / price * 100, 2)
    else:
        raw = _num(info.get("dividendYield"))
        dy = None if raw is None else round(raw if raw > 0.3 else raw * 100, 2)
    de = _num(info.get("debtToEquity"))
    pe = _num(info.get("trailingPE"))
    if pe is not None and pe <= 0:
        pe = None                                   # loss-making: P/E is not meaningful
    return {
        "name": info.get("longName") or info.get("shortName") or "",
        "industry": info.get("industry") or "",
        "yahoo_sector": info.get("sector") or "",
        "price": _r(price),
        "market_cap_cr": _market_cap_cr(info, price, pe),
        "pe": _r(pe),
        "forward_pe": _r(info.get("forwardPE")),
        "pb": _r(info.get("priceToBook")),
        "peg": _r(info.get("pegRatio") or info.get("trailingPegRatio")),
        "ev_ebitda": _r(info.get("enterpriseToEbitda")),
        "eps": _r(info.get("trailingEps")),
        "book_value": _r(info.get("bookValue")),
        "dividend_yield": dy,
        "roe": _pct(info.get("returnOnEquity")),
        "roa": _pct(info.get("returnOnAssets")),
        "profit_margin": _pct(info.get("profitMargins")),
        "operating_margin": _pct(info.get("operatingMargins")),
        "revenue_growth": _pct(info.get("revenueGrowth")),
        "earnings_growth": _pct(info.get("earningsGrowth") or info.get("earningsQuarterlyGrowth")),
        "debt_to_equity": None if de is None else round(de / 100, 2),
        "current_ratio": _r(info.get("currentRatio")),
        "beta": _r(info.get("beta")),
        "high_52w": _r(info.get("fiftyTwoWeekHigh")),
        "low_52w": _r(info.get("fiftyTwoWeekLow")),
        "promoter_pct": _pct(info.get("heldPercentInsiders")),
        "institution_pct": _pct(info.get("heldPercentInstitutions")),
        "revenue_cr": _r((_num(info.get("totalRevenue")) or 0) / CRORE, 0) if info.get("totalRevenue") else None,
        "net_income_cr": _r((_num(info.get("netIncomeToCommon")) or 0) / CRORE, 0) if info.get("netIncomeToCommon") else None,
        "summary": info.get("longBusinessSummary") or "",
        "website": info.get("website") or "",
        "employees": info.get("fullTimeEmployees"),
        "extra_json": json.dumps(parse_extra(info)),
    }


def _row(df, *names):
    for n in names:
        if df is not None and not df.empty and n in df.index:
            return df.loc[n]
    return None


def _statement(df, rows: Dict[str, tuple], quarterly: bool) -> List[Dict]:
    """Columns (periods) newest first -> list of {period, field: value in crore} oldest first."""
    if df is None or getattr(df, "empty", True):
        return []
    out = []
    for col in df.columns:
        rec = {"period": col.strftime("%b %Y") if quarterly else f"FY{str(col.year)[2:]}" if col.month <= 3 else col.strftime("%b %Y"),
               "date": col.strftime("%Y-%m-%d")}
        any_val = False
        for key, names in rows.items():
            s = _row(df, *names)
            v = None if s is None else _num(s.get(col))
            if key == "eps":
                rec[key] = _r(v)
            else:
                rec[key] = None if v is None else round(v / CRORE, 1)
            any_val = any_val or v is not None
        if any_val:
            out.append(rec)
    out.sort(key=lambda r: r["date"])            # Yahoo does not always return periods in order
    for rec in out:                          # operating margin for each period
        if rec.get("revenue") and rec.get("operating_profit") is not None:
            rec["opm"] = round(rec["operating_profit"] / rec["revenue"] * 100, 1)
    return out


INCOME_ROWS = {
    "revenue": ("Total Revenue", "Operating Revenue"),
    "operating_profit": ("Operating Income", "EBIT"),
    "ebitda": ("EBITDA", "Normalized EBITDA"),
    "net_profit": ("Net Income", "Net Income Common Stockholders"),
    "eps": ("Diluted EPS", "Basic EPS"),
}
BALANCE_ROWS = {
    "total_assets": ("Total Assets",),
    "total_debt": ("Total Debt",),
    "equity": ("Stockholders Equity", "Common Stock Equity"),
    "current_liabilities": ("Current Liabilities",),
    "cash": ("Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"),
}
CASH_ROWS = {
    "operating_cf": ("Operating Cash Flow",),
    "capex": ("Capital Expenditure",),
    "free_cf": ("Free Cash Flow",),
}


def compute_roce(income: List[Dict], balance: List[Dict]) -> Optional[float]:
    """ROCE = EBIT / (total assets - current liabilities) for the latest year both statements share."""
    by_date = {b["date"]: b for b in balance}
    for rec in reversed(income):
        b = by_date.get(rec["date"])
        if not b:
            continue
        ebit, ta, cl = rec.get("operating_profit"), b.get("total_assets"), b.get("current_liabilities")
        if ebit is not None and ta and cl is not None and ta - cl > 0:
            return round(ebit / (ta - cl) * 100, 2)
    return None


def cagr(series: List[Optional[float]]) -> Optional[float]:
    vals = [v for v in series if v is not None]
    if len(vals) < 2 or vals[0] <= 0 or vals[-1] <= 0:
        return None
    return round(((vals[-1] / vals[0]) ** (1 / (len(vals) - 1)) - 1) * 100, 1)


# ------------------------------------------------------------------ fetching

def _ticker(symbol: str):
    import yfinance as yf
    from indices import yahoo_ticker
    return yf.Ticker(yahoo_ticker(symbol))


def fetch_snapshot(symbol: str) -> Dict:
    info = _ticker(symbol).info or {}
    if not any(info.get(k) for k in ("marketCap", "trailingPE", "totalRevenue", "bookValue")):
        raise FundamentalsError(f"No fundamentals published for {symbol}")
    return parse_info(info)


def fetch_detail(symbol: str) -> Dict:
    t = _ticker(symbol)
    annual = _statement(getattr(t, "income_stmt", None), INCOME_ROWS, quarterly=False)
    quarterly = _statement(getattr(t, "quarterly_income_stmt", None), INCOME_ROWS, quarterly=True)
    balance = _statement(getattr(t, "balance_sheet", None), BALANCE_ROWS, quarterly=False)
    cash = _statement(getattr(t, "cashflow", None), CASH_ROWS, quarterly=False)
    return {
        "annual": annual,
        "quarterly": quarterly,
        "balance": balance,
        "cashflow": cash,
        "roce": compute_roce(annual, balance),
        "revenue_cagr": cagr([r.get("revenue") for r in annual]),
        "profit_cagr": cagr([r.get("net_profit") for r in annual]),
    }


def _apply(row: Fundamentals, snap: Dict, sector_hint: Optional[str]):
    for k, v in snap.items():
        if hasattr(Fundamentals, k) and k not in ("id", "symbol", "sector"):
            setattr(row, k, v)
    row.sector = sector_hint or snap.get("yahoo_sector") or row.sector or ""
    row.error = ""
    row.updated_at = _utcnow()


def _sector_map(session: Session) -> Dict[str, str]:
    return {c.symbol: c.sector for c in session.exec(select(CompanyMetadata)).all() if c.sector}


def refresh_symbol(symbol: str, in_universe: Optional[bool] = None, sector_hint: Optional[str] = None,
                   with_detail: bool = False) -> Fundamentals:
    sym = _clean_symbol(symbol)
    with Session(engine, expire_on_commit=False) as s:
        row = s.exec(select(Fundamentals).where(Fundamentals.symbol == sym)).first() or Fundamentals(symbol=sym)
        if sector_hint is None:
            meta = s.exec(select(CompanyMetadata).where(CompanyMetadata.symbol == sym)).first()
            sector_hint = meta.sector if meta and meta.sector not in (None, "", "Diversified") else None
        try:
            snap = fetch_snapshot(sym)
        except Exception as e:
            row.error = str(e)[:200]
            row.updated_at = _utcnow()
            if in_universe is not None:
                row.in_universe = in_universe
            s.add(row)
            s.commit()
            LAST_WRITE["ts"] = time.time()
            raise FundamentalsError(row.error) from e
        _apply(row, snap, sector_hint)
        if in_universe is not None:
            row.in_universe = in_universe
        if with_detail:                      # statements -> ROCE / CAGR for the screener (best effort)
            try:
                detail = fetch_detail(sym)
                row.detail_json = json.dumps(detail)
                row.detail_updated_at = _utcnow()
                row.roce = detail.get("roce")
            except Exception as e:
                logger.debug("statements for %s unavailable: %s", sym, e)
        s.add(row)
        s.commit()
        LAST_WRITE["ts"] = time.time()
        s.refresh(row)
        return row


def _is_stale(row: Optional[Fundamentals]) -> bool:
    return row is None or row.updated_at is None or _utcnow() - _aware(row.updated_at) > STALE_AFTER


def get_company(symbol: str, with_detail: bool = True) -> Dict:
    """Snapshot (refreshed if older than a day) plus statements/shareholding (cached a day)."""
    sym = _clean_symbol(symbol)
    from indices import is_index
    if is_index(sym):
        raise FundamentalsError("Indices have no company fundamentals")
    with Session(engine, expire_on_commit=False) as s:
        row = s.exec(select(Fundamentals).where(Fundamentals.symbol == sym)).first()
    if _is_stale(row) or (row and row.error and not row.market_cap_cr):
        try:
            row = refresh_symbol(sym)
        except FundamentalsError:
            if row is None or not row.market_cap_cr:
                raise
    detail = None
    if with_detail:
        detail = json.loads(row.detail_json) if row.detail_json else None
        fresh = row.detail_updated_at and _utcnow() - _aware(row.detail_updated_at) < STALE_AFTER
        if detail is None or not fresh:
            try:
                detail = fetch_detail(sym)
                with Session(engine, expire_on_commit=False) as s:
                    r = s.get(Fundamentals, row.id)
                    r.detail_json = json.dumps(detail)
                    r.detail_updated_at = _utcnow()
                    if detail.get("roce") is not None:
                        r.roce = detail["roce"]
                    s.add(r)
                    s.commit()
                    LAST_WRITE["ts"] = time.time()
                    s.refresh(r)
                    row = r
            except Exception as e:
                logger.warning("Statements for %s unavailable: %s", sym, e)
        if detail and detail.get("quarterly"):
            try:                                   # keep every quarter: the history grows past Yahoo's window
                import exchange_feed
                shares = (row.market_cap_cr * 1e7 / row.price) if row.market_cap_cr and row.price else None
                exchange_feed.store_quarters(sym, detail["quarterly"], shares)
            except Exception as e:
                logger.warning("Could not store quarters for %s: %s", sym, e)
    return serialize(row, detail)


def serialize(row: Fundamentals, detail: Optional[Dict] = None) -> Dict:
    d = row.model_dump(exclude={"detail_json", "extra_json"})
    d["from_high_pct"] = round((1 - row.price / row.high_52w) * 100, 2) if row.price and row.high_52w else None
    if row.promoter_pct is not None or row.institution_pct is not None:
        p, i = row.promoter_pct or 0.0, row.institution_pct or 0.0
        d["shareholding"] = {"promoters": row.promoter_pct, "institutions": row.institution_pct,
                             "public_others": round(max(0.0, 100 - p - i), 2)}
    if detail is not None:
        d["financials"] = detail
    d["source"] = "Yahoo Finance (company filings)"
    return d


# ------------------------------------------------------------------ universe + background refresh

def nifty500_symbols() -> List[Dict]:
    try:
        resp = requests.get(NIFTY500_URL, timeout=15, headers={"User-Agent": "Mozilla/5.0 StockGPT/1.0"})
        resp.raise_for_status()
        rows = list(csv.DictReader(io.StringIO(resp.text)))
        out = [{"symbol": (r.get("Symbol") or "").strip().upper(), "name": (r.get("Company Name") or "").strip()}
               for r in rows if (r.get("Symbol") or "").strip()]
        if len(out) > 100:
            with Session(engine) as s:
                st = s.get(AppSetting, "screener_universe") or AppSetting(key="screener_universe", value="[]")
                st.value = json.dumps([o["symbol"] for o in out])
                s.add(st)
                s.commit()
            return out
    except Exception as e:
        logger.warning("Nifty 500 list download failed: %s", e)
    with Session(engine) as s:
        st = s.get(AppSetting, "screener_universe")
        if st:
            return [{"symbol": x, "name": ""} for x in json.loads(st.value)]
        rows = s.exec(select(CompanyMetadata).where(CompanyMetadata.industry != None).limit(500)).all()  # noqa: E711
        return [{"symbol": c.symbol, "name": c.company_name} for c in rows]


class FundamentalsRefresher:
    """Refreshes stale universe rows in the background (a few workers, gentle on Yahoo), once a day."""

    def __init__(self):
        self.running = False
        self.progress = {"done": 0, "total": 0, "failed": 0, "started_at": None, "finished_at": None}
        self._lock = threading.Lock()

    def start(self):
        threading.Thread(target=self._loop, name="fundamentals", daemon=True).start()

    def _loop(self):
        time.sleep(20)                                # let startup seeding go first
        last_run = 0.0
        while True:
            # Snapshots go stale after a day, so one pass a day is enough; checking more often only woke the
            # database to find nothing to do
            if time.time() - last_run >= 20 * 3600:
                try:
                    self.refresh_universe()
                    last_run = time.time()
                except Exception as e:
                    logger.error("Fundamentals refresh failed: %s", e)
            time.sleep(3600)

    def refresh_universe(self, workers: int = 4) -> Dict:
        with self._lock:
            if self.running:
                return self.progress
            self.running = True
        try:
            universe = nifty500_symbols()
            syms = {u["symbol"] for u in universe}
            with Session(engine, expire_on_commit=False) as s:
                # Only the columns needed to decide what's stale (the statements JSON is most of the table; reading
                # all of it used to move megabytes per pass)
                rows = {r.symbol: SimpleNamespace(symbol=r.symbol, in_universe=r.in_universe, updated_at=r.updated_at,
                                                  detail_updated_at=r.detail_updated_at)
                        for r in s.exec(select(Fundamentals.symbol, Fundamentals.in_universe, Fundamentals.updated_at,
                                               Fundamentals.detail_updated_at)).all()}
                sectors = _sector_map(s)
                changed = [sym for sym, r in rows.items() if r.in_universe != (sym in syms)]
                for sym in changed:                  # keep the in_universe flag in step with the index
                    full = s.exec(select(Fundamentals).where(Fundamentals.symbol == sym)).first()
                    if full is not None:
                        full.in_universe = sym in syms
                        s.add(full)
                        rows[sym].in_universe = sym in syms
                if changed:
                    s.commit()
            todo = [sym for sym in syms if _is_stale(rows.get(sym)) or not rows[sym].detail_updated_at]
            self.progress = {"done": 0, "total": len(todo), "failed": 0,
                             "started_at": _utcnow().isoformat(), "finished_at": None}

            def one(sym):
                try:
                    hint = sectors.get(sym)
                    refresh_symbol(sym, in_universe=True, sector_hint=hint if hint not in (None, "", "Diversified") else None,
                                   with_detail=True)
                except Exception:
                    self.progress["failed"] += 1
                finally:
                    self.progress["done"] += 1
                    time.sleep(0.3)

            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="fund") as pool:
                list(pool.map(one, todo))
            self._refresh_extended(syms, rows)
            self.progress["finished_at"] = _utcnow().isoformat()
            if todo:
                logger.info("Fundamentals refreshed: %s ok, %s failed", self.progress["done"] - self.progress["failed"],
                            self.progress["failed"])
            return self.progress
        finally:
            self.running = False


    def _refresh_extended(self, universe_syms, rows):
        """The live screener covers every NSE stock: keep a lighter daily snapshot (no statements) for the rest too."""
        if os.environ.get("SCREENER_ALL_FUNDAMENTALS", "1") != "1":
            return
        try:
            import screener_live
            if not getattr(screener_live.live, "_started", False):
                return                                # screener not running (tests, DISABLE_SCREENER): nothing to extend
            for _ in range(30):                       # it loads NSE's full list shortly after start-up
                if screener_live.live.universe:
                    break
                time.sleep(10)
            others = [x for x in screener_live.live.symbols() if x not in universe_syms]
        except Exception as e:
            logger.warning("Extended fundamentals skipped: %s", e)
            return
        todo = [x for x in others if _is_stale(rows.get(x))]
        if not todo:
            return
        self.progress.update(extended_total=len(todo), extended_done=0)

        def one(sym):
            try:
                refresh_symbol(sym, in_universe=False)
            except Exception:
                pass
            finally:
                self.progress["extended_done"] += 1
                time.sleep(0.5)

        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="fund-x") as pool:
            list(pool.map(one, todo))
        logger.info("Extended fundamentals refreshed for %s stocks", len(todo))


refresher = FundamentalsRefresher()


# ------------------------------------------------------------------ screener

def screen(filters: Dict[str, Dict[str, float]], sector: Optional[str] = None, q: str = "", sort: str = "market_cap_cr",
           order: str = "desc", limit: int = 100, offset: int = 0, universe_only: bool = True) -> Dict:
    """filters: {field: {"min": x, "max": y}}. Stocks missing a filtered value are excluded (as Screener.in does)."""
    for f in filters:
        if f not in SCREEN_FIELDS:
            raise FundamentalsError(f"Unknown filter field: {f}")
    if sort not in SCREEN_FIELDS and sort not in ("symbol", "name", "sector"):
        raise FundamentalsError(f"Cannot sort by {sort}")
    with Session(engine) as s:
        # Keep every stock with usable data, not just those Yahoo gave a market cap for
        stmt = select(Fundamentals).where(or_(Fundamentals.market_cap_cr != None,  # noqa: E711
                                              Fundamentals.pe != None,  # noqa: E711
                                              Fundamentals.revenue_cr != None))  # noqa: E711
        if universe_only:
            stmt = stmt.where(Fundamentals.in_universe == True)  # noqa: E712
        rows = [serialize(r) for r in s.exec(stmt).all()]
    for r in rows:
        if r.get("market_cap_cr") is None:
            r["market_cap_cr"] = estimate_market_cap_cr(r)
    sectors = sorted({r["sector"] for r in rows if r["sector"]})
    ql = q.strip().lower()
    out = []
    for r in rows:
        if sector and r["sector"] != sector:
            continue
        if ql and ql not in r["symbol"].lower() and ql not in (r["name"] or "").lower():
            continue
        ok = True
        for f, rng in filters.items():
            v = r.get(f)
            if v is None or (rng.get("min") is not None and v < rng["min"]) or (rng.get("max") is not None and v > rng["max"]):
                ok = False
                break
        if ok:
            out.append(r)
    has = [r for r in out if r.get(sort) not in (None, "")]
    has.sort(key=lambda r: r[sort].lower() if isinstance(r[sort], str) else r[sort], reverse=order != "asc")
    out = has + [r for r in out if r.get(sort) in (None, "")]      # missing values always last
    newest = max((_aware(r["updated_at"]) for r in rows if r.get("updated_at")), default=None)
    return {"total": len(out), "universe_count": len(rows), "results": out[offset:offset + limit], "sectors": sectors,
            "fields": {k: {"label": v[0], "unit": v[1]} for k, v in SCREEN_FIELDS.items()},
            "updated_at": newest.isoformat() if newest else None, "refresh": refresher.progress,
            "refreshing": refresher.running, "source": "Yahoo Finance (company filings), refreshed daily"}


def background_enabled() -> bool:
    return os.environ.get("DISABLE_FUNDAMENTALS") != "1"
