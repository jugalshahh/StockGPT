import re
import html
import time
import hashlib
import logging
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode
import requests
from email.utils import parsedate_to_datetime
from rapidfuzz import fuzz

logger = logging.getLogger("news_connectors")
logger.setLevel(logging.INFO)

IST = timezone(timedelta(hours=5, minutes=30))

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

def parse_rss_pubdate(date_str: str) -> datetime:
    """Converts RSS pubDate or ISO string to UTC datetime."""
    if not date_str:
        return datetime.now(timezone.utc)
    try:
        dt = parsedate_to_datetime(date_str)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        pass
    # Fallback ISO
    for fmt in ["%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"]:
        try:
            return datetime.strptime(date_str[:19], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return datetime.now(timezone.utc)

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
            resp = self.session.get(self.url, headers={"Referer": "https://www.nseindia.com/"}, timeout=8)
            self.last_status_code = resp.status_code
            if resp.status_code == 200:
                data = resp.json()
                for item in data[:25]:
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
                        "published_at": parse_rss_pubdate(pub_time),
                        "is_official": True,
                        "symbols": [symbol] if symbol else [],
                        "section": "MARKET_INTELLIGENCE"
                    })
        except Exception as e:
            self.last_error = str(e)
            logger.warning(f"NSE announcement fetch error: {e}")
        return articles

class BSEAnnouncementConnector(BaseConnector):
    def __init__(self):
        super().__init__("BSE_CORP_ANNOUNCEMENTS", "BSE Official Announcements", "OFFICIAL_EXCHANGE", 20)
        self.url = "https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w?strCat=-1&strPrevDate=20261107&strScrip=&strSearch=P&strToDate=20261108&strType=C"

    def fetch_articles(self) -> List[Dict[str, Any]]:
        articles = []
        try:
            resp = self.session.get(self.url, timeout=8)
            self.last_status_code = resp.status_code
            if resp.status_code == 200:
                data = resp.json()
                table = data.get("Table", [])
                for item in table[:20]:
                    scrip = str(item.get("SCRIP_CD", "")).strip()
                    s_name = item.get("SLONGNAME", "").strip()
                    head = item.get("NEWSSUB", "").strip()
                    body = item.get("NEWS_DT", "")
                    if head:
                        articles.append({
                            "headline": f"{s_name}: {head}",
                            "summary": clean_html_text(item.get("HEADLINE", head)),
                            "url": f"https://www.bseindia.com/corporates/ann.html?scrip={scrip}",
                            "source_id": self.source_id,
                            "source_name": self.name,
                            "published_at": parse_rss_pubdate(body),
                            "is_official": True,
                            "symbols": [s_name] if s_name else [],
                            "section": "MARKET_INTELLIGENCE"
                        })
        except Exception as e:
            self.last_error = str(e)
            logger.warning(f"BSE announcement fetch error: {e}")
        return articles

# ----------------- 2. OFFICIAL REGULATORY CONNECTORS -----------------

class RBIPressConnector(BaseConnector):
    def __init__(self):
        super().__init__("RBI_PRESS_RELEASES", "Reserve Bank of India (RBI)", "OFFICIAL_REGULATORY", 20)
        self.url = "https://rbi.org.in/pressreleases_rss.xml"

    def fetch_articles(self) -> List[Dict[str, Any]]:
        articles = []
        try:
            resp = self.session.get(self.url, timeout=8)
            self.last_status_code = resp.status_code
            if resp.status_code == 200:
                root = ET.fromstring(resp.content)
                for item in root.findall(".//item")[:20]:
                    title = clean_html_text(item.findtext("title", ""))
                    link = item.findtext("link", "").strip()
                    pub_date = item.findtext("pubDate", "")
                    desc = clean_html_text(item.findtext("description", ""))
                    if title:
                        articles.append({
                            "headline": title,
                            "summary": desc if len(desc) > 20 else f"Official regulatory announcement and press release issued by the Reserve Bank of India.",
                            "url": normalize_url(link),
                            "source_id": self.source_id,
                            "source_name": self.name,
                            "published_at": parse_rss_pubdate(pub_date),
                            "is_official": True,
                            "symbols": ["BANKNIFTY", "HDFCBANK", "SBIN"],
                            "section": "GLOBAL_MACRO"
                        })
        except Exception as e:
            self.last_error = str(e)
            logger.warning(f"RBI press release fetch error: {e}")
        return articles

