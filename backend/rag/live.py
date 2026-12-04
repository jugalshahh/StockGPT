"""
Live tools for the Copilot: everything happening on the website, fetched at question time.

The retriever (rag/retriever.py) searches stored text. These tools add *live, structured* data so the Copilot
can answer about any symbol or section regardless of which chart is open:

  quotes      live LTP / change / day range for any stock or index named in the question
  snapshot    compact technical read (trend, EMAs, RSI, ATR, S/R, higher-TF bias) for non-open symbols
  market      market overview: headline indices, India VIX, sector-index leaders & laggards, market status
  movers      top gainers / losers in the user's watchlist (or large caps when logged out)
  top_news    exactly what the News Screener shows (market intelligence / global macro / live feed),
              filterable by sector and sentiment
  earnings    upcoming results from the earnings calendar, filterable by period and symbol
  trades      detailed trade report for any time period ("last week", "in October", "since 1 Nov")
  portfolio   live positions with mark-to-market P&L, cash, pending orders
  status      market open/closed and IST time
  sizing      position-size calculator from risk % / amount, entry and stop

Every tool returns Doc objects whose text is already human-readable, so the same output feeds the LLM prompt
and the offline (no-AI) answer.
"""
import logging
import re
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlmodel import Session, select

from rag.periods import IST, parse_period
from rag.retriever import Doc

logger = logging.getLogger("stockgpt.rag.live")
_POOL = ThreadPoolExecutor(max_workers=12, thread_name_prefix="copilot-live")

# ------------------------------------------------------------------ intent patterns

RX = {
    "fundamentals": re.compile(r"\b(p/?e|pe ratio|price to earnings|p/?b|price to book|roe|roce|roa|return on (?:equity|capital)|"
                               r"fundamentals?|financials|valuation|market cap(?:italisation|italization)?|mcap|debt to equity|"
                               r"debt/equity|d/e|dividend yield|eps|book value|promoter(?:s)?(?: holding)?|shareholding|"
                               r"institutional holding|fii holding|operating margin|net margin|profit margin|peg|ev/ebitda|"
                               r"sales growth|revenue growth|profit growth|cagr)\b", re.I),
    "price": re.compile(r"\b(ltp|price|prices|quote|quotes|trading at|how much is|cmp|current (?:price|level|value)|"
                        r"level of|value of|where is .{1,25} trading|kitna|rate)\b", re.I),
    "market": re.compile(r"\b(market (?:today|now|overview|update|summary|mood|sentiment|breadth|doing|wrap|pulse)|"
                         r"how(?:'s| is| was) the market|overall market|indices|index levels|"
                         r"(?:nifty|sensex|bank ?nifty)(?: 50)? (?:today|now)|market status today)\b", re.I),
    "sectors": re.compile(r"\b(sector(?:s|al)? (?:performance|doing|leaders?|laggards?|rotation|today|wise)|"
                          r"which sectors?|best (?:performing )?sectors?|worst (?:performing )?sectors?|sector indices)\b", re.I),
    "movers": re.compile(r"\b(gainers?|losers?|movers?|top performing|best performing|worst performing|"
                         r"biggest (?:gain|gainer|fall|drop|move)\w*|up the most|down the most|"
                         r"(?:top|best|worst) stocks? (?:today|in my watchlist))\b", re.I),
    "top_news": re.compile(r"\b(news|headlines?|stories|what(?:'s| is) happening|any updates?|breaking)\b", re.I),
    "global": re.compile(r"\b(global|world|international|macro|fed|fomc|us market|wall street|crude|brent|gold|"
                         r"dollar|geopolit\w*|ecb|china|war|tariffs?)\b", re.I),
    "earnings": re.compile(r"\b(earnings?|results? (?:calendar|season|dates?|this|next|upcoming|today|tomorrow)|"
                           r"upcoming results?|board meetings?|quarterly results?|q[1-4] results?|reporting)\b", re.I),
    "trades": re.compile(r"\b(my )?(trades?|trading|p&l|pnl|profit|loss(?:es)?|performance|win rate|trade summary|"
                         r"trade report|trade history|how (?:did|have) i (?:do|done|trade|perform))\b", re.I),
    "portfolio": re.compile(r"\b(portfolio|positions?|holdings?|invested|cash|balance|net worth|unreali[sz]ed|mtm|"
                            r"exposure|open trades?|pending orders?|my orders?)\b", re.I),
    "status": re.compile(r"\b(market (?:open|closed|timings?|hours)|is (?:the )?market (?:open|closed)|"
                         r"when does (?:the )?market (?:open|close)|trading hours)\b", re.I),
    "sizing": re.compile(r"\b(position siz\w*|how many (?:shares|qty|quantity|stocks)|what quantity|quantity should i|"
                         r"risk (?:of )?(?:₹|rs\.?|inr)?\s?\d|lot size|risk per trade)\b", re.I),
    "summary": re.compile(r"\b(summari[sz]e|summary|review|analy[sz]e|break ?down|explain|walk me through|how did)\b.{0,40}"
                          r"\b(last|latest|recent|previous|that|my)\b.{0,25}\btrades?\b|\blast trade\b|\btrade\s?#\s?\d+|"
                          r"\blast\s+\d{1,2}\s+trades\b", re.I),
    "backtest": re.compile(r"\b(back-?test\w*|test (?:a |the |an )?(?:strategy|ema|rsi|macd|supertrend|breakout|bollinger|"
                           r"golden cross|crossover)|how would .{1,40} strategy (?:have )?(?:done|performed))\b", re.I),
    "alerts": re.compile(r"\b(my alerts?|alerts? (?:fired|triggered|status|log)|did (?:any|my) alerts?|strategy alerts?|"
                         r"which alerts?|signals? (?:fired|triggered))\b", re.I),
    "compare": re.compile(r"\b(compare|comparison|vs\.?|versus|better (?:buy|stock|pick|investment)|which (?:one )?is better)\b", re.I),
}

