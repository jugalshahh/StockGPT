"""
News intelligence: sector tagging, financial sentiment, market impact, India relevance and
company entity extraction across the full NSE company master.

Everything uses word-boundary regexes. The previous substring matching tagged "said"/"rail" as AI,
"award"/"forward" as WAR and "event" as EV, which badly skewed sectors and impact levels.
"""
import io
import csv
import logging
import re
import threading
import time
from typing import Dict, List, Optional, Tuple

import requests
from sqlmodel import Session, select

from models import AppSetting, CompanyMetadata, engine

logger = logging.getLogger("news_intel")


def _rx(words: List[str]) -> re.Pattern:
    parts = sorted({w for w in words if w}, key=len, reverse=True)
    return re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(parts) + r")(?![A-Za-z0-9])", re.IGNORECASE)


# ============================================================ sectors

SECTOR_KEYWORDS: Dict[str, List[str]] = {
    "Banking & Financials": [r"banks?", r"banking", r"NBFCs?", r"lenders?", r"loan(?:s| book| growth)?", r"deposits?", r"NPAs?",
                             r"bad loans", r"credit growth", r"microfinance", r"insurers?", r"insurance", r"mutual funds?", r"AMCs?",
                             r"brokerages?", r"fintech", r"HDFC Bank", r"ICICI Bank", r"SBI", r"Kotak", r"Axis Bank", r"Bajaj Finance", r"LIC"],
    "Information Technology": [r"IT services", r"IT stocks", r"IT companies", r"software", r"SaaS", r"cloud", r"artificial intelligence",
                               r"AI", r"GenAI", r"generative AI", r"data cent(?:er|re)s?", r"digital transformation", r"outsourcing",
                               r"TCS", r"Infosys", r"Wipro", r"HCLTech", r"HCL Technologies", r"Tech Mahindra", r"LTIMindtree", r"Coforge", r"Persistent"],
    "Automobile": [r"auto(?:mobile|makers?|motive)?", r"car(?:s|maker|makers)", r"two-wheelers?", r"passenger vehicles?", r"EVs?",
                   r"electric vehicles?", r"tractors?", r"auto sales", r"Maruti", r"Tata Motors", r"Mahindra", r"Bajaj Auto", r"Hero MotoCorp",
                   r"Eicher", r"TVS Motor", r"Ashok Leyland"],
    "Energy, Oil & Gas": [r"oil", r"crude", r"natural gas", r"LNG", r"refin(?:ery|eries|ing|er|ers)", r"petrol", r"diesel", r"fuel",
                          r"OPEC\+?", r"ONGC", r"BPCL", r"HPCL", r"IOC", r"Indian Oil", r"Reliance Industries", r"GAIL", r"oil marketing"],
    "Power & Utilities": [r"power", r"electricity", r"renewables?", r"solar", r"wind energy", r"green hydrogen", r"thermal power",
                          r"NTPC", r"Power Grid", r"Tata Power", r"Adani Green", r"JSW Energy", r"discoms?", r"transmission"],
    "Pharmaceuticals & Healthcare": [r"pharma(?:ceuticals?)?", r"drugs?", r"drugmakers?", r"USFDA", r"FDA", r"generics?", r"API",
                                     r"hospitals?", r"healthcare", r"diagnostics?", r"vaccines?", r"Sun Pharma", r"Cipla", r"Dr Reddy'?s",
                                     r"Lupin", r"Apollo Hospitals", r"Divi'?s"],
    "Metals & Mining": [r"steel", r"steelmakers?", r"steel makers?", r"aluminium", r"aluminum", r"copper", r"zinc", r"iron ore", r"coal", r"mining", r"metals?",
                        r"Tata Steel", r"JSW Steel", r"Hindalco", r"Vedanta", r"SAIL", r"Coal India", r"NMDC"],
    "FMCG & Consumer": [r"FMCG", r"consumer goods", r"staples", r"rural demand", r"volume growth", r"packaged foods?", r"retail(?:er|ers)?",
                        r"quick commerce", r"e-commerce", r"apparel", r"jewell?ery", r"HUL", r"Hindustan Unilever", r"ITC", r"Nestle",
                        r"Britannia", r"Dabur", r"Titan", r"Trent", r"DMart", r"Avenue Supermarts"],
    "Telecom & Media": [r"telecom", r"telcos?", r"5G", r"tariff hikes?", r"ARPU", r"spectrum", r"subscribers?", r"broadband", r"media",
                        r"OTT", r"Bharti Airtel", r"Airtel", r"Vodafone Idea", r"Jio"],
    "Infrastructure & Capital Goods": [r"infrastructure", r"infra", r"capital goods", r"order (?:win|wins|book|inflow)s?", r"bags? (?:an? )?order",
                                       r"EPC", r"roads?", r"highways?", r"railways?", r"metro", r"ports?", r"airports?", r"cement",
                                       r"construction", r"L&T", r"Larsen", r"UltraTech", r"Siemens", r"ABB", r"BHEL", r"capex"],
    "Defence & Aerospace": [r"defen[cs]e", r"aerospace", r"missiles?", r"fighter jets?", r"warships?", r"HAL", r"Hindustan Aeronautics",
                            r"BEL", r"Bharat Electronics", r"Mazagon", r"Cochin Shipyard", r"Bharat Dynamics"],
    "Realty": [r"real estate", r"realty", r"housing sales", r"property", r"residential", r"developers?", r"DLF", r"Godrej Properties",
               r"Lodha", r"Oberoi Realty", r"Prestige Estates", r"REITs?"],
    "Chemicals": [r"chemicals?", r"specialty chemicals", r"agrochemicals?", r"fertili[sz]ers?", r"paints?", r"Asian Paints", r"Pidilite", r"SRF", r"UPL"],
}
SECTOR_RX = {s: _rx(w) for s, w in SECTOR_KEYWORDS.items()}

