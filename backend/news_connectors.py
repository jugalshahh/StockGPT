import re
import html
import time
import hashlib
import logging
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional, Tuple
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode
import requests
from email.utils import parsedate_to_datetime
from rapidfuzz import fuzz

logger = logging.getLogger("news_connectors")
logger.setLevel(logging.INFO)

IST = timezone(timedelta(hours=5, minutes=30))

# ------------------------------------------------------------------ resilient fetching
# The server's network sometimes can't reach every news site for a minute or two at once. Each source retries once
# after a short pause, and a source that keeps failing is logged once an hour (not every 10 minutes per source).
RETRY_PAUSE = 3.0
_last_warned: Dict[str, float] = {}


def warn_throttled(key: str, message: str, every: float = 3600.0) -> None:
    now = time.time()
    if now - _last_warned.get(key, 0.0) >= every:
        _last_warned[key] = now
        logger.warning(message)


def get_with_retry(session, url: str, **kwargs):
    """session.get with one retry on timeouts / dropped connections (not on HTTP errors, which are answers)."""
    try:
        return session.get(url, **kwargs)
    except (requests.Timeout, requests.ConnectionError):
        time.sleep(RETRY_PAUSE)
        return session.get(url, **kwargs)


_BAD_XML_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_BARE_AMP = re.compile(rb"&(?!(?:[a-zA-Z][a-zA-Z0-9]{0,31}|#[0-9]{1,7}|#x[0-9a-fA-F]{1,6});)")


def parse_feed_xml(content: bytes):
    """ElementTree root of an RSS/Atom feed. Publishers sometimes ship invalid XML (a bare '&' in a headline, control
    characters); the strict parse failing used to drop the whole feed, so repair those and parse again."""
    try:
        return ET.fromstring(content)
    except ET.ParseError:
        fixed = _BARE_AMP.sub(b"&amp;", content)
        text = fixed.decode("utf-8", errors="replace")
        text = _BAD_XML_CHARS.sub("", text)
        try:
            return ET.fromstring(text.encode("utf-8"))
        except ET.ParseError as e:
            root = salvage_feed_items(text)   # still broken (e.g. RBI's feed): rebuild it from its <item> blocks
            if root is None:
                if re.match(r"\s*(<!doctype html|<html)", text, re.I):
                    raise ET.ParseError("the site returned a web page instead of a feed") from e
                raise
            return root


_ITEM_RE = re.compile(r"<item\b[^>]*>(.*?)</item>", re.I | re.S)
_FIELD_RES = {f: re.compile(rf"<{f}\b[^>]*>(.*?)</{f}>", re.I | re.S)
              for f in ("title", "link", "description", "pubDate", "guid")}
_CDATA_RE = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.S)


def salvage_feed_items(text: str):
    """Rebuild a minimal <rss><channel><item>... tree from an RSS document that isn't valid XML: each item's title,
    link, description, pubDate and guid are taken with a tolerant pattern. None when there are no items."""
    blocks = _ITEM_RE.findall(text or "")
    if not blocks:
        return None
    rss = ET.Element("rss")
    channel = ET.SubElement(rss, "channel")
    for block in blocks:
        item = ET.SubElement(channel, "item")
        for field, rx in _FIELD_RES.items():
            m = rx.search(block)
            if m:
                value = _CDATA_RE.sub(lambda c: c.group(1), m.group(1)).strip()
                ET.SubElement(item, field).text = html.unescape(value)
    return rss

def normalize_url(url: str) -> str:
    """Strips tracking UTM query parameters and normalizes URLs."""
    if not url:
        return ""
    try:
        parsed = urlparse(url.strip())
        clean_query = [(k, v) for k, v in parse_qsl(parsed.query) if not k.startswith("utm_") and k not in ["ref", "fbclid", "gclid"]]
        clean_url = urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, urlencode(clean_query), ""))
        return clean_url.rstrip("/")
    except Exception:
        return url.strip()

def compute_headline_hash(headline: str) -> str:
    """Computes SHA-256 fingerprint of normalized headline."""
    norm = re.sub(r'[^a-zA-Z0-9]', '', headline.lower())
    return hashlib.sha256(norm.encode('utf-8')).hexdigest()

def clean_html_text(text: str) -> str:
    """Cleans HTML tags, entities, and whitespace."""
    if not text:
        return ""
    clean = re.sub(r'<.*?>', '', text)
    return html.unescape(clean).strip()