SENTIMENT_RX = [(re.compile(r"\b(bullish|positive|good|optimistic|upbeat)\b", re.I), "BULLISH"),
                (re.compile(r"\b(bearish|negative|bad|pessimistic|worrying)\b", re.I), "BEARISH")]

SECTOR_WORDS = [
    (r"\bbank\w*|financ\w*|nbfc|lender", "Banking & Financials"),
    (r"\bIT\b|\binformation technology\b|\btech\b|\bsoftware\b", "Information Technology"),
    (r"\bauto\w*|vehicle|\bev\b|\bcars?\b", "Automobile"),
    (r"\benergy\b|\boil\b|\bgas\b|refin\w*", "Energy, Oil & Gas"),
    (r"\bpower\b|utilit\w*|electricity", "Power & Utilities"),
    (r"\bpharma\w*|health\w*|hospital|drug", "Pharmaceuticals & Healthcare"),
    (r"\bmetals?\b|mining|steel|alumin\w*|copper", "Metals & Mining"),
    (r"\bfmcg\b|consumer", "FMCG & Consumer"),
    (r"\btelecom\b|\bmedia\b", "Telecom & Media"),
    (r"\binfra\w*|capital goods|construction", "Infrastructure & Capital Goods"),
    (r"\bdefen[cs]e\b|aerospace", "Defence & Aerospace"),
    (r"\brealty\b|real estate|housing", "Realty"),
    (r"\bchemicals?\b", "Chemicals"),
]

def detect_sector(query: str) -> Optional[str]:
    """Sector named in the question. 'IT' only counts in capitals so the pronoun 'it' doesn't match."""
    for pat, name in SECTOR_WORDS:
        flags = 0 if name == "Information Technology" else re.I
        if name == "Information Technology":
            pat = r"\bIT\b|\b(?i:information technology|tech|software)\b"
        if re.search(pat, query, flags):
            return name
    return None


HEADLINE_INDICES = ["NIFTY50", "SENSEX", "BANKNIFTY", "FINNIFTY", "NIFTYMIDCAP100", "NIFTYSMLCAP100", "INDIAVIX"]
SECTOR_INDICES = ["NIFTYIT", "BANKNIFTY", "NIFTYAUTO", "NIFTYPHARMA", "NIFTYFMCG", "NIFTYMETAL", "NIFTYREALTY",
                  "NIFTYENERGY", "NIFTYMEDIA", "NIFTYPSUBANK", "NIFTYPVTBANK", "NIFTYINFRA", "NIFTYOILGAS",
                  "NIFTYCONSRDURBL", "NIFTYHEALTHCARE", "NIFTYINDDEFENCE"]
LARGE_CAPS = ["RELIANCE", "HDFCBANK", "ICICIBANK", "INFY", "TCS", "BHARTIARTL", "SBIN", "ITC", "LT", "KOTAKBANK",
              "AXISBANK", "HINDUNILVR", "BAJFINANCE", "MARUTI", "SUNPHARMA", "M&M", "TITAN", "NTPC", "ULTRACEMCO", "HCLTECH"]


def _q(sym: str) -> Dict[str, Any]:
    from market_data import market_data
    try:
        return market_data.get_live_quote(sym)
    except Exception as e:
        return {"symbol": sym, "price_unavailable": True, "error": str(e)}


def _candle_quote(sym: str) -> Optional[Dict[str, Any]]:
    """Fallback when Yahoo's quote endpoint is slow/unavailable: derive LTP and change from daily candles."""
    from market_data import market_data
    try:
        c = market_data.get_historical_candles(sym, interval="1d", period="5d")
        if getattr(market_data, "_last_candles_synthetic", False) or not c or len(c) < 2:
            return None
        last, prev = c[-1], c[-2]
        chg = last["close"] - prev["close"]
        return {"symbol": sym, "ltp": last["close"], "prev_close": prev["close"], "open": last["open"],
                "high": last["high"], "low": last["low"], "change": round(chg, 2),
                "change_percent": round(100 * chg / prev["close"], 2) if prev["close"] else 0.0,
                "volume": last.get("volume", 0), "from_candles": True}
    except Exception:
        return None


def _quotes(symbols: List[str], timeout: float = 15.0) -> Dict[str, Dict[str, Any]]:
    futs = {s: _POOL.submit(_q, s) for s in dict.fromkeys(symbols)}
    out = {}
    deadline = time.time() + timeout
    for s, f in futs.items():
        try:
            out[s] = f.result(timeout=max(0.1, deadline - time.time()))
        except FutTimeout:
            out[s] = {"symbol": s, "price_unavailable": True, "error": "timeout"}
        if out[s].get("price_unavailable"):
            out[s] = _candle_quote(s) or out[s]
    return out


def _name(sym: str) -> str:
    from indices import INDICES
    if sym in INDICES:
        return INDICES[sym]["name"]
    try:
        from rag.retriever import local_rag
        return local_rag._company_names.get(sym, sym)
    except Exception:
        return sym


def _fmt_level(sym: str, v: Any) -> str:
    from indices import is_index
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "n/a"
    return f"{v:,.2f}" if is_index(sym) else f"₹{v:,.2f}"


def _market_open() -> bool:
    from market_data import market_data
    return market_data.is_market_open()


def _now_ist() -> datetime:
    return datetime.now(IST)


def _session_note() -> str:
    return ("market is OPEN - prices are live (Yahoo data can lag a few minutes)" if _market_open()
            else "market is CLOSED - prices are the last close")


# ------------------------------------------------------------------ tools