# NSE official industry → our sector labels
NSE_INDUSTRY_TO_SECTOR = {
    "Financial Services": "Banking & Financials",
    "Information Technology": "Information Technology",
    "Automobile and Auto Components": "Automobile",
    "Oil Gas & Consumable Fuels": "Energy, Oil & Gas",
    "Power": "Power & Utilities",
    "Healthcare": "Pharmaceuticals & Healthcare",
    "Metals & Mining": "Metals & Mining",
    "Fast Moving Consumer Goods": "FMCG & Consumer",
    "Consumer Durables": "FMCG & Consumer",
    "Consumer Services": "FMCG & Consumer",
    "Textiles": "FMCG & Consumer",
    "Telecommunication": "Telecom & Media",
    "Media Entertainment & Publication": "Telecom & Media",
    "Capital Goods": "Infrastructure & Capital Goods",
    "Construction": "Infrastructure & Capital Goods",
    "Construction Materials": "Infrastructure & Capital Goods",
    "Services": "Infrastructure & Capital Goods",
    "Realty": "Realty",
    "Chemicals": "Chemicals",
    "Diversified": "Diversified",
}
# Map legacy labels stored in the curated master onto the same taxonomy
LEGACY_SECTOR_ALIASES = {
    "Financial Services": "Banking & Financials", "Healthcare": "Pharmaceuticals & Healthcare",
    "FMCG": "FMCG & Consumer", "Consumer Cyclical": "FMCG & Consumer", "Consumer Defensive": "FMCG & Consumer",
    "Consumer Services": "FMCG & Consumer", "Telecommunications": "Telecom & Media", "Industrials": "Infrastructure & Capital Goods",
    "Infrastructure & EPC": "Infrastructure & Capital Goods",
}

