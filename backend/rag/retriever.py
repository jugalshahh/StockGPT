"""
Local RAG retriever for the Copilot.

Corpora
  * shared (rebuilt in the background when news changes, at most every 2 minutes):
      help + trading-concept guide, news articles (last 30 days), company profiles (full NSE master),
      upcoming earnings events
  * per-user (built per request from the DB - small and always fresh):
      trades + journal entries, open positions, pending orders, watchlist, saved strategies,
      and a computed performance summary (win rate, P&L by symbol / setup / emotion ...)

Flow: route the question to intents -> detect symbols -> BM25 search each relevant corpus with
recency / symbol boosts -> diverse top-k -> numbered sources for the prompt + UI.
"""
import logging
import math
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import func
from sqlmodel import Session, select

from rag.bm25 import BM25Index, expand_query, tokenize
from rag.knowledge import knowledge_documents

logger = logging.getLogger("stockgpt.rag")

NEWS_DAYS = 30
NEWS_LIMIT = 5000
REBUILD_MIN_SECONDS = 120


@dataclass(eq=False)
class Doc:
    kind: str                    # help | concept | news | company | earnings | trade | position | order | watchlist | strategy | stats
    title: str
    text: str
    date: Optional[datetime] = None
    url: Optional[str] = None
    symbols: Tuple[str, ...] = ()
    meta: Dict[str, Any] = field(default_factory=dict)


class Corpus:
    def __init__(self, docs: List[Doc], title_weight: int = 2):
        self.docs = docs
        self.index = BM25Index().build(tokenize((d.title + " ") * title_weight + d.text) for d in docs)
        self.by_symbol: Dict[str, List[int]] = {}
        for i, d in enumerate(docs):
            for s in d.symbols:
                self.by_symbol.setdefault(s, []).append(i)

    def __len__(self):
        return len(self.docs)


# ------------------------------------------------------------------ intent routing

_CONCEPT_TERMS = (r"\b(rsi|ema|sma|vwap|atr|macd|bollinger|supertrend|support|resistance|drawdown|sharpe|"
                  r"profit factor|position siz\w*|risk management|golden cross|death cross|divergence|vix|"
                  r"win rate|stop ?loss|index|indices|stt|brokerage|fomo|revenge trading|overtrading)\b")

_INTENT_RX = {
    "news": re.compile(r"\b(news|headlines?|why (?:is|did|has|are)|what happened|happening|going on|announce\w*|"
                       r"updates?|latest|today|outlook|"
                       r"rbi|fed|repo|inflation|crude|tariff|geopolit\w*|sentiment|rall(?:y|ied)|crash\w*|"
                       r"fall(?:s|ing)?|fell|drop\w*|surg\w*|jump\w*|plung\w*|order win|deal|acquisition|merger)\b", re.I),
    "earnings": re.compile(r"\b(earnings?|results?|quarter\w*|q[1-4]\b|board meeting|eps|revenue|profit after tax)\b", re.I),
    "portfolio": re.compile(r"\bmy\b.*\b(trades?|trading|positions?|portfolio|holdings?|orders?|p&l|pnl|profits?|"
                            r"loss(?:es)?|balance|cash|performance|win rate|watchlist|account|returns?)\b|"
                            r"\b(?:did|have|do|am|was) i\b.*\b(make|made|lose|lost|earn\w*|profit\w*|trade[ds]?|buy|"
                            r"bought|sell|sold|hold\w*|doing|perform\w*|own)\b|\bhow am i doing\b|"
                            r"\b(trade book|tradebook|open positions|pending orders)\b", re.I),
    "journal": re.compile(r"\b(journal\w*|mistakes?|lessons?|emotions?|fomo|revenge|discipline|followed (?:my )?plan|"
                          r"setups?|habits?|psycholog\w*|improve my trading|what am i doing wrong)\b", re.I),
    "strategy": re.compile(r"\b(my strateg\w*|saved strateg\w*|backtest\w*|strategy lab)\b", re.I),
    "help": re.compile(r"\b(how (?:do|can|to|does)|where (?:is|do i find|can i find) (?:the )?(?:button|setting|option|"
                       r"journal|reset|watchlist|strategy|news|copilot|trade book)|what is stockgpt|can i|is it possible|"
                       r"button|feature|reset|sign ?up|log ?in|password|guest|journal tab|news screener|watchlist|"
                       r"strategy lab|upload|python|cnc|mis|order type|limit order|stop ?loss order|charges?|brokerage|stt|"
                       r"indices|(?:trade|buy|sell) (?:the |an )?(?:nifty\w*|sensex|index\w*))\b", re.I),
    # Definitional phrasing + a known concept ("what is RSI", "explain drawdown"); bare "support" is a chart question
    "concept": re.compile(r"\b(what (?:is|are|does)|what's|explain|meaning of|define|definition|difference between|"
                          r"how does .{1,30} work)\b.*" + _CONCEPT_TERMS + r"|" + _CONCEPT_TERMS + r".*\b(mean|meaning)\b", re.I),
    "company": re.compile(r"\b(sector|industry|which company|what does .* do|competitors?|peers?|market cap|isin)\b", re.I),
    "chart": re.compile(r"\b(chart|trend|bias|levels?|support|resistance|stop ?loss|target|entry|exit|buy|sell|long|short|"
                        r"pattern|double (?:top|bottom)|breakout|rsi|ema|vwap|atr|momentum|volume|candle\w*|"
                        r"timeframe|now|right now|setup|risk ?reward|r:r)\b", re.I),
}