def tool_quotes(symbols: List[str]) -> List[Doc]:
    from indices import is_index
    quotes = _quotes(symbols)
    docs = []
    for s in symbols:
        q = quotes.get(s) or {}
        if q.get("price_unavailable"):
            text = f"{s} ({_name(s)}): live price unavailable right now (symbol may be delisted, renamed or Yahoo is not responding)."
        else:
            unit = "points" if is_index(s) else ""
            text = (f"{s} ({_name(s)}){' - INDEX, view-only' if is_index(s) else ''}: LTP {_fmt_level(s, q.get('ltp'))} {unit}, "
                    f"change {q.get('change', 0):+,.2f} ({q.get('change_percent', 0):+.2f}%) vs previous close "
                    f"{_fmt_level(s, q.get('prev_close'))}. Day open {_fmt_level(s, q.get('open'))}, high "
                    f"{_fmt_level(s, q.get('high'))}, low {_fmt_level(s, q.get('low'))}"
                    + (f", volume {int(q.get('volume') or 0):,}" if not is_index(s) else "")
                    + f". ({_session_note()}; as of {_now_ist():%d %b %H:%M} IST)")
        docs.append(Doc(kind="quote", title=f"Live quote: {s}", text=text, date=_now_ist(), symbols=(s,),
                        meta={"source": "Live market data"}))
    return docs


def _compact_snapshot(sym: str, timeframe: str) -> Optional[str]:
    from ai_context import build_quantitative_market_snapshot
    from market_data import market_data
    period = {"1m": "1d", "5m": "5d", "15m": "5d", "30m": "1mo", "1h": "1mo", "2h": "3mo", "4h": "3mo"}.get(timeframe, "6mo")
    candles = market_data.get_historical_candles(sym, interval=timeframe, period=period)[-400:]
    if not candles or len(candles) < 20:
        return None
    macro = market_data.get_historical_candles(sym, interval="1d", period="6mo") if timeframe != "1d" else None
    snap = build_quantitative_market_snapshot(symbol=sym, timeframe=timeframe, candles=candles, macro_candles=macro)
    if snap.get("error"):
        return None
    t, m, v, lv = snap.get("trend", {}), snap.get("momentum", {}), snap.get("volatility", {}), snap.get("key_levels", {})
    mac = snap.get("macro_multi_tf") or {}
    f = lambda x: _fmt_level(sym, x)
    parts = [
        f"{sym} technicals on {timeframe}: bias {t.get('bias')} ({t.get('status')}).",
        f"Price {f(snap.get('current_ltp'))}; EMA9 {f(t.get('ema_9'))}, EMA21 {f(t.get('ema_21'))}, EMA50 {f(t.get('ema_50'))}.",
        f"RSI(14) {m.get('rsi_14')} - {m.get('condition')}. ATR(14) {f(v.get('atr_14'))} ({v.get('atr_pct_of_price')}% of price).",
        f"Supports {', '.join(f(x) for x in (lv.get('nearest_supports') or [])[:3]) or 'none nearby'}; "
        f"resistances {', '.join(f(x) for x in (lv.get('nearest_resistances') or [])[:3]) or 'none nearby'}.",
    ]
    if mac:
        parts.append(f"Daily trend {mac.get('macro_bias')} - {mac.get('alignment_with_current')}.")
    return " ".join(parts)


def tool_snapshots(symbols: List[str], timeframe: str) -> List[Doc]:
    futs = {s: _POOL.submit(_compact_snapshot, s, timeframe) for s in symbols}
    docs = []
    for s, fut in futs.items():
        try:
            text = fut.result(timeout=15)
        except Exception as e:
            logger.warning("snapshot %s failed: %s", s, e)
            text = None
        if text:
            docs.append(Doc(kind="snapshot", title=f"Technical read: {s} ({timeframe})", text=text, date=_now_ist(),
                            symbols=(s,), meta={"source": "Computed from live candles"}))
    return docs


def tool_status() -> List[Doc]:
    now = _now_ist()
    open_ = _market_open()
    if open_:
        text = f"NSE is OPEN now ({now:%A %d %b, %H:%M} IST). Regular session 09:15-15:30 IST, Monday-Friday."
    else:
        nxt = now
        if now.weekday() < 5 and now.hour * 60 + now.minute < 9 * 60 + 15:
            when = "today at 09:15 IST"
        else:
            nxt = now + timedelta(days=1)
            while nxt.weekday() >= 5:
                nxt += timedelta(days=1)
            when = f"{nxt:%A %d %b} at 09:15 IST"
        text = (f"NSE is CLOSED now ({now:%A %d %b, %H:%M} IST). Next regular session opens {when} "
                f"(exchange holidays not accounted for). Session hours 09:15-15:30 IST, Monday-Friday.")
    return [Doc(kind="status", title="Market status", text=text, date=now, meta={"source": "Exchange calendar"})]


def tool_market(include_sectors: bool = True) -> List[Doc]:
    syms = HEADLINE_INDICES + (SECTOR_INDICES if include_sectors else [])
    quotes = _quotes(syms)
    lines = []
    for s in HEADLINE_INDICES:
        q = quotes.get(s) or {}
        if not q.get("price_unavailable"):
            lines.append(f"{_name(s)} {float(q['ltp']):,.2f} ({q.get('change_percent', 0):+.2f}%)")
    text = f"Headline indices ({_session_note()}, {_now_ist():%d %b %H:%M} IST): " + "; ".join(lines) + "."
    vix = quotes.get("INDIAVIX") or {}
    if vix.get("ltp"):
        lvl = float(vix["ltp"])
        mood = "calm (low fear)" if lvl < 13 else "normal" if lvl < 18 else "elevated fear" if lvl < 25 else "high fear"
        text += f" India VIX {lvl:.2f} = {mood}."
    docs = [Doc(kind="market", title="Market overview: headline indices", text=text, date=_now_ist(),
                symbols=tuple(HEADLINE_INDICES), meta={"source": "Live index data"})]
    if include_sectors:
        rows = sorted(((s, quotes[s]) for s in SECTOR_INDICES if s in quotes and not quotes[s].get("price_unavailable")),
                      key=lambda x: -(x[1].get("change_percent") or 0))
        if rows:
            fmt = lambda r: f"{_name(r[0])} {r[1].get('change_percent', 0):+.2f}%"
            text = ("Sector indices ranked by today's change - leaders: " + ", ".join(fmt(r) for r in rows[:4])
                    + "; laggards: " + ", ".join(fmt(r) for r in rows[-4:][::-1]) + ". Full ranking: "
                    + ", ".join(fmt(r) for r in rows) + ".")
            docs.append(Doc(kind="market", title="Sector performance today", text=text, date=_now_ist(),
                            symbols=tuple(r[0] for r in rows), meta={"source": "Live sector indices"}))
    return docs