def translate_to_english_if_needed(text: str) -> Optional[str]:
    """
    Detects if text contains Hindi / Devanagari or non-Latin Indic characters.
    Translates it cleanly to English. If translation fails, returns None so non-English
    news can be safely excluded.
    """
    if not text:
        return ""
    
    # Check if text contains Devanagari (\u0900 to \u097F) or other non-Latin Indic scripts
    has_indic = any('\u0900' <= ch <= '\u097F' for ch in text)
    if not has_indic:
        # Check overall proportion of non-ASCII characters
        non_ascii = sum(1 for ch in text if ord(ch) > 127)
        if non_ascii / max(len(text), 1) < 0.25:
            return text

    # Attempt automatic translation via Google Translate service
    try:
        url = f"https://translate.googleapis.com/translate_a/single?client=gtx&sl=auto&tl=en&dt=t&q={requests.utils.quote(text)}"
        resp = requests.get(url, timeout=4)
        if resp.status_code == 200:
            data = resp.json()
            translated = "".join([p[0] for p in data[0] if p and p[0]])
            if translated and not any('\u0900' <= ch <= '\u097F' for ch in translated):
                return translated.strip()
    except Exception as e:
        logger.warning(f"Translation failed for text: {e}")

    # If it is still non-English and cannot be translated, reject it
    return None

def parse_rss_pubdate(date_str: str) -> Optional[datetime]:
    """Parses RSS/ISO/NSE date strings to UTC. Returns None when unparseable (never invents 'now')."""
    if not date_str or not str(date_str).strip():
        return None
    s = str(date_str).strip()
    try:
        dt = parsedate_to_datetime(s)
        if dt is not None:
            return (dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt).astimezone(timezone.utc)
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return (dt.replace(tzinfo=IST) if dt.tzinfo is None else dt).astimezone(timezone.utc)
    except Exception:
        pass
    # NSE style "16-Nov-2026 23:38:57" and friends, published in IST
    for fmt in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%d-%b-%Y", "%d/%m/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=IST).astimezone(timezone.utc)
        except ValueError:
            continue
    return None