_COMMON_WORDS = set("""
the and for are you can how why what who all any new now buy sell top low high best ever good bad big gold cash plan
win loss sip etf ipo rbi fed one two out see set run got may has its pay tax act ago ask day eat end far few fit fun
oil gas gold silver steel power coal bank auto infra life media energy metal sugar paper cement tea home hot
""".split())


def route(query: str) -> Set[str]:
    intents = {k for k, rx in _INTENT_RX.items() if rx.search(query)}
    how_to = re.search(r"\bhow (?:do|can|should|to|does) (?:i|we|you|one)?\b", query, re.I)
    # "how do I trade X" is a how-to, not a question about the user's own trades
    if how_to and "portfolio" in intents and not re.search(r"\bmy\b", query, re.I):
        intents.discard("portfolio")
    # "what is MY win rate" is about the user's numbers, not the definition
    if "concept" in intents and "portfolio" in intents and re.search(r"\bmy\b", query, re.I):
        intents.discard("concept")
    # "what is RSI" is a concept question, not a chart read of the active symbol
    if "concept" in intents and not re.search(r"\b(this|the chart|now|current|today|here)\b", query, re.I):
        intents.discard("chart")
    if ("portfolio" in intents or "journal" in intents) and not re.search(r"\bhow (?:do|can|to)\b", query, re.I):
        intents.discard("help")
    if not intents:
        intents = {"chart"}
    return intents


# ------------------------------------------------------------------ retriever