def tool_movers(watchlist: List[str]) -> List[Doc]:
    from indices import is_index
    universe = [s for s in watchlist if not is_index(s)] or LARGE_CAPS
    label = "your watchlist" if watchlist else "large-cap stocks"
    quotes = _quotes(universe)
    rows = sorted(((s, q) for s, q in quotes.items() if not q.get("price_unavailable")),
                  key=lambda x: -(x[1].get("change_percent") or 0))
    if not rows:
        return []
    fmt = lambda r: f"{r[0]} ₹{float(r[1]['ltp']):,.2f} ({r[1].get('change_percent', 0):+.2f}%)"
    gainers = [r for r in rows if (r[1].get("change_percent") or 0) > 0][:5]
    losers = [r for r in rows[::-1] if (r[1].get("change_percent") or 0) < 0][:5]
    text = (f"Movers in {label} ({_session_note()}): top gainers - {', '.join(fmt(r) for r in gainers) or 'none'}; "
            f"top losers - {', '.join(fmt(r) for r in losers) or 'none'}. Full list by change: "
            + ", ".join(fmt(r) for r in rows) + ".")
    return [Doc(kind="movers", title=f"Top gainers & losers ({label})", text=text, date=_now_ist(),
                symbols=tuple(r[0] for r in rows), meta={"source": "Live market data"})]


def _with_timeout(fn, timeout: float, default):
    try:
        return _POOL.submit(fn).result(timeout=timeout)
    except Exception as e:
        logger.warning("live tool timed out/failed: %s", e)
        return default


def tool_top_news(query: str, symbols: List[str], limit: int = 8) -> List[Doc]:
    """Pulls the same ranked lists the News Screener shows."""
    from unified_news_pipeline import unified_news_pipeline as unp
    sentiment = next((v for rx, v in SENTIMENT_RX if rx.search(query)), None)
    sector = detect_sector(query)
    wants_global = bool(RX["global"].search(query))
    wants_latest = bool(re.search(r"\b(latest|just in|breaking|newest|recent|live feed|last hour)\b", query, re.I))
    lists: List[Tuple[str, List[Dict[str, Any]]]] = []
    if wants_global:
        lists.append(("News Screener · Global Macro", _with_timeout(lambda: unp.get_global_macro(limit=limit), 10, [])))
    if not wants_global or sector or sentiment:
        lists.append(("News Screener · Market Intelligence",
                      _with_timeout(lambda: unp.get_market_intelligence(sector=sector, sentiment=sentiment, limit=limit), 10, [])))
    if wants_latest:
        lists.append(("News Screener · Live Feed", _with_timeout(lambda: unp.get_live_news_feed(limit=limit), 10, [])))
    docs, seen = [], set()
    for label, items in lists:
        for a in items or []:
            title = a.get("title") or ""
            if not title or title in seen:
                continue
            seen.add(title)
            try:
                date = datetime.fromisoformat(a["published_at_raw"]) if a.get("published_at_raw") else None
                if date and date.tzinfo is None:
                    date = date.replace(tzinfo=timezone.utc)
            except ValueError:
                date = None
            docs.append(Doc(kind="news", title=title, text=a.get("summary") or "", date=date, url=a.get("link"),
                            symbols=tuple(a.get("symbols") or [])[:4],
                            meta={"source": a.get("source"), "sentiment": a.get("sentiment"), "impact": a.get("impact"),
                                  "priority": a.get("priority_score"), "priority_label": a.get("priority"),
                                  "sector": a.get("sector"), "summary": (a.get("summary") or "")[:350], "list": label}))
    filt = " ".join(x for x in [sector, sentiment and sentiment.lower()] if x)
    if docs:
        header = Doc(kind="screener", title=f"Top stories from the News Screener{' (' + filt + ')' if filt else ''}",
                     text=f"{len(docs)} stories, ranked by the screener's significance score with recency decay: "
                          + "; ".join(f"[{d.meta.get('priority_label')}] {d.title} ({d.meta.get('source')}, "
                                      f"{d.date.astimezone(IST):%d %b %H:%M} IST, {str(d.meta.get('sentiment')).lower()})"
                                      if d.date else d.title for d in docs[:limit]) + ".",
                     date=_now_ist(), meta={"source": "News Screener"})
        return [header] + docs[:limit]
    return []


def tool_earnings(query: str, symbols: List[str]) -> List[Doc]:
    """Same source as the News Screener's Earnings tab (EarningsEvent table), filtered by period / symbol."""
    from models import CompanyMetadata, EarningsEvent, engine
    period = parse_period(query, future=True)
    today = _now_ist().date()
    start = period[0].date() if period else today
    end = period[1].date() if period else today + timedelta(days=45)
    with Session(engine) as s:
        q = select(EarningsEvent).where(EarningsEvent.event_date >= start.isoformat(),
                                        EarningsEvent.event_date < end.isoformat())
        if symbols:
            q = select(EarningsEvent).where(EarningsEvent.symbol.in_(symbols), EarningsEvent.event_date >= today.isoformat())
        events = s.exec(q.order_by(EarningsEvent.event_date).limit(60)).all()
        sectors = {c.symbol: c.sector for c in s.exec(select(CompanyMetadata).where(
            CompanyMetadata.symbol.in_([e.symbol for e in events] or ["-"]))).all()}
    label = period[2] if period else "next 45 days"
    if symbols and not events:
        text = (f"No upcoming results date is on the earnings calendar yet for {', '.join(symbols)} - the company has "
                f"not filed a board-meeting notice with the exchange.")
        return [Doc(kind="earnings", title=f"Earnings calendar: {', '.join(symbols)}", text=text, date=_now_ist(),
                    symbols=tuple(symbols), meta={"source": "Earnings calendar"})]
    if not events:
        return [Doc(kind="earnings", title=f"Earnings calendar ({label})",
                    text=f"No board meetings / results are scheduled on the earnings calendar for {label}.",
                    date=_now_ist(), meta={"source": "Earnings calendar"})]
    seen, rows = set(), []
    for e in events:
        if e.symbol in seen:
            continue
        seen.add(e.symbol)
        try:
            d = datetime.strptime(e.event_date, "%Y-%m-%d").strftime("%a %d %b")
        except ValueError:
            d = e.event_date
        rows.append(f"{d}: {e.company_name} ({e.symbol}{', ' + sectors[e.symbol] if sectors.get(e.symbol) else ''}) - "
                    f"{e.purpose}{', ' + e.timing if e.timing and 'not disclosed' not in e.timing.lower() else ''}")
    text = f"{len(rows)} companies on the earnings calendar ({label}): " + "; ".join(rows[:30]) + "."
    return [Doc(kind="earnings", title=f"Upcoming earnings ({label})", text=text, date=_now_ist(),
                symbols=tuple(seen)[:20], url="https://www.nseindia.com/companies-listing/corporate-filings-event-calendar",
                meta={"source": "Earnings calendar (NSE event calendar)"})]