MACRO_RX = _rx([r"Fed", r"Federal Reserve", r"FOMC", r"ECB", r"BoJ", r"central banks?", r"rate (?:cut|hike)s?", r"interest rates?",
                r"inflation", r"CPI", r"WPI", r"GDP", r"recession", r"treasur(?:y|ies)", r"bond yields?", r"yields?", r"dollar index",
                r"DXY", r"crude", r"Brent", r"WTI", r"OPEC\+?", r"gold", r"silver", r"tariffs?", r"trade war", r"sanctions?", r"war",
                r"ceasefire", r"geopolitic(?:s|al)", r"Wall Street", r"Nasdaq", r"S&P 500", r"Dow", r"China", r"Middle East",
                r"Ukraine", r"Russia", r"Iran", r"Israel", r"rupee", r"forex", r"FPIs?", r"FIIs?", r"monsoon"])

INDIA_RX = _rx([r"India'?s?", r"Indian", r"Nifty(?: 50| Bank)?", r"Sensex", r"NSE", r"BSE", r"SEBI", r"RBI", r"rupee", r"Dalal Street",
                r"crores?", r"lakhs?", r"Rs\.?", r"INR", r"Mumbai", r"Delhi", r"Bengaluru", r"GST", r"Union Budget", r"PSU", r"PSB",
                r"FPIs?", r"FIIs?", r"DIIs?", r"Modi", r"Sitharaman", r"Centre", r"ministry", r"LIC", r"IPO", r"SME"])

MARKET_RX = _rx([r"shares?", r"stocks?", r"equit(?:y|ies)", r"Nifty(?: 50| Bank)?", r"Sensex", r"markets?", r"IPOs?", r"listing",
                 r"earnings", r"results", r"Q[1-4]", r"profit", r"revenue", r"margins?", r"dividend", r"buyback", r"stake", r"investors?",
                 r"brokerages?", r"target price", r"rating", r"upgrade", r"downgrade", r"SEBI", r"RBI", r"NSE", r"BSE", r"mutual funds?",
                 r"FPIs?", r"FIIs?", r"DIIs?", r"bonds?", r"yields?", r"rupee", r"inflation", r"GDP", r"deal", r"acqui(?:re|res|sition)",
                 r"merger", r"orders?", r"capex", r"invest(?:s|ment|ments)?", r"funding", r"valuation", r"export", r"import", r"duty",
                 r"duties", r"tariffs?", r"capacity", r"fiscal", r"tax", r"GST", r"economy", r"policy", r"rate"])
BROAD_RX = _rx([r"Nifty(?: 50)?", r"Sensex", r"market outlook", r"trade setup", r"stock market", r"Dalal Street", r"benchmark indices",
                r"market (?:wrap|close|open)", r"stocks to watch"])

# ============================================================ sentiment