class BaseConnector:
    """Base class for independent news connectors with backoff and health tracking."""
    def __init__(self, source_id: str, name: str, source_type: str, credibility_weight: int):
        self.source_id = source_id
        self.name = name
        self.source_type = source_type
        self.credibility_weight = credibility_weight
        self.last_status_code = 0
        self.last_error: Optional[str] = None
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json,*/*;q=0.8"
        })

    def fetch_articles(self) -> List[Dict[str, Any]]:
        raise NotImplementedError

# ----------------- 1. OFFICIAL EXCHANGE CONNECTORS -----------------

class NSEAnnouncementConnector(BaseConnector):
    def __init__(self):
        super().__init__("NSE_CORP_ANNOUNCEMENTS", "NSE Official Announcements", "OFFICIAL_EXCHANGE", 20)
        self.url = "https://www.nseindia.com/api/corporate-announcements?index=equities"

    def fetch_articles(self) -> List[Dict[str, Any]]:
        articles = []
        try:
            resp = get_with_retry(self.session, self.url, headers={"Referer": "https://www.nseindia.com/"}, timeout=12)
            self.last_status_code = resp.status_code
            if resp.status_code == 200:
                data = resp.json()
                for item in data[:40]:
                    symbol = item.get("symbol", "").strip()
                    desc = item.get("desc", "").strip()
                    company = item.get("sm_name", symbol).strip()
                    att = item.get("attmntText", "")
                    pub_time = item.get("an_dt", "")
                    pdf_url = item.get("attmntFile", "")

                    if not desc:
                        continue

                    headline = f"{company} ({symbol}): {desc[:90]}"
                    summary = att if att and len(att) > 30 else f"Official regulatory corporate announcement filed by {company} on the National Stock Exchange of India."
                    link = pdf_url if pdf_url.startswith("http") else f"https://www.nseindia.com/companies-listing/corporate-filings-announcements"

                    articles.append({
                        "headline": headline,
                        "summary": summary,
                        "url": normalize_url(link),
                        "source_id": self.source_id,
                        "source_name": self.name,
                        "published_at": parse_rss_pubdate(pub_time) or parse_rss_pubdate(item.get("sort_date", "")) or datetime.now(timezone.utc),
                        "is_official": True,
                        "symbols": [symbol] if symbol else [],
                        "section": "MARKET_INTELLIGENCE"
                    })
        except Exception as e:
            self.last_error = str(e)
            warn_throttled(self.source_id, f"NSE announcement fetch error: {e}")
        return articles


class RSSConnector(BaseConnector):
    """Generic, config-driven RSS/Atom connector."""

    def __init__(self, source_id: str, name: str, source_type: str, weight: int, url: str, section: str,
                 is_official: bool = False, limit: int = 30, timeout: int = 12, headline_prefix: str = "",
                 default_summary: str = "", strip_publisher_suffix: bool = False, exclude: Optional[str] = None,
                 translate: bool = False):
        super().__init__(source_id, name, source_type, weight)
        self.url = url
        self.section = section
        self.is_official = is_official
        self.limit = limit
        self.timeout = timeout
        self.headline_prefix = headline_prefix
        self.default_summary = default_summary
        self.strip_publisher_suffix = strip_publisher_suffix
        self.exclude = re.compile(exclude, re.IGNORECASE) if exclude else None
        self.translate = translate

    def fetch_articles(self) -> List[Dict[str, Any]]:
        articles: List[Dict[str, Any]] = []
        self.last_error = None
        try:
            resp = get_with_retry(self.session, self.url, timeout=self.timeout)
            self.last_status_code = resp.status_code
            if resp.status_code != 200:
                self.last_error = f"HTTP {resp.status_code}"
                return articles
            root = parse_feed_xml(resp.content)
            items = root.findall(".//item")
            atom = False
            if not items:  # Atom feeds
                items = root.findall(".//{http://www.w3.org/2005/Atom}entry")
                atom = True
            for item in items[: self.limit]:
                if atom:
                    ns = "{http://www.w3.org/2005/Atom}"
                    title = clean_html_text(item.findtext(f"{ns}title", ""))
                    link_el = item.find(f"{ns}link")
                    link = (link_el.get("href") if link_el is not None else "") or ""
                    pub = item.findtext(f"{ns}updated", "") or item.findtext(f"{ns}published", "")
                    desc = clean_html_text(item.findtext(f"{ns}summary", ""))
                else:
                    title = clean_html_text(item.findtext("title", ""))
                    link = (item.findtext("link", "") or "").strip()
                    pub = item.findtext("pubDate", "") or item.findtext("{http://purl.org/dc/elements/1.1/}date", "")
                    desc = clean_html_text(item.findtext("description", ""))
                if not title:
                    continue
                if self.strip_publisher_suffix and " - " in title:
                    title = title.rsplit(" - ", 1)[0].strip()
                if self.exclude and self.exclude.search(title):
                    continue
                if self.translate:
                    title = translate_to_english_if_needed(title)
                    if not title:
                        continue
                    desc = (translate_to_english_if_needed(desc) if desc else title) or title
                published = parse_rss_pubdate(pub)
                if published is None:
                    continue  # never invent a timestamp: undated items are dropped
                # Some Indian feeds (e.g. RBI) label IST clock times as UTC, which puts them 5h30m in the future
                now_utc = datetime.now(timezone.utc)
                ist_shift = timedelta(hours=5, minutes=30)
                if published > now_utc + timedelta(minutes=10) and published - ist_shift <= now_utc + timedelta(minutes=10):
                    published -= ist_shift
                summary = desc if len(desc) > 20 else (self.default_summary or title)
                articles.append({
                    "headline": f"{self.headline_prefix}{title}",
                    "summary": summary[:1200],
                    "url": normalize_url(link),
                    "source_id": self.source_id,
                    "source_name": self.name,
                    "published_at": published,
                    "is_official": self.is_official,
                    "symbols": [],
                    "section": self.section,
                })
        except Exception as e:
            self.last_error = str(e)[:300]
            warn_throttled(self.source_id, f"{self.name} fetch error: {e}")
        return articles


MI, GM = "MARKET_INTELLIGENCE", "GLOBAL_MACRO"

ALL_CONNECTORS: List[BaseConnector] = [
    # Official exchange & regulators
    NSEAnnouncementConnector(),
    RSSConnector("RBI_PRESS_RELEASES", "Reserve Bank of India (RBI)", "OFFICIAL_REGULATORY", 20,
                 "https://rbi.org.in/pressreleases_rss.xml", GM, is_official=True,
                 default_summary="Official press release issued by the Reserve Bank of India."),
    # PIB removed: its English feed now serves undated Hindi items and took ~20s per sync.
    RSSConnector("FED_RESERVE", "Federal Reserve Board (US)", "OFFICIAL_REGULATORY", 20,
                 "https://www.federalreserve.gov/feeds/press_all.xml", GM, is_official=True, limit=15,
                 headline_prefix="US Federal Reserve: ",
                 exclude=r"enforcement action|termination of enforcement|application|approval of proposal"),
    RSSConnector("ECB_PRESS", "European Central Bank (ECB)", "OFFICIAL_REGULATORY", 18,
                 "https://www.ecb.europa.eu/rss/press.html", GM, is_official=True, limit=15, timeout=15, headline_prefix="ECB: "),
    # Indian financial press
    RSSConnector("ECONOMIC_TIMES", "The Economic Times", "MAINSTREAM_FINANCIAL", 15,
                 "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms", MI),
    RSSConnector("ET_STOCKS", "The Economic Times · Stocks", "MAINSTREAM_FINANCIAL", 15,
                 "https://economictimes.indiatimes.com/markets/stocks/news/rssfeeds/2146842.cms", MI, limit=40),
    RSSConnector("ET_ECONOMY", "The Economic Times · Economy", "MAINSTREAM_FINANCIAL", 14,
                 "https://economictimes.indiatimes.com/news/economy/rssfeeds/1373380680.cms", GM, limit=25),
    RSSConnector("BUSINESS_STANDARD", "Business Standard", "MAINSTREAM_FINANCIAL", 15,
                 "https://www.business-standard.com/rss/markets-106.rss", MI),
    RSSConnector("BS_COMPANIES", "Business Standard · Companies", "MAINSTREAM_FINANCIAL", 15,
                 "https://www.business-standard.com/rss/companies-101.rss", MI),
    RSSConnector("BS_ECONOMY", "Business Standard · Economy", "MAINSTREAM_FINANCIAL", 14,
                 "https://www.business-standard.com/rss/economy-102.rss", GM, limit=20),
    RSSConnector("MINT_MARKETS", "Mint · Markets", "MAINSTREAM_FINANCIAL", 15, "https://www.livemint.com/rss/markets", MI),
    RSSConnector("MINT_COMPANIES", "Mint · Companies", "MAINSTREAM_FINANCIAL", 15, "https://www.livemint.com/rss/companies", MI),
    RSSConnector("HBL_MARKETS", "BusinessLine · Markets", "MAINSTREAM_FINANCIAL", 14,
                 "https://www.thehindubusinessline.com/markets/feeder/default.rss", MI, limit=40),
    RSSConnector("HBL_COMPANIES", "BusinessLine · Companies", "MAINSTREAM_FINANCIAL", 14,
                 "https://www.thehindubusinessline.com/companies/feeder/default.rss", MI, limit=40),
    # NDTV Profit removed: its 'latest' feed mixes lifestyle stories with markets.
    # Global macro & commodities
    RSSConnector("GLOBAL_MACRO_FEED", "Global Macro Wire", "MAINSTREAM_FINANCIAL", 12,
                 "https://news.google.com/rss/search?q=(Fed+OR+ECB+OR+%22central+bank%22+OR+crude+OR+OPEC+OR+gold+OR+tariffs)+when:2d&hl=en-US&gl=US&ceid=US:en",
                 GM, limit=25, strip_publisher_suffix=True),
    RSSConnector("OILPRICE", "OilPrice.com", "MAINSTREAM_FINANCIAL", 12, "https://oilprice.com/rss/main", GM, limit=15),
    RSSConnector("INVESTING_COMMODITIES", "Investing.com · Commodities", "MAINSTREAM_FINANCIAL", 12,
                 "https://www.investing.com/rss/news_11.rss", GM, limit=15),
]


def fetch_all_parallel(max_workers: int = 8) -> List[Tuple[BaseConnector, List[Dict[str, Any]], int]]:
    """Fetches every connector concurrently. Returns (connector, items, duration_ms)."""
    from concurrent.futures import ThreadPoolExecutor

    def run(conn: BaseConnector):
        t0 = time.time()
        try:
            items = conn.fetch_articles()
        except Exception as e:  # connectors already catch, this is a last resort
            conn.last_error = str(e)
            items = []
        return conn, items, int((time.time() - t0) * 1000)

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        return list(pool.map(run, ALL_CONNECTORS))