def tool_trades(session: Session, user, query: str) -> List[Doc]:
    """Detailed trade report for the period named in the question (lifetime when none)."""
    from models import Trade, TradeJournal
    period = parse_period(query) or (datetime(2000, 1, 1, tzinfo=IST), _now_ist() + timedelta(days=1), "lifetime")
    start, end, label = period
    s_utc, e_utc = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    trades = session.exec(select(Trade).where(Trade.user_id == user.id, Trade.timestamp >= s_utc, Trade.timestamp < e_utc)
                          .order_by(Trade.timestamp)).all()
    if not trades:
        total = session.exec(select(Trade).where(Trade.user_id == user.id)).first()
        hint = "" if total else " You haven't placed any trades yet."
        return [Doc(kind="trades_report", title=f"Trade report: {label}",
                    text=f"No trades between {start:%d %b %Y} and {(end - timedelta(seconds=1)):%d %b %Y} ({label}).{hint}",
                    meta={"source": "Your trade book"})]
    journals = {j.trade_id: j for j in session.exec(select(TradeJournal).where(
        TradeJournal.user_id == user.id, TradeJournal.trade_id.in_([t.id for t in trades]))).all()}
    ist = lambda t: (t.timestamp if t.timestamp.tzinfo else t.timestamp.replace(tzinfo=timezone.utc)).astimezone(IST)
    side = lambda t: getattr(t.order_type, "value", t.order_type)
    closes = [t for t in trades if side(t) == "SELL" or abs(t.realized_pnl or 0) > 1e-9]
    wins = [t for t in closes if (t.realized_pnl or 0) > 0]
    losses = [t for t in closes if (t.realized_pnl or 0) < 0]
    net = sum(t.realized_pnl or 0 for t in closes)
    gp, gl = sum(t.realized_pnl for t in wins), -sum(t.realized_pnl for t in losses)
    charges = sum(t.total_charges or 0 for t in trades)
    turnover = sum(t.turnover or 0 for t in trades)

    by_sym: Dict[str, Dict[str, float]] = defaultdict(lambda: defaultdict(float))
    by_day: Dict[str, float] = defaultdict(float)
    for t in trades:
        b = by_sym[t.symbol]
        b["fills"] += 1
        b["buy_qty" if side(t) == "BUY" else "sell_qty"] += t.quantity
        b["pnl"] += t.realized_pnl or 0
        b["charges"] += t.total_charges or 0
        if t in closes:
            b["closes"] += 1
            b["wins"] += 1 if (t.realized_pnl or 0) > 0 else 0
            by_day[ist(t).strftime("%d %b %Y")] += t.realized_pnl or 0
    # streaks
    best_streak = worst_streak = cur = 0
    for t in closes:
        r = t.realized_pnl or 0
        cur = (cur + 1 if cur >= 0 else 1) if r > 0 else (cur - 1 if cur <= 0 else -1)
        best_streak, worst_streak = max(best_streak, cur), min(worst_streak, cur)
    products = defaultdict(int)
    for t in trades:
        products[getattr(t.product_type, "value", t.product_type)] += 1

    lines = [f"Trade report - {label} ({start:%d %b %Y} to {(end - timedelta(seconds=1)):%d %b %Y}):",
             f"- {len(trades)} fills ({sum(1 for t in trades if side(t) == 'BUY')} buys, {sum(1 for t in trades if side(t) == 'SELL')} sells) "
             f"across {len(by_sym)} symbols; turnover ₹{turnover:,.0f}; product mix " + ", ".join(f"{k} {v}" for k, v in products.items()) + ".",
             f"- Closed trades {len(closes)}: {len(wins)} wins / {len(losses)} losses"
             + (f", win rate {100 * len(wins) / len(closes):.1f}%" if closes else "") + ".",
             f"- Net realized P&L ₹{net:,.2f} (after sell-side charges); total charges paid ₹{charges:,.2f}."]
    if wins:
        lines.append(f"- Average win ₹{gp / len(wins):,.2f}; largest win ₹{max(t.realized_pnl for t in wins):,.2f} "
                     f"({max(wins, key=lambda t: t.realized_pnl).symbol}).")
    if losses:
        lines.append(f"- Average loss ₹{-gl / len(losses):,.2f}; largest loss ₹{min(t.realized_pnl for t in losses):,.2f} "
                     f"({min(losses, key=lambda t: t.realized_pnl).symbol}).")
    if gl > 0:
        lines.append(f"- Profit factor {gp / gl:.2f}; expectancy per closed trade ₹{net / len(closes):,.2f}.")
    if closes:
        lines.append(f"- Longest winning streak {best_streak}, longest losing streak {abs(worst_streak)}.")
    if len(by_day) > 1:
        bd = max(by_day.items(), key=lambda x: x[1]); wd = min(by_day.items(), key=lambda x: x[1])
        lines.append(f"- Best day {bd[0]} (₹{bd[1]:,.2f}); worst day {wd[0]} (₹{wd[1]:,.2f}); {len(by_day)} trading days with exits.")
    elif by_day:
        d0, v0 = next(iter(by_day.items()))
        lines.append(f"- All exits happened on {d0} (₹{v0:,.2f}).")
    sym_rows = sorted(by_sym.items(), key=lambda x: -x[1]["pnl"])
    lines.append("- By symbol: " + "; ".join(
        f"{s} ₹{b['pnl']:,.2f} ({int(b['fills'])} fills, {int(b['wins'])}/{int(b['closes'])} wins, bought {int(b['buy_qty'])}, sold {int(b['sell_qty'])})"
        for s, b in sym_rows[:12]) + ".")
    if journals:
        emo, setup, plan = defaultdict(float), defaultdict(float), defaultdict(float)
        for t in closes:
            j = journals.get(t.id)
            if j:
                if j.emotion:
                    emo[j.emotion] += t.realized_pnl or 0
                if j.setup:
                    setup[j.setup] += t.realized_pnl or 0
                if j.followed_plan is not None:
                    plan["followed plan" if j.followed_plan else "broke plan"] += t.realized_pnl or 0
        if emo:
            lines.append("- P&L by emotion: " + ", ".join(f"{k} ₹{v:,.0f}" for k, v in sorted(emo.items(), key=lambda x: x[1])) + ".")
        if setup:
            lines.append("- P&L by setup: " + ", ".join(f"{k} ₹{v:,.0f}" for k, v in sorted(setup.items(), key=lambda x: -x[1])) + ".")
        if plan:
            lines.append("- P&L by plan discipline: " + ", ".join(f"{k} ₹{v:,.0f}" for k, v in plan.items()) + ".")
        notes = [f"{j.mistakes}" for j in journals.values() if j.mistakes][:5]
        if notes:
            lines.append("- Mistakes you journaled: " + " | ".join(notes) + ".")
        lessons = [f"{j.lessons}" for j in journals.values() if j.lessons][:5]
        if lessons:
            lines.append("- Lessons you journaled: " + " | ".join(lessons) + ".")
    lines.append(f"- Journaled {len(journals)} of {len(trades)} fills in this period.")
    recent = trades[-15:]
    lines.append("- Trades (latest last): " + "; ".join(
        f"{ist(t):%d %b %H:%M} {side(t)} {t.quantity} {t.symbol} @ ₹{t.price:,.2f}"
        + (f" P&L ₹{t.realized_pnl:,.2f}" if t in closes else "") for t in recent) + ".")
    return [Doc(kind="trades_report", title=f"Trade report: {label}", text="\n".join(lines), date=_now_ist(),
                symbols=tuple(s for s, _ in sym_rows[:8]), meta={"source": "Your trade book",
                "period": label, "net": round(net, 2), "closes": len(closes), "wins": len(wins)})]