_BULL = [
    (r"(?:net )?profit (?:rises|rose|jumps|jumped|surges|surged|soars|climbs|grows|grew|up)", 3),
    (r"(?:revenue|sales|income|margin)s? (?:rises|rose|jumps|surges|grows|grew|expands|improves)", 2),
    (r"beats? (?:estimates|expectations|street)", 3), (r"record (?:high|profit|revenue|sales)", 3),
    (r"all-time high", 2), (r"52-week high", 2), (r"upper circuit", 3), (r"upgrades?d?", 2), (r"(?:raises|hikes) target", 2),
    (r"target (?:price )?raised", 2), (r"bags? (?:an? )?(?:order|contract)", 2), (r"order wins?", 2), (r"wins? (?:an? )?(?:order|contract)", 2),
    (r"(?:announces|declares) (?:a )?(?:dividend|bonus|buyback)", 2), (r"buyback", 1), (r"dividend", 1),
    (r"approval", 1), (r"approved", 1), (r"rall(?:y|ies|ied)", 2), (r"surg(?:e|es|ed|ing)", 2), (r"jump(?:s|ed)?", 2), (r"soar(?:s|ed)?", 2),
    (r"gains?", 1), (r"climbs?", 1), (r"rebound(?:s|ed)?", 1), (r"outperform(?:s|ed)?", 2), (r"bullish", 2), (r"strong demand", 2),
    (r"loss narrows", 2), (r"turns? profitable", 3), (r"rate cut", 1), (r"stake (?:buy|purchase|hike)", 1), (r"expan(?:ds|sion)", 1),
    (r"upside(?: of)?", 2), (r"(?:sees|projects) [^.]{0,30}(?:upside|rally|gains)", 2), (r"(?:buy|accumulate|overweight) rating", 2),
    (r"stocks? to buy", 1), (r"hits? (?:a )?(?:record|fresh|multi-year) high", 2), (r"zooms?|skyrockets?", 3),
    (r"(?:signs|bags|wins|secures|inks|clinches) [^.]{0,40}(?:deal|order|contract|pact)", 2), (r"mega deal", 2),
    (r"(?:raise|raises|boost|boosts|expand|expands|doubl(?:e|es)) [^.]{0,20}capacity", 2), (r"capacity expansion", 2),
    (r"to invest", 1), (r"strong (?:quarter|results|growth|numbers)", 2), (r"order book", 1), (r"record (?:orders?|bookings)", 2),
]
_BEAR = [
    (r"(?:net )?profit (?:falls|fell|drops|dropped|declines|declined|slumps|plunges|tumbles|down|dips)", 3),
    (r"(?:revenue|sales|income|margin)s? (?:falls|fell|drops|declines|shrinks|contracts|slips)", 2),
    (r"miss(?:es|ed)? (?:estimates|expectations)", 3), (r"loss widens", 3), (r"posts? (?:a )?(?:net )?loss", 2), (r"swings? to (?:a )?loss", 3),
    (r"52-week low", 2), (r"lower circuit", 3), (r"downgrades?d?", 2), (r"(?:cuts|lowers) target", 2), (r"target (?:price )?cut", 2),
    (r"probe", 2), (r"raids?", 2), (r"penalty", 2), (r"fined?", 2), (r"show[- ]cause", 2), (r"fraud", 3), (r"default(?:s|ed)?", 3),
    (r"insolvency", 3), (r"resigns?", 1), (r"crash(?:es|ed)?", 3), (r"plung(?:e|es|ed)", 3), (r"slump(?:s|ed)?", 2), (r"tumbl(?:e|es|ed)", 2),
    (r"tank(?:s|ed)?", 2), (r"slid(?:es)?", 1), (r"falls?", 1), (r"fell", 1), (r"drops?", 1), (r"declines?", 1), (r"selloff|sell-off", 2),
    (r"bearish", 2), (r"weak demand", 2), (r"underperform(?:s|ed)?", 2), (r"rate hike", 1), (r"pledge", 1), (r"ban(?:s|ned)?", 2),
    (r"war", 1), (r"escalat(?:es|ion)", 2), (r"sanctions?", 1), (r"recession", 2), (r"layoffs?", 2),
    (r"sinks?|sank|sunk", 2), (r"plummet(?:s|ed)?|nosedives?|nose-dives?", 3), (r"thumbs down", 2), (r"losing (?:run|streak)", 2),
    (r"(?:hits|at) (?:a )?(?:multi-year|record|fresh) low", 2), (r"wip(?:es|ed) out", 2), (r"slashes? (?:target|rating)", 2),
    (r"anti-dumping", 2), (r"imposes? [^.]{0,30}(?:duty|duties|tariffs?|curbs?|restrictions?)", 2), (r"(?:raises|hikes) export duty", 2),
    (r"upholds? [^.]{0,30}(?:fine|penalty)", 2), (r"(?:block|blocks|halt|halts|suspend|suspends) [^.]{0,30}(?:takeover|deal|merger|production)", 2),
    (r"weak (?:quarter|results|growth|numbers)", 2), (r"warns?", 1), (r"cuts? (?:guidance|forecast|outlook)", 3),
]
_BULL_RX = [(re.compile(r"(?<![A-Za-z])" + p + r"(?![A-Za-z])", re.IGNORECASE), w) for p, w in _BULL]
_BEAR_RX = [(re.compile(r"(?<![A-Za-z])" + p + r"(?![A-Za-z])", re.IGNORECASE), w) for p, w in _BEAR]