class SEBIPressConnector(BaseConnector):
    def __init__(self):
        super().__init__("SEBI_PRESS_RELEASES", "Securities & Exchange Board of India (SEBI)", "OFFICIAL_REGULATORY", 20)
        self.url = "https://www.sebi.gov.in/sebirss.xml"

    def fetch_articles(self) -> List[Dict[str, Any]]:
        articles = []
        try:
            resp = self.session.get(self.url, timeout=8)
            self.last_status_code = resp.status_code
            if resp.status_code == 200:
                root = ET.fromstring(resp.content)
                for item in root.findall(".//item")[:20]:
                    title = clean_html_text(item.findtext("title", ""))
                    link = item.findtext("link", "").strip()
                    pub_date = item.findtext("pubDate", "")
                    desc = clean_html_text(item.findtext("description", ""))
                    if title:
                        articles.append({
                            "headline": title,
                            "summary": desc if len(desc) > 20 else f"Official regulatory circular and order from Securities and Exchange Board of India (SEBI).",
                            "url": normalize_url(link),
                            "source_id": self.source_id,
                            "source_name": self.name,
                            "published_at": parse_rss_pubdate(pub_date),
                            "is_official": True,
                            "symbols": ["NIFTY"],
                            "section": "MARKET_INTELLIGENCE"
                        })
        except Exception as e:
            self.last_error = str(e)
            logger.warning(f"SEBI press release fetch error: {e}")
        return articles

class PIBConnector(BaseConnector):
    def __init__(self):
        super().__init__("PIB_FINANCE", "Press Information Bureau (PIB)", "OFFICIAL_REGULATORY", 18)
        self.url = "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1"

    def fetch_articles(self) -> List[Dict[str, Any]]:
        articles = []
        try:
            resp = self.session.get(self.url, timeout=8)
            self.last_status_code = resp.status_code
            if resp.status_code == 200:
                root = ET.fromstring(resp.content)
                for item in root.findall(".//item")[:20]:
                    title = clean_html_text(item.findtext("title", ""))
                    link = item.findtext("link", "").strip()
                    pub_date = item.findtext("pubDate", "")
                    desc = clean_html_text(item.findtext("description", ""))

                    # Translate Hindi / Indic titles & summaries to English
                    eng_title = translate_to_english_if_needed(title)
                    if not eng_title:
                        continue  # Skip if translation failed or non-English

                    eng_desc = translate_to_english_if_needed(desc) if desc else eng_title
                    if not eng_desc:
                        eng_desc = eng_title

                    articles.append({
                        "headline": eng_title,
                        "summary": eng_desc if len(eng_desc) > 20 else eng_title,
                        "url": normalize_url(link),
                        "source_id": self.source_id,
                        "source_name": self.name,
                        "published_at": parse_rss_pubdate(pub_date),
                        "is_official": True,
                        "symbols": ["NIFTY"],
                        "section": "GLOBAL_MACRO"
                    })
        except Exception as e:
            self.last_error = str(e)
            logger.warning(f"PIB fetch error: {e}")
        return articles

class FedPressConnector(BaseConnector):
    def __init__(self):
        super().__init__("FED_RESERVE", "Federal Reserve Board (US)", "OFFICIAL_REGULATORY", 20)
        self.url = "https://www.federalreserve.gov/feeds/press_all.xml"

    def fetch_articles(self) -> List[Dict[str, Any]]:
        articles = []
        try:
            resp = self.session.get(self.url, timeout=8)
            self.last_status_code = resp.status_code
            if resp.status_code == 200:
                root = ET.fromstring(resp.content)
                for item in root.findall(".//item")[:15]:
                    title = clean_html_text(item.findtext("title", ""))
                    link = item.findtext("link", "").strip()
                    pub_date = item.findtext("pubDate", "")
                    desc = clean_html_text(item.findtext("description", ""))
                    if title:
                        articles.append({
                            "headline": f"US Federal Reserve: {title}",
                            "summary": desc if len(desc) > 20 else title,
                            "url": normalize_url(link),
                            "source_id": self.source_id,
                            "source_name": self.name,
                            "published_at": parse_rss_pubdate(pub_date),
                            "is_official": True,
                            "symbols": ["USD/INR", "NIFTY"],
                            "section": "GLOBAL_MACRO"
                        })
        except Exception as e:
            self.last_error = str(e)
            logger.warning(f"Federal reserve fetch error: {e}")
        return articles

class ECBConnector(BaseConnector):
    def __init__(self):
        super().__init__("ECB_PRESS", "European Central Bank (ECB)", "OFFICIAL_REGULATORY", 18)
        self.url = "https://www.ecb.europa.eu/rss/press.html"

    def fetch_articles(self) -> List[Dict[str, Any]]:
        articles = []
        try:
            resp = self.session.get(self.url, timeout=8)
            self.last_status_code = resp.status_code
            if resp.status_code == 200:
                root = ET.fromstring(resp.content)
                for item in root.findall(".//item")[:10]:
                    title = clean_html_text(item.findtext("title", ""))
                    link = item.findtext("link", "").strip()
                    pub_date = item.findtext("pubDate", "")
                    desc = clean_html_text(item.findtext("description", ""))
                    if title:
                        articles.append({
                            "headline": f"ECB: {title}",
                            "summary": desc if len(desc) > 20 else title,
                            "url": normalize_url(link),
                            "source_id": self.source_id,
                            "source_name": self.name,
                            "published_at": parse_rss_pubdate(pub_date),
                            "is_official": True,
                            "symbols": ["Global Macro"],
                            "section": "GLOBAL_MACRO"
                        })
        except Exception as e:
            self.last_error = str(e)
            logger.warning(f"ECB fetch error: {e}")
        return articles