def tool_portfolio(session: Session, user) -> List[Doc]:
    from engine import PaperTradingEngine
    from models import Order, OrderStatus, Position
    positions = session.exec(select(Position).where(Position.user_id == user.id, Position.quantity > 0)).all()
    quotes = _quotes([p.symbol for p in positions]) if positions else {}
    live = {s: q["ltp"] for s, q in quotes.items() if q.get("ltp") and not q.get("price_unavailable")}
    summ = PaperTradingEngine().get_portfolio_summary(user_id=user.id, live_prices=live, session=session)
    lines = [f"Portfolio now ({_session_note()}): cash ₹{summ['cash_balance']:,.2f}, invested ₹{summ['invested_value']:,.2f}, "
             f"current value ₹{summ['current_value']:,.2f}, unrealized P&L ₹{summ['unrealized_pnl']:,.2f}, "
             f"total portfolio value ₹{summ['total_portfolio_value']:,.2f}."]
    for p in summ.get("positions", []):
        lines.append(f"- {p['symbol']} {p['quantity']} @ avg ₹{p['avg_price']:,.2f} ({p['product_type']}), LTP ₹{float(p['ltp'] or 0):,.2f}, "
                     f"P&L ₹{p['unrealized_pnl']:,.2f} ({p.get('pnl_percentage', 0):+.2f}%)")
    if not summ.get("positions"):
        lines.append("- No open positions.")
    pend = session.exec(select(Order).where(Order.user_id == user.id, Order.status == OrderStatus.PENDING)).all()
    if pend:
        lines.append("Pending orders: " + "; ".join(
            f"#{o.id} {getattr(o.category, 'value', o.category)} {getattr(o.order_type, 'value', o.order_type)} {o.quantity} {o.symbol} @ ₹{o.price:,.2f}"
            + (f" trigger ₹{o.trigger_price:,.2f}" if o.trigger_price else "") + (f" target ₹{o.target_price:,.2f}" if o.target_price else "")
            for o in pend) + ".")
    return [Doc(kind="portfolio", title="Your live portfolio", text="\n".join(lines), date=_now_ist(),
                symbols=tuple(p["symbol"] for p in summ.get("positions", [])), meta={"source": "Your account"})]