class LocalRAG:
    def __init__(self):
        self._lock = threading.Lock()
        self._building = False
        self._built_at = 0.0
        self._signature = None
        self.knowledge: Optional[Corpus] = None
        self.news: Optional[Corpus] = None
        self.companies: Optional[Corpus] = None
        self.earnings: Optional[Corpus] = None
        self._company_names: Dict[str, str] = {}
        self.stats: Dict[str, Any] = {}

    # ---------------------------------------------------------------- shared corpora

    def _news_signature(self, session: Session):
        from models import NewsArticle
        try:
            return tuple(session.exec(select(func.count(NewsArticle.id), func.max(NewsArticle.ingested_at))).one())
        except Exception:
            return None

    def _build_shared(self):
        from models import CompanyMetadata, EarningsEvent, NewsArticle, NewsArticleEntity, engine
        t0 = time.time()
        with Session(engine) as session:
            signature = self._news_signature(session)
            # Knowledge
            kdocs = [Doc(kind=d["kind"], title=d["title"], text=d["text"]) for d in knowledge_documents()]

            # Companies
            cdocs, names = [], {}
            for c in session.exec(select(CompanyMetadata)).all():
                names[c.symbol] = c.company_name or c.symbol
                bits = [f"{c.company_name} (NSE: {c.symbol})"]
                if c.sector:
                    bits.append(f"sector {c.sector}")
                if c.industry:
                    bits.append(f"industry {c.industry}")
                if c.market_cap_category:
                    bits.append(c.market_cap_category)
                if c.aliases:
                    bits.append(f"also known as {c.aliases}")
                cdocs.append(Doc(kind="company", title=f"{c.symbol} - {c.company_name}", text=", ".join(bits) + ".",
                                 symbols=(c.symbol,), meta={"sector": c.sector}))

            # News (last 30 days) with their company tags, loaded in two queries
            cutoff = datetime.now(timezone.utc) - timedelta(days=NEWS_DAYS)
            arts = session.exec(select(NewsArticle).where(NewsArticle.published_at >= cutoff)
                                .order_by(NewsArticle.published_at.desc()).limit(NEWS_LIMIT)).all()
            ents: Dict[str, List[str]] = {}
            ids = [a.article_id for a in arts]
            for i in range(0, len(ids), 900):
                for e in session.exec(select(NewsArticleEntity).where(NewsArticleEntity.article_id.in_(ids[i:i + 900]))).all():
                    if (e.mention_type or "PRIMARY") in ("PRIMARY", "SECONDARY"):
                        ents.setdefault(e.article_id, []).append(e.symbol)
            ndocs = []
            for a in arts:
                syms = tuple(dict.fromkeys(ents.get(a.article_id, [])))
                pub = a.published_at if a.published_at.tzinfo else a.published_at.replace(tzinfo=timezone.utc)
                company_words = " ".join(names.get(s, "") for s in syms)
                ndocs.append(Doc(
                    kind="news", title=a.headline,
                    text=f"{a.summary or ''} {company_words} {' '.join(syms)} {a.sector or ''}".strip(),
                    date=pub, url=a.canonical_url, symbols=syms,
                    meta={"source": a.source_name, "sentiment": getattr(a.sentiment, "value", a.sentiment),
                          "sector": a.sector, "impact": a.market_impact, "priority": a.priority_score,
                          "summary": (a.summary or "")[:400]}))

            # Upcoming earnings
            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            edocs = []
            for ev in session.exec(select(EarningsEvent).where(EarningsEvent.event_date >= today)
                                   .order_by(EarningsEvent.event_date).limit(1500)).all():
                edocs.append(Doc(kind="earnings", title=f"{ev.symbol} {ev.purpose} on {ev.event_date}",
                                 text=f"{ev.company_name} ({ev.symbol}) board meeting / results on {ev.event_date} "
                                      f"{ev.quarter or ''} {ev.timing or ''}. {ev.agenda_details or ''}",
                                 symbols=(ev.symbol,), url=ev.announcement_pdf_url or ev.source_url,
                                 meta={"event_date": ev.event_date, "timing": ev.timing}))

        knowledge, companies = Corpus(kdocs, 3), Corpus(cdocs, 2)
        news, earnings = Corpus(ndocs, 2), Corpus(edocs, 1)
        with self._lock:
            self.knowledge, self.companies, self.news, self.earnings = knowledge, companies, news, earnings
            self._company_names = names
            self._signature = signature
            self._built_at = time.time()
            self.stats = {"knowledge": len(kdocs), "companies": len(cdocs), "news": len(ndocs),
                          "earnings": len(edocs), "build_seconds": round(time.time() - t0, 2)}
        logger.info("RAG index built: %s", self.stats)

    def _rebuild_async(self):
        def run():
            try:
                self._build_shared()
            except Exception as e:
                logger.error("RAG rebuild failed: %s", e)
            finally:
                self._building = False
        if not self._building:
            self._building = True
            threading.Thread(target=run, name="rag-rebuild", daemon=True).start()

    def ensure_ready(self):
        if self.knowledge is None:
            with self._lock:
                need = self.knowledge is None
            if need:
                try:
                    self._build_shared()
                except Exception as e:
                    logger.error("RAG initial build failed: %s", e)
                    self.knowledge = Corpus([Doc(kind=d["kind"], title=d["title"], text=d["text"])
                                             for d in knowledge_documents()], 3)
            return
        if time.time() - self._built_at > REBUILD_MIN_SECONDS and not self._building:
            from models import engine
            try:
                with Session(engine) as s:
                    sig = self._news_signature(s)
            except Exception:
                sig = None
            if sig != self._signature or time.time() - self._built_at > 3600:
                self._rebuild_async()

    def warm_up_async(self):
        def run():
            self.ensure_ready()
            try:
                from news_intel import entity_index
                entity_index.ensure()  # company-name matcher used to spot symbols in questions
            except Exception:
                pass
            try:
                from market_data import market_data
                market_data.get_live_quote("NIFTY50")  # first Yahoo call is slow (session/cookie setup): pay it now
            except Exception:
                pass
        threading.Thread(target=run, name="rag-warmup", daemon=True).start()

    # ---------------------------------------------------------------- per-user corpus

    def _user_docs(self, session: Session, user) -> Tuple[List[Doc], Dict[str, Any]]:
        from models import Order, OrderStatus, Position, SavedStrategy, Trade, TradeJournal, WatchlistItem
        docs: List[Doc] = []
        trades = session.exec(select(Trade).where(Trade.user_id == user.id).order_by(Trade.timestamp.desc()).limit(1500)).all()
        journals = {j.trade_id: j for j in session.exec(select(TradeJournal).where(TradeJournal.user_id == user.id)).all()}

        for t in trades:
            ts = t.timestamp if t.timestamp.tzinfo else t.timestamp.replace(tzinfo=timezone.utc)
            side = getattr(t.order_type, "value", t.order_type)
            prod = getattr(t.product_type, "value", t.product_type)
            text = (f"{side} {t.quantity} {t.symbol} at ₹{t.price:,.2f} ({prod}) on "
                    f"{ts.astimezone(_IST).strftime('%d %b %Y %H:%M')} IST. Charges ₹{t.total_charges:,.2f}.")
            if side == "SELL" or abs(t.realized_pnl or 0) > 0:
                text += f" Realized P&L ₹{(t.realized_pnl or 0):,.2f} ({'win' if (t.realized_pnl or 0) > 0 else 'loss'})."
            j = journals.get(t.id)
            if j:
                parts = [f"setup {j.setup}" if j.setup else "", f"thesis: {j.thesis}" if j.thesis else "",
                         f"emotion {j.emotion}" if j.emotion else "", f"rating {j.rating}/5" if j.rating else "",
                         ("followed plan" if j.followed_plan else "did not follow plan") if j.followed_plan is not None else "",
                         f"mistakes: {j.mistakes}" if j.mistakes else "", f"lessons: {j.lessons}" if j.lessons else "",
                         f"tags {j.tags}" if j.tags else "", f"notes: {j.notes}" if j.notes else ""]
                text += " Journal - " + "; ".join(p for p in parts if p) + "."
            docs.append(Doc(kind="trade", title=f"Trade #{t.id}: {side} {t.symbol}", text=text, date=ts,
                            symbols=(t.symbol,), meta={"journal": bool(j), "pnl": t.realized_pnl or 0}))

        for p in session.exec(select(Position).where(Position.user_id == user.id, Position.quantity > 0)).all():
            docs.append(Doc(kind="position", title=f"Open position {p.symbol}",
                            text=f"Holding {p.quantity} {p.symbol} ({getattr(p.product_type, 'value', p.product_type)}) "
                                 f"at average ₹{p.avg_price:,.2f}.", symbols=(p.symbol,)))
        for o in session.exec(select(Order).where(Order.user_id == user.id, Order.status == OrderStatus.PENDING)).all():
            docs.append(Doc(kind="order", title=f"Pending order #{o.id} {o.symbol}",
                            text=f"Pending {getattr(o.category, 'value', o.category)} {getattr(o.order_type, 'value', o.order_type)} "
                                 f"{o.quantity} {o.symbol} price ₹{o.price:,.2f}"
                                 + (f", trigger ₹{o.trigger_price:,.2f}" if o.trigger_price else "")
                                 + (f", target ₹{o.target_price:,.2f}" if o.target_price else "") + ".",
                            symbols=(o.symbol,)))
        wl = session.exec(select(WatchlistItem).where(WatchlistItem.user_id == user.id)).all()
        if wl:
            docs.append(Doc(kind="watchlist", title="Your watchlist",
                            text="Watchlist symbols: " + ", ".join(w.symbol for w in wl) + ".",
                            symbols=tuple(w.symbol for w in wl)))
        for s in session.exec(select(SavedStrategy).where(SavedStrategy.user_id == user.id)).all():
            body = (f"entry rule: {s.entry_rule}; exit rule: {s.exit_rule}" if s.kind == "rules"
                    else f"python strategy: {(s.code or '')[:500]}")
            docs.append(Doc(kind="strategy", title=f"Saved strategy: {s.name}", text=f"{s.name} ({s.kind}) - {body}"))

        stats = _performance_stats(user, trades, journals)
        docs.append(Doc(kind="stats", title="Your trading performance summary", text=stats["text"]))
        return docs, stats

    # ---------------------------------------------------------------- symbols

    _NAME_SUFFIX = re.compile(r"\b(limited|ltd|corporation|corp|company|co|india|industries|inc|plc)\b\.?", re.I)

    def _name_phrases(self) -> Dict[str, str]:
        """{symbol: 'hdfc bank'} from company names, without legal suffixes; cached per names dict."""
        names = self._company_names
        cache = getattr(self, "_phrase_cache", None)
        if cache and cache[0] is names:
            return cache[1]
        out = {}
        for sym, name in names.items():
            phrase = re.sub(r"[^a-z0-9&]+", " ", self._NAME_SUFFIX.sub(" ", name or "").lower()).strip()
            phrase = re.sub(r"\s+", " ", phrase)
            if len(phrase) >= 5 and (" " in phrase or len(phrase) >= 7) and phrase not in _COMMON_WORDS:
                out[sym] = phrase
        self._phrase_cache = (names, out)
        return out

    def detect_symbols(self, query: str, active_symbol: Optional[str], intents: Optional[Set[str]] = None) -> List[str]:
        from indices import resolve_index, INDICES
        found: List[str] = []
        try:
            from news_intel import entity_index
            found.extend(entity_index.candidates(query))
        except Exception:
            pass
        names = self._company_names
        for word in re.findall(r"[A-Za-z][A-Za-z0-9&-]{2,19}", query):
            up = word.upper()
            if up in names and word.lower() not in _COMMON_WORDS and up not in found:
                found.append(up)
        # Company names ("HDFC Bank", "Tata Consultancy Services") from the in-memory list, so a question by name
        # still finds the stock when the database-backed matcher above is empty (fresh or unreachable database)
        if len(found) < 6 and names:
            q_norm = " " + re.sub(r"[^a-z0-9&]+", " ", query.lower()) + " "
            for sym, phrase in self._name_phrases().items():
                if sym not in found and f" {phrase} " in q_norm:
                    found.append(sym)
        for alias in re.findall(r"(?i)\b(?:nifty\s*\w*|bank\s*nifty|fin\s*nifty|sensex|bankex|india\s*vix)\b", query):
            idx = resolve_index(alias)
            if idx and idx not in found:
                found.append(idx)
        refers_here = re.search(r"\b(this|it|its|the stock|the chart|here|current)\b", query, re.I)
        intents = intents or set()
        chart_like = bool(intents & {"chart", "earnings", "company"})
        if active_symbol and active_symbol not in found and (refers_here or (not found and chart_like)):
            found.append(active_symbol)
        return found[:6]

    # ---------------------------------------------------------------- retrieval

    def retrieve(self, query: str, session: Optional[Session] = None, user=None,
                 active_symbol: Optional[str] = None, k: int = 8) -> Dict[str, Any]:
        t0 = time.time()
        self.ensure_ready()
        intents = route(query)
        symbols = self.detect_symbols(query, active_symbol, intents)
        explicit_symbols = [s for s in symbols if s != active_symbol or re.search(re.escape(s), query, re.I)
                            or self._named_in(query, s)]
        q_terms = expand_query(tokenize(query))
        now = datetime.now(timezone.utc)
        sym_set, explicit_set = set(symbols), set(explicit_symbols)
        buckets: Dict[str, List[Doc]] = {"personal": [], "news": [], "earnings": [], "company": [], "knowledge": [],
                                         "context": []}

        def take(corpus: Optional[Corpus], n: int, boost=None, allow=None, rel: float = 0.0, floor: float = 0.0):
            """Top-n BM25 hits; `rel` drops hits scoring below rel * best (keeps only genuinely relevant docs)."""
            if not corpus or not len(corpus):
                return []
            res = corpus.index.search(q_terms, k=max(n * 3, 10), allow=allow, boost=boost)
            if not res:
                return []
            best = res[0][1]
            return [corpus.docs[i] for i, s in res if s > floor and s >= rel * best][:n]

        def age_days(d: Doc) -> float:
            return max(0.0, (now - d.date).total_seconds() / 86400) if d.date else 30.0

        # ---- news
        news = self.news
        named_news = news is not None and any(news.by_symbol.get(s) for s in explicit_symbols)
        if news and len(news) and ("news" in intents or "earnings" in intents or named_news):
            def news_boost(i):
                d = news.docs[i]
                b = (1.0 + 1.5 * math.exp(-age_days(d) / 2.5)) * (1.0 + (d.meta.get("priority") or 50) / 200)
                if sym_set & set(d.symbols):
                    b *= 2.5
                return b
            if named_news:
                # Question names a company/index: its own tagged stories (freshest first) plus keyword hits about it
                tagged = [news.docs[i] for s in explicit_symbols for i in news.by_symbol.get(s, [])]
                tagged = sorted(dict.fromkeys(tagged), key=age_days)
                kw = take(news, 3, boost=news_boost, rel=0.45,
                          allow=lambda i: bool(set(news.docs[i].symbols) & explicit_set)
                          or self._names_any(news.docs[i].title, explicit_symbols))
                buckets["news"] = list(dict.fromkeys(kw + tagged))[:5]
            elif "news" in intents:
                from rag.bm25 import QUERY_FILLER
                has_subject = any(t not in QUERY_FILLER for t in tokenize(query))
                picked = take(news, 5, boost=news_boost, rel=0.3) if has_subject else []
                if not picked:  # "any news today?" -> the most important fresh stories
                    picked = sorted(news.docs, key=lambda d: -(1.0 + 1.5 * math.exp(-age_days(d) / 1.5))
                                    * (d.meta.get("priority") or 50))[:5]
                buckets["news"] = picked

        # ---- earnings
        ear = self.earnings
        if ear and len(ear) and ("earnings" in intents or explicit_set):
            got = [ear.docs[i] for s in (explicit_symbols or symbols) for i in ear.by_symbol.get(s, [])[:2]]
            if "earnings" in intents and not got and not explicit_set:
                got = sorted(ear.docs, key=lambda d: d.meta.get("event_date") or "")[:5]
            buckets["earnings"] = got[:4]

        # ---- company profiles
        comp = self.companies
        if comp and (explicit_set or "company" in intents):
            for s in explicit_symbols[:3]:
                buckets["company"] += [comp.docs[i] for i in comp.by_symbol.get(s, [])[:1]]
            if "company" in intents and not explicit_set:
                buckets["company"] += take(comp, 3, rel=0.6)

        # ---- built-in help & concepts (only when the question is about the app or a concept)
        if intents & {"help", "concept", "strategy"}:
            buckets["knowledge"] = take(self.knowledge, 3, rel=0.55, floor=1.0)

        # ---- the user's own data
        user_stats = None
        personal = intents & {"portfolio", "journal", "strategy"}
        if user is not None and session is not None and (personal or ("chart" in intents and sym_set)):
            try:
                udocs, user_stats = self._user_docs(session, user)
                if personal:
                    ucorp = Corpus(udocs, 1)

                    def u_boost(i):
                        d = udocs[i]
                        b = 1.0
                        if sym_set & set(d.symbols):
                            b *= 2.0
                        if "journal" in intents and d.meta.get("journal"):
                            b *= 2.5
                        if d.date:
                            b *= 1.0 + 0.5 * math.exp(-age_days(d) / 14)
                        return b
                    picked = [udocs[-1]]  # performance summary first for every personal question
                    picked += take(ucorp, 6, boost=u_boost, allow=lambda i: udocs[i].kind != "stats")
                    if len(picked) < 3:  # vague question ("how am I doing?"): show positions + most recent trades
                        picked += [d for d in udocs if d.kind in ("position", "trade")][:5]
                    buckets["personal"] = list(dict.fromkeys(picked))
                else:
                    # Chart question: surface the user's own position / pending orders in this symbol
                    buckets["context"] = [d for d in udocs if d.kind in ("position", "order")
                                          and sym_set & set(d.symbols)][:2]
            except Exception as e:
                logger.warning("User RAG docs failed: %s", e)

        # ---- order buckets by what the question is mostly about
        if personal:
            order = ["personal", "knowledge", "news", "company", "earnings", "context"]
        elif "news" in intents or "earnings" in intents:
            order = ["news", "earnings", "company", "knowledge", "personal", "context"]
        elif intents & {"help", "concept"}:
            order = ["knowledge", "company", "news", "earnings", "personal", "context"]
        else:
            order = ["context", "company", "news", "earnings", "knowledge", "personal"]
        docs, seen = [], set()
        for b in order:
            for d in buckets[b]:
                key = (d.kind, d.title)
                if key not in seen:
                    seen.add(key)
                    docs.append(d)
        docs = docs[:k]

        return {
            "intents": sorted(intents),
            "symbols": symbols,
            "explicit_symbols": explicit_symbols,
            "docs": docs,
            "sources": build_sources(docs),
            "context": format_context(docs),
            "user_stats": user_stats,
            "ms": round((time.time() - t0) * 1000, 1),
        }

    @staticmethod
    def prepend(rag: Dict[str, Any], extra: List["Doc"]) -> Dict[str, Any]:
        """Puts live docs (quotes, snapshots, screener news, reports...) first and renumbers the sources.
        A live earnings calendar replaces stored earnings rows (the live one honours the asked period)."""
        if not extra:
            return rag
        live_kinds = {d.kind for d in extra}
        stored = [d for d in (rag.get("docs") or []) if not (d.kind == "earnings" and "earnings" in live_kinds)]
        docs, seen = [], set()
        for d in list(extra) + stored:
            key = (d.kind, d.title)
            if key not in seen:
                seen.add(key)
                docs.append(d)
        docs = docs[:16]
        rag = dict(rag)
        rag["docs"], rag["sources"], rag["context"] = docs, build_sources(docs), format_context(docs)
        return rag

    def _named_in(self, query: str, symbol: str) -> bool:
        name = self._company_names.get(symbol, "")
        first = re.sub(r"(?i)\b(the|limited|ltd)\b", "", name).strip().split(" ")[0] if name else ""
        return len(first) >= 4 and re.search(r"\b" + re.escape(first) + r"\b", query, re.I) is not None

    def _names_any(self, text: str, symbols: List[str]) -> bool:
        return any(self._named_in(text, s) or re.search(r"\b" + re.escape(s) + r"\b", text) for s in symbols)