_CRITICAL_RX = _rx([r"repo rate", r"monetary policy", r"MPC", r"rate (?:cut|hike)", r"FOMC", r"Fed (?:cuts|hikes|holds)", r"Union Budget",
                    r"war", r"invasion", r"market crash", r"circuit breaker", r"mergers?", r"acquisitions?", r"acquires?", r"demerger",
                    r"delisting", r"open offer", r"fraud", r"default", r"insolvency", r"SEBI (?:bans|orders|bars)"])
_HIGH_RX = _rx([r"mega deal", r"(?:billion|bn|crore|cr) (?:deal|order|contract)", r"anti-dumping", r"export duty", r"quarterly results", r"Q[1-4] (?:results|earnings|profit)", r"earnings", r"net profit", r"guidance", r"block deals?",
                r"stake (?:sale|buy)", r"order (?:win|book)", r"bags? (?:an? )?order", r"dividend", r"buyback", r"bonus issue", r"stock split",
                r"upgrade", r"downgrade", r"SEBI", r"RBI", r"USFDA", r"approval", r"tariffs?", r"GDP", r"inflation", r"IPO"])


# Price-action phrases describe what the stock actually did - they outweigh background details
_MOVE_BULL_RX = re.compile(r"(?<![A-Za-z])(?:\d+[- ]?(?:year|month|week)|52[- ]week|multi[- ]year|record|all[- ]time|lifetime) high|"
                           r"(?:jumps?|surges?|soars?|rall(?:y|ies)|zooms?|spurts?|skyrockets?|climbs?|gains?)\s+(?:up to |over |nearly |as much as )?\d+(?:\.\d+)?\s?%", re.I)
_MOVE_BEAR_RX = re.compile(r"(?<![A-Za-z])(?:\d+[- ]?(?:year|month|week)|52[- ]week|multi[- ]year|record|all[- ]time|lifetime) low|"
                           r"(?:slides?|slumps?|plunges?|tanks?|crash(?:es)?|tumbles?|sinks?|falls?|drops?|dips?|declines?|"
                           r"skids?|nosedives?)\s+(?:up to |over |nearly |as much as )?\d+(?:\.\d+)?\s?%|beaten[- ]down", re.I)


def sentiment(text: str, headline: Optional[str] = None) -> Tuple[str, int]:
    """Returns (BULLISH|BEARISH|MIXED|NEUTRAL, net_score). Headline phrases count double (the headline states
    the actual market move; summaries often add background like 'profit rose' that can point the other way)."""
    bull = sum(w for rx, w in _BULL_RX if rx.search(text))
    bear = sum(w for rx, w in _BEAR_RX if rx.search(text))
    if headline:
        bull += sum(w for rx, w in _BULL_RX if rx.search(headline))
        bear += sum(w for rx, w in _BEAR_RX if rx.search(headline))
        bull += 3 * len(_MOVE_BULL_RX.findall(headline))
        bear += 3 * len(_MOVE_BEAR_RX.findall(headline))
    net = bull - bear
    if bull >= 2 and bear >= 2 and abs(net) <= 1:
        return "MIXED", net
    if net >= 2:
        return "BULLISH", net
    if net <= -2:
        return "BEARISH", net
    return "NEUTRAL", net


def impact(text: str, is_official: bool) -> Tuple[str, str]:
    if _CRITICAL_RX.search(text):
        return "CRITICAL", "Structural"
    if _HIGH_RX.search(text) or is_official:
        return "HIGH", "Multi-Day"
    return "MEDIUM", "Intraday"


def keyword_sector(text: str) -> Optional[str]:
    best, best_hits = None, 0
    for sector, rx in SECTOR_RX.items():
        hits = len(rx.findall(text))
        if hits > best_hits:
            best, best_hits = sector, hits
    return best


def is_india_relevant(text: str) -> bool:
    return bool(INDIA_RX.search(text))


def is_market_relevant(text: str) -> bool:
    return bool(MARKET_RX.search(text))


def is_macro(text: str) -> bool:
    return len(MACRO_RX.findall(text)) >= 1


def normalise_sector(label: Optional[str]) -> Optional[str]:
    if not label:
        return None
    return LEGACY_SECTOR_ALIASES.get(label, label)