def tool_sizing(query: str, symbol: Optional[str], user) -> List[Doc]:
    """Position size from risk: qty = risk / (entry - stop)."""
    num = r"(\d+(?:,\d{3})*(?:\.\d+)?)"
    cash = float(getattr(user, "balance", 0) or 0) if user else None
    risk_amt = None
    m = re.search(r"risk(?:ing)?\s*(?:of\s*)?" + num + r"\s*%", query, re.I) or re.search(num + r"\s*%\s*risk", query, re.I)
    risk_pct = float(m.group(1).replace(",", "")) if m else None
    m = re.search(r"risk(?:ing)?\s*(?:of\s*)?(?:₹|rs\.?|inr)\s*" + num, query, re.I) or re.search(r"(?:₹|rs\.?|inr)\s*" + num + r"\s*risk", query, re.I)
    if m:
        risk_amt = float(m.group(1).replace(",", ""))
    m = re.search(r"(?:stop(?:\s*loss)?|sl)\s*(?:at|of|@|=)?\s*(?:₹|rs\.?)?\s*" + num + r"(\s*%)?", query, re.I)
    stop_raw, stop_is_pct = (float(m.group(1).replace(",", "")), bool(m.group(2))) if m else (None, False)
    m = re.search(r"(?:entry|buy|enter)\s*(?:at|@|=)\s*(?:₹|rs\.?)?\s*" + num, query, re.I)
    entry = float(m.group(1).replace(",", "")) if m else None
    if entry is None and symbol:
        q = _q(symbol)
        entry = None if q.get("price_unavailable") else float(q["ltp"])
    if risk_amt is None and risk_pct is not None and cash:
        risk_amt = cash * risk_pct / 100
    if risk_amt is None and cash:
        risk_pct, risk_amt = 1.0, cash * 0.01
    missing = [n for n, v in (("entry price", entry), ("stop-loss", stop_raw), ("risk", risk_amt)) if v is None]
    if missing:
        text = ("Position-size calculator needs: " + ", ".join(missing) + ". Formula: quantity = risk amount / (entry - stop). "
                "Example: 'how many TCS shares with 1% risk and stop at 3400?'")
    else:
        stop = entry * (1 - stop_raw / 100) if stop_is_pct else stop_raw
        per_share = abs(entry - stop)
        if per_share <= 0:
            text = "Stop-loss must differ from the entry price."
        else:
            qty = int(risk_amt // per_share)
            cost = qty * entry
            affordable = int(cash // entry) if cash else None
            text = (f"Position size{' for ' + symbol if symbol else ''}: entry ₹{entry:,.2f}, stop ₹{stop:,.2f} (risk ₹{per_share:,.2f}/share, "
                    f"{100 * per_share / entry:.2f}%). Risk budget ₹{risk_amt:,.0f}"
                    + (f" ({risk_pct:g}% of ₹{cash:,.0f} cash)" if risk_pct and cash else "")
                    + f" -> buy {qty} shares (cost ₹{cost:,.0f})."
                    + (f" Cash only allows {affordable} shares, so cap the order at {min(qty, affordable)}." if affordable is not None and qty > affordable else "")
                    + " Targets at 1.5R/2R/3R: " + ", ".join(f"₹{entry + k * (entry - stop):,.2f}" for k in (1.5, 2, 3)) + ".")
    return [Doc(kind="calc", title="Position-size calculator", text=text, date=_now_ist(), meta={"source": "Calculator"})]


# ------------------------------------------------------------------ planner

def tool_fundamentals(symbols: List[str]) -> List[Doc]:
    """Stored fundamentals snapshot (refreshed daily from company filings via Yahoo) for up to 3 stocks."""
    import fundamentals as fd
    docs = []
    for s in symbols[:3]:
        try:
            d = fd.get_company(s, with_detail=True)
        except Exception as e:
            docs.append(Doc(kind="fundamentals", title=f"Fundamentals: {s}", text=f"{s}: fundamentals unavailable ({e}).",
                            date=_now_ist(), symbols=(s,), meta={"source": "Fundamentals"}))
            continue
        pct = lambda v: "n/a" if v is None else f"{v:.2f}%"  # noqa: E731
        num = lambda v, d=2: "n/a" if v is None else f"{v:,.{d}f}"  # noqa: E731
        fin = d.get("financials") or {}
        parts = [f"{s} ({d.get('name') or _name(s)}), sector {d.get('sector') or 'n/a'}: market cap Rs {num(d.get('market_cap_cr'), 0)} crore, "
                 f"price Rs {num(d.get('price'))}, P/E {num(d.get('pe'))}, forward P/E {num(d.get('forward_pe'))}, P/B {num(d.get('pb'))}, "
                 f"PEG {num(d.get('peg'))}, EV/EBITDA {num(d.get('ev_ebitda'))}, EPS (TTM) Rs {num(d.get('eps'))}, book value Rs {num(d.get('book_value'))}, "
                 f"dividend yield {pct(d.get('dividend_yield'))}, ROE {pct(d.get('roe'))}, ROCE {pct(d.get('roce'))}, ROA {pct(d.get('roa'))}, "
                 f"net margin {pct(d.get('profit_margin'))}, operating margin {pct(d.get('operating_margin'))}, revenue growth (latest quarter YoY) "
                 f"{pct(d.get('revenue_growth'))}, earnings growth {pct(d.get('earnings_growth'))}, debt/equity {num(d.get('debt_to_equity'))}, "
                 f"current ratio {num(d.get('current_ratio'))}, beta {num(d.get('beta'))}, 52-week high/low Rs {num(d.get('high_52w'))} / Rs {num(d.get('low_52w'))}."]
        sh = d.get("shareholding")
        if sh:
            parts.append(f"Shareholding: promoters/insiders {pct(sh.get('promoters'))}, institutions {pct(sh.get('institutions'))}, "
                         f"public & others {pct(sh.get('public_others'))}.")
        if fin.get("revenue_cagr") is not None or fin.get("profit_cagr") is not None:
            parts.append(f"Sales CAGR {pct(fin.get('revenue_cagr'))}, profit CAGR {pct(fin.get('profit_cagr'))} over the annual years reported.")
        ann = fin.get("annual") or []
        if ann:
            last = ann[-1]
            parts.append(f"Latest year {last['period']}: revenue Rs {num(last.get('revenue'), 0)} cr, operating profit Rs {num(last.get('operating_profit'), 0)} cr, "
                         f"net profit Rs {num(last.get('net_profit'), 0)} cr, EPS Rs {num(last.get('eps'))}.")
        q = fin.get("quarterly") or []
        if q:
            lq = q[-1]
            parts.append(f"Latest quarter {lq['period']}: revenue Rs {num(lq.get('revenue'), 0)} cr, net profit Rs {num(lq.get('net_profit'), 0)} cr.")
        docs.append(Doc(kind="fundamentals", title=f"Fundamentals: {s}", text=" ".join(parts).replace("Rs ", "\u20b9"),
                        date=_now_ist(), symbols=(s,), meta={"source": d.get("source", "Fundamentals")}))
    return docs


def plan_and_fetch(query: str, rag: Dict[str, Any], session: Optional[Session], user, active_symbol: str,
                   timeframe: str) -> Tuple[List[Doc], Dict[str, Any]]:
    """Decides which live tools the question needs, runs them (in parallel where independent) and returns
    (docs, info). info['about_active'] says whether the open chart is the subject of the question."""
    from indices import is_index
    t0 = time.time()
    intents = set(rag.get("intents") or [])
    explicit = [s for s in (rag.get("explicit_symbols") or []) if s]
    others = [s for s in explicit if s != active_symbol]
    refers_here = re.search(r"\b(this|the chart|here|current chart|open chart)\b", query, re.I)
    about_active = not others or bool(refers_here) or active_symbol in explicit
    hit = {k for k, rx in RX.items() if rx.search(query)}
    personal = bool(intents & {"portfolio", "journal"}) or bool(re.search(r"\bmy\b", query, re.I) and hit & {"trades", "portfolio"}) \
        or "summary" in hit
    tools: List[Tuple[str, Any]] = []
    from rag.deep import CANDLE_RX, TIME_RX, tool_backtest, tool_candle_lookup, tool_trade_summary
    ohlc_word = re.search(r"\b(open(?:ing|ed)?|high(?:est)?|low(?:est)?|clos(?:e|ed|ing)|volume|price)\b", query, re.I)
    past_day = re.search(r"\b(yesterday|on \d{1,2}(?:st|nd|rd|th)? [a-z]{3}|on [a-z]{3,9} \d{1,2}|on \d{1,2}[/-]\d{1,2}|"
                         r"on \d{4}-\d{2}-\d{2}|last (?:mon|tues|wednes|thurs|fri)day)\b", query, re.I)
    candle_q = bool(CANDLE_RX.search(query)) or (bool(ohlc_word) and (bool(TIME_RX.search(query)) or bool(past_day)))
    if candle_q:
        csym = (others or [active_symbol])[0]
        tools.append(("candle", lambda: tool_candle_lookup(query, csym, timeframe)))
    if "backtest" in hit:
        bsym = (others or [active_symbol])[0]
        tools.append(("backtest", lambda: tool_backtest(query, bsym)))

    # Any stock/index named in the question: live quote, plus a technical read when it isn't the open chart
    quote_syms = list(dict.fromkeys(others + ([active_symbol] if ("price" in hit and about_active) else [])))[:6]
    if candle_q and not ("compare" in hit):
        quote_syms = []  # an exact-candle question doesn't need today's quote noise
    if quote_syms and ("price" in hit or "compare" in hit or "chart" in intents or not (intents - {"chart"}) or others):
        tools.append(("quotes", lambda: tool_quotes(quote_syms)))
    chart_like = "chart" in intents or "compare" in hit
    snap_syms = others[:3] if chart_like and not candle_q and "backtest" not in hit else []
    if snap_syms:
        tools.append(("snapshot", lambda: tool_snapshots(snap_syms, timeframe)))
    if "status" in hit:
        tools.append(("status", tool_status))
    if "market" in hit or "sectors" in hit:
        tools.append(("market", lambda: tool_market(include_sectors=True)))
    if "movers" in hit:
        wl = []
        if user is not None and session is not None:
            from models import WatchlistItem
            wl = [w.symbol for w in session.exec(select(WatchlistItem).where(WatchlistItem.user_id == user.id)).all()]
        if re.search(r"\b(market|nifty|large ?caps?|overall|stocks today)\b", query, re.I) and "watchlist" not in query.lower():
            wl = []
        tools.append(("movers", lambda: tool_movers(wl)))
    news_q = ("news" in intents or "top_news" in hit or ("market" in hit and not others)) and not others
    if news_q:
        tools.append(("top_news", lambda: tool_top_news(query, explicit)))
    if "earnings" in intents or "earnings" in hit:
        tools.append(("earnings", lambda: tool_earnings(query, explicit)))
    if "fundamentals" in hit:
        fsyms = [x for x in (others or [active_symbol]) if not is_index(x)][:3]
        if fsyms:
            tools.append(("fundamentals", lambda: tool_fundamentals(fsyms)))
    if "sizing" in hit:
        sym = (others or [active_symbol])[0]
        tools.append(("sizing", lambda: tool_sizing(query, None if is_index(sym) else sym, user)))

    # Per-user tools run on the request's DB session (sequentially, after the parallel ones)
    user_tools = []
    if user is not None and session is not None and "alerts" in hit:
        from rag.deep import tool_alerts
        user_tools.append(("alerts", lambda: tool_alerts(session, user)))
    if user is not None and session is not None and "summary" in hit:
        user_tools.append(("trade_summary", lambda: tool_trade_summary(session, user, query)))
    if user is not None and session is not None and personal:
        if (hit & {"trades"} or intents & {"journal"} or parse_period(query)) and not ("summary" in hit and not parse_period(query)):
            user_tools.append(("trades", lambda: tool_trades(session, user, query)))
        if "portfolio" in hit or re.search(r"\bhow am i doing\b", query, re.I):
            user_tools.append(("portfolio", lambda: tool_portfolio(session, user)))

    futures = [(name, _POOL.submit(fn)) for name, fn in tools]
    docs: List[Doc] = []
    used = []
    for name, fn in user_tools:
        try:
            docs += fn()
            used.append(name)
        except Exception as e:
            logger.warning("live tool %s failed: %s", name, e)
    for name, fut in futures:
        try:
            got = fut.result(timeout=20)
            if got:
                docs += got
                used.append(name)
        except Exception as e:
            logger.warning("live tool %s failed: %s", name, e)

    order = ["alerts", "candle", "trade_summary", "backtest", "calc", "trades_report", "portfolio", "quote", "snapshot", "status", "market", "movers", "fundamentals", "earnings", "screener", "news"]
    docs.sort(key=lambda d: order.index(d.kind) if d.kind in order else len(order))
    needs_login = personal and user is None
    return docs, {"tools": used, "about_active": about_active, "other_symbols": others,
                  "needs_login": needs_login, "ms": round((time.time() - t0) * 1000)}