_IST = timezone(timedelta(hours=5, minutes=30))


def build_sources(docs: List[Doc]) -> List[Dict[str, Any]]:
    return [{"n": n, "kind": d.kind, "title": d.title[:160], "url": d.url,
             "date": d.date.astimezone(_IST).strftime("%d %b %Y, %H:%M IST") if d.date else None,
             "symbols": list(d.symbols[:4]), "sentiment": d.meta.get("sentiment"),
             "source": d.meta.get("source")} for n, d in enumerate(docs, 1)]


def format_context(docs: List[Doc]) -> str:
    lines = []
    for n, d in enumerate(docs, 1):
        head = f"[{n}] ({d.kind}) {d.title}"
        if d.date:
            head += f" — {d.date.astimezone(_IST).strftime('%d %b %Y %H:%M IST')}"
        if d.kind == "news":
            m = d.meta
            body = f"{m.get('summary') or ''} | source {m.get('source')}, sentiment {m.get('sentiment')}, impact {m.get('impact')}"
            if d.symbols:
                body += f", companies {', '.join(d.symbols[:4])}"
        else:
            body = d.text
        lines.append(f"{head}\n{body[:900]}")
    return "\n\n".join(lines)


def _performance_stats(user, trades, journals) -> Dict[str, Any]:
    closed = [t for t in trades if abs(t.realized_pnl or 0) > 1e-9]
    wins = [t for t in closed if t.realized_pnl > 0]
    losses = [t for t in closed if t.realized_pnl < 0]
    gross_win = sum(t.realized_pnl for t in wins)
    gross_loss = -sum(t.realized_pnl for t in losses)
    total = sum(t.realized_pnl for t in closed)
    charges = sum(t.total_charges or 0 for t in trades)

    def group(keyfn):
        g: Dict[str, List[float]] = {}
        for t in closed:
            k = keyfn(t)
            if k:
                g.setdefault(k, []).append(t.realized_pnl)
        return sorted(((k, sum(v), len(v), sum(1 for x in v if x > 0)) for k, v in g.items()), key=lambda x: x[1])

    by_symbol = group(lambda t: t.symbol)
    by_setup = group(lambda t: (journals.get(t.id).setup if journals.get(t.id) else None) or None)
    by_emotion = group(lambda t: (journals.get(t.id).emotion if journals.get(t.id) else None) or None)
    by_plan = group(lambda t: ({True: "followed plan", False: "broke plan"}.get(journals[t.id].followed_plan)
                               if t.id in journals else None))

    def fmt(rows, n=4):
        return ", ".join(f"{k}: ₹{v:,.0f} over {c} trades ({w}/{c} wins)" for k, v, c, w in rows[:n]) or "none"

    mistakes = [journals[t.id].mistakes for t in trades if t.id in journals and journals[t.id].mistakes][:8]
    lessons = [journals[t.id].lessons for t in trades if t.id in journals and journals[t.id].lessons][:8]
    text = (
        f"Account cash ₹{user.balance:,.2f} (started with ₹{user.starting_balance:,.0f}); account cycle {user.account_cycle or 1}. "
        f"Lifetime: {len(trades)} fills, {len(closed)} closing trades, {len(wins)} wins / {len(losses)} losses"
        + (f" (win rate {100 * len(wins) / len(closed):.1f}%)" if closed else "")
        + f". Net realized P&L ₹{total:,.2f}; total charges paid ₹{charges:,.2f}."
        + (f" Average win ₹{gross_win / len(wins):,.2f}, average loss ₹{-gross_loss / len(losses):,.2f}." if wins and losses else "")
        + (f" Profit factor {gross_win / gross_loss:.2f}." if gross_loss > 0 else "")
        + f" Worst symbols: {fmt(by_symbol)}. Best symbols: {fmt(list(reversed(by_symbol)))}."
        + (f" P&L by setup: {fmt(by_setup, 6)}." if by_setup else "")
        + (f" P&L by emotion: {fmt(by_emotion, 6)}." if by_emotion else "")
        + (f" P&L by plan discipline: {fmt(by_plan)}." if by_plan else "")
        + f" Journaled trades: {len(journals)} of {len(trades)}."
        + (f" Recorded mistakes: {' | '.join(mistakes)}." if mistakes else "")
        + (f" Recorded lessons: {' | '.join(lessons)}." if lessons else "")
    )
    return {"text": text, "fills": len(trades), "closed": len(closed), "wins": len(wins), "losses": len(losses),
            "net_pnl": round(total, 2), "charges": round(charges, 2), "journaled": len(journals),
            "by_symbol": by_symbol, "by_setup": by_setup, "by_emotion": by_emotion}


local_rag = LocalRAG()