# ============================================================ entity index

# Symbols that are also everyday words/acronyms: only matched via company name, never bare symbol
_SYMBOL_STOPLIST = {
    "IT", "AI", "EV", "IPO", "CEO", "CFO", "GDP", "CPI", "RBI", "NSE", "BSE", "SEBI", "USA", "US", "UK", "EU", "FII", "DII", "FPI",
    "EPS", "ATM", "PSU", "MF", "GST", "API", "ETF", "NAV", "LTD", "INDIA", "BANK", "GOLD", "OIL", "POWER", "STAR", "HOME", "BEST",
    "JUST", "NEXT", "PAGE", "ONE", "CAN", "FIRST", "PRIME", "SUN", "MOIL", "IDEA", "SHARE", "TIME", "TIMES", "WORLD", "GLOBAL",
    "NEWS", "TV", "CASH", "BOND", "FUND", "MARKET", "TRADE", "CUB", "NIFTY", "SENSEX", "RAIN", "DELTA", "APEX", "MAN", "GOOD",
}
_NAME_SUFFIX_RX = re.compile(r"\s+(?:limited|ltd\.?|corporation|corp\.?|company|co\.?|industries|india)\s*$", re.IGNORECASE)


class EntityIndex:
    """Fast company lookup across the whole NSE master (rebuilt at most once an hour)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._built_at = 0.0
        self._name_rx: Optional[re.Pattern] = None
        self._sym_rx: Optional[re.Pattern] = None
        self._term_to_symbol: Dict[str, str] = {}
        self._companies: Dict[str, Tuple[str, Optional[str], List[str]]] = {}  # symbol -> (name, sector, aliases)

    def _build(self):
        with Session(engine) as session:
            rows = session.exec(select(CompanyMetadata)).all()
        term_to_symbol: Dict[str, str] = {}
        companies = {}
        symbols = []
        for c in rows:
            aliases = [a.strip() for a in (c.aliases or "").split(",") if a.strip()]
            companies[c.symbol] = (c.company_name or c.symbol, normalise_sector(c.sector), aliases)
            names = set()
            if c.company_name:
                full = re.sub(r"\s+", " ", c.company_name).strip()
                names.add(re.sub(r"\s+(?:limited|ltd\.?)$", "", full, flags=re.IGNORECASE))
                short = full
                for _ in range(2):
                    short = _NAME_SUFFIX_RX.sub("", short).strip()
                if len(short) >= 6 and " " in short:  # multi-word short names only: "Tata Consultancy Services"
                    names.add(short)
            names.update(a for a in aliases if len(a) >= 3)
            for n in names:
                if len(n) >= 4:
                    term_to_symbol.setdefault(n.lower(), c.symbol)
            if len(c.symbol) >= 3 and c.symbol.upper() not in _SYMBOL_STOPLIST and c.symbol.isalpha():
                symbols.append(c.symbol)
        if term_to_symbol:
            parts = sorted((re.escape(t) for t in term_to_symbol), key=len, reverse=True)
            self._name_rx = re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(parts) + r")(?![A-Za-z0-9])", re.IGNORECASE)
        if symbols:
            # Bare tickers must appear in UPPERCASE to count (avoids "Titan" vs "TITAN" style false positives in prose)
            self._sym_rx = re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(sorted(map(re.escape, symbols), key=len, reverse=True)) + r")(?![A-Za-z0-9])")
        self._term_to_symbol = term_to_symbol
        self._companies = companies
        self._built_at = time.time()
        logger.info(f"Entity index built: {len(companies)} companies, {len(term_to_symbol)} name terms, {len(symbols)} tickers")

    def ensure(self):
        if time.time() - self._built_at > 3600 or self._name_rx is None:
            with self._lock:
                if time.time() - self._built_at > 3600 or self._name_rx is None:
                    try:
                        self._build()
                    except Exception as e:
                        logger.error(f"Entity index build failed: {e}")

    def invalidate(self):
        self._built_at = 0.0

    def candidates(self, text: str) -> List[str]:
        self.ensure()
        found: List[str] = []
        if self._name_rx is not None:
            for m in self._name_rx.finditer(text):
                sym = self._term_to_symbol.get(m.group(0).lower())
                if sym and sym not in found:
                    found.append(sym)
        if self._sym_rx is not None:
            for m in self._sym_rx.finditer(text):
                if m.group(0) not in found:
                    found.append(m.group(0))
        return found[:12]

    def company(self, symbol: str) -> Tuple[str, Optional[str], List[str]]:
        return self._companies.get(symbol, (symbol, None, []))


entity_index = EntityIndex()


def extract_entities(headline: str, summary: str) -> List[Dict]:
    """
    Returns [{symbol, company_name, mention_type, relevance_score, is_primary, sector}], best first.
    Competitor and incidental mentions are kept but ranked low.
    """
    from stock_news_finder import stock_news_finder

    text = f"{headline}. {summary}"
    out = []
    for sym in entity_index.candidates(text):
        name, sector, aliases = entity_index.company(sym)
        mention, score = stock_news_finder.classify_company_mention(headline, summary, sym, name, aliases)
        out.append({"symbol": sym, "company_name": name, "mention_type": mention, "relevance_score": score, "sector": sector})
    out.sort(key=lambda e: e["relevance_score"], reverse=True)
    primary_done = False
    for e in out:
        e["is_primary"] = (not primary_done) and e["mention_type"] == "PRIMARY"
        primary_done = primary_done or e["is_primary"]
    return out


def classify_sector(text: str, entities: List[Dict]) -> str:
    for e in entities:
        if e["mention_type"] in ("PRIMARY", "SECONDARY") and e.get("sector") and e["sector"] != "Diversified":
            return e["sector"]
    if BROAD_RX.search(text):
        best = max(((len(rx.findall(text)), s) for s, rx in SECTOR_RX.items()), default=(0, None))
        if best[0] < 2:
            return "Broad Market"
    kw = keyword_sector(text)
    if kw:
        return kw
    if is_macro(text):
        return "Geopolitics & Commodities"
    return "Broad Market"


# ============================================================ company master enrichment

NIFTY500_URL = "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv"


def enrich_company_sectors(force: bool = False) -> int:
    """Pulls NSE's official Nifty 500 industry classification into CompanyMetadata (at most daily)."""
    with Session(engine) as session:
        stamp = session.get(AppSetting, "nifty500_sync")
        if stamp and not force and time.time() - float(stamp.value) < 86400:
            return 0
    try:
        resp = requests.get(NIFTY500_URL, timeout=15, headers={"User-Agent": "Mozilla/5.0 StockGPT/1.0"})
        resp.raise_for_status()
        rows = list(csv.DictReader(io.StringIO(resp.text)))
    except Exception as e:
        logger.warning(f"Nifty 500 sector enrichment skipped: {e}")
        return 0
    updated = 0
    with Session(engine) as session:
        existing = {c.symbol: c for c in session.exec(select(CompanyMetadata)).all()}
        for r in rows:
            sym = (r.get("Symbol") or "").strip().upper()
            sector = NSE_INDUSTRY_TO_SECTOR.get((r.get("Industry") or "").strip())
            if not sym or not sector:
                continue
            c = existing.get(sym)
            if c is None:
                c = CompanyMetadata(symbol=sym, company_name=(r.get("Company Name") or sym).strip(), sector=sector,
                                    industry=r.get("Industry"))
                session.add(c)
                updated += 1
            elif c.sector in (None, "", "Diversified") or c.sector in LEGACY_SECTOR_ALIASES or c.sector != sector:
                c.sector = sector
                c.industry = r.get("Industry") or c.industry
                session.add(c)
                updated += 1
        row = session.get(AppSetting, "nifty500_sync") or AppSetting(key="nifty500_sync", value="0")
        row.value = str(time.time())
        session.add(row)
        session.commit()
    entity_index.invalidate()
    logger.info(f"Enriched sectors for {updated} companies from NSE Nifty 500 list")
    return updated