# ----------------- 3. DISCOVERY FINANCIAL MEDIA CONNECTORS -----------------

class BusinessStandardConnector(BaseConnector):
    def __init__(self):
        super().__init__("BUSINESS_STANDARD", "Business Standard", "MAINSTREAM_FINANCIAL", 15)
        self.url = "https://www.business-standard.com/rss/markets-106.rss"

    def fetch_articles(self) -> List[Dict[str, Any]]:
        articles = []
        try:
            resp = self.session.get(self.url, timeout=8)
            self.last_status_code = resp.status_code
            if resp.status_code == 200:
                root = ET.fromstring(resp.content)
                for item in root.findall(".//item")[:20]:
                    title = clean_html_text(item.findtext("title", ""))
                    link = item.findtext("link", "").strip()
                    pub_date = item.findtext("pubDate", "")
                    desc = clean_html_text(item.findtext("description", ""))
                    if title:
                        articles.append({
                            "headline": title,
                            "summary": desc if len(desc) > 20 else title,
                            "url": normalize_url(link),
                            "source_id": self.source_id,
                            "source_name": self.name,
                            "published_at": parse_rss_pubdate(pub_date),
                            "is_official": False,
                            "symbols": [],
                            "section": "MARKET_INTELLIGENCE"
                        })
        except Exception as e:
            self.last_error = str(e)
            logger.warning(f"Business Standard fetch error: {e}")
        return articles

class EconomicTimesConnector(BaseConnector):
    def __init__(self):
        super().__init__("ECONOMIC_TIMES", "The Economic Times", "MAINSTREAM_FINANCIAL", 15)
        self.url = "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms"

    def fetch_articles(self) -> List[Dict[str, Any]]:
        articles = []
        try:
            resp = self.session.get(self.url, timeout=8)
            self.last_status_code = resp.status_code
            if resp.status_code == 200:
                root = ET.fromstring(resp.content)
                for item in root.findall(".//item")[:20]:
                    title = clean_html_text(item.findtext("title", ""))
                    link = item.findtext("link", "").strip()
                    pub_date = item.findtext("pubDate", "")
                    desc = clean_html_text(item.findtext("description", ""))
                    if title:
                        articles.append({
                            "headline": title,
                            "summary": desc if len(desc) > 20 else title,
                            "url": normalize_url(link),
                            "source_id": self.source_id,
                            "source_name": self.name,
                            "published_at": parse_rss_pubdate(pub_date),
                            "is_official": False,
                            "symbols": [],
                            "section": "MARKET_INTELLIGENCE"
                        })
        except Exception as e:
            self.last_error = str(e)
            logger.warning(f"Economic Times fetch error: {e}")
        return articles

class GlobalMacroMediaConnector(BaseConnector):
    def __init__(self):
        super().__init__("GLOBAL_MACRO_FEED", "Global Geopolitics & Macro Wire", "MAINSTREAM_FINANCIAL", 14)
        self.url = "https://news.google.com/rss/search?q=geopolitics+crude+oil+gold+Fed+central+bank+when:2d&hl=en-US&gl=US&ceid=US:en"

    def fetch_articles(self) -> List[Dict[str, Any]]:
        articles = []
        try:
            resp = self.session.get(self.url, timeout=8)
            self.last_status_code = resp.status_code
            if resp.status_code == 200:
                root = ET.fromstring(resp.content)
                for item in root.findall(".//item")[:20]:
                    title = clean_html_text(item.findtext("title", ""))
                    link = item.findtext("link", "").strip()
                    pub_date = item.findtext("pubDate", "")
                    desc = clean_html_text(item.findtext("description", ""))
                    source = "Global Wire"
                    if " - " in title:
                        parts = title.rsplit(" - ", 1)
                        title = parts[0]
                        source = parts[1]
                    if title:
                        articles.append({
                            "headline": title,
                            "summary": desc if len(desc) > 20 else title,
                            "url": normalize_url(link),
                            "source_id": self.source_id,
                            "source_name": source,
                            "published_at": parse_rss_pubdate(pub_date),
                            "is_official": False,
                            "symbols": ["Crude Oil", "Gold", "USD/INR"],
                            "section": "GLOBAL_MACRO"
                        })
        except Exception as e:
            self.last_error = str(e)
            logger.warning(f"Global macro feed error: {e}")
        return articles

ALL_CONNECTORS: List[BaseConnector] = [
    NSEAnnouncementConnector(),
    BSEAnnouncementConnector(),
    RBIPressConnector(),
    SEBIPressConnector(),
    PIBConnector(),
    FedPressConnector(),
    ECBConnector(),
    BusinessStandardConnector(),
    EconomicTimesConnector(),
    GlobalMacroMediaConnector()
]
