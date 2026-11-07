import time
import re
import html
import csv
import io
import json
import os
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional
import requests
from dotenv import load_dotenv

# Ensure environment variables are loaded
load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

# IST Timezone
IST = timezone(timedelta(hours=5, minutes=30))

class FinancialNewsService:
    def __init__(self):
        self._cache_india_news: List[Dict[str, Any]] = []
        self._cache_global_news: List[Dict[str, Any]] = []
        self._cache_ipo_data: Optional[Dict[str, List[Dict[str, Any]]]] = None
        self._last_india_fetch: float = 0.0
        self._last_global_fetch: float = 0.0
        self._last_ipo_fetch: float = 0.0
        self._cache_ttl: float = 60.0  # 1-minute live caching for news
        self._ipo_cache_ttl: float = 300.0  # 5-minute caching for live IPO tracker

    def _clean_html(self, raw_html: str) -> str:
        """Strips HTML tags and unescapes entities."""
        if not raw_html:
            return ""
        clean = re.sub(r'<.*?>', '', raw_html)
        return html.unescape(clean).strip()

    def _infer_metadata(self, title: str, description: str, is_global: bool = False) -> Dict[str, Any]:
        """Classifies impact, sentiment, related stocks, and sector using rule-based heuristics."""
        text = f"{title} {description}".upper()
        
        # Sector matching
        sector = "Broad Market"
        if any(w in text for w in ["BANK", "HDFC", "ICICI", "SBIN", "RBI", "REPO", "NPA", "CREDIT", "LOAN"]):
            sector = "Banking & Financials"
        elif any(w in text for w in ["IT", "TECH", "TCS", "INFOSYS", "WIPRO", "HCL", "AI", "SAAS", "SOFTWARE"]):
            sector = "Information Technology"
        elif any(w in text for w in ["AUTO", "VEHICLE", "EV", "TATA MOTORS", "MARUTI", "MAHINDRA", "BAJAJ"]):
            sector = "Automobile"
        elif any(w in text for w in ["OIL", "GAS", "CRUDE", "RELIANCE", "PETROL", "ENERGY", "OPEC", "BPCL", "ONGC"]):
            sector = "Energy, Oil & Gas"
        elif any(w in text for w in ["PHARMA", "DRUG", "HEALTHCARE", "SUN PHARMA", "HOSPITAL", "FDA"]):
            sector = "Pharmaceuticals"
        elif any(w in text for w in ["METAL", "STEEL", "TATA STEEL", "JINDAL", "ALUMINIUM", "COPPER"]):
            sector = "Metals & Mining"
        elif any(w in text for w in ["WAR", "CONFLICT", "ISRAEL", "IRAN", "UKRAINE", "RUSSIA", "MILITARY", "MISSILE"]):
            sector = "Geopolitics & Defense"

        # Ticker matching
        tickers = []
        ticker_map = {
            "RELIANCE": "RELIANCE", "TCS": "TCS", "HDFC": "HDFCBANK", "INFOSYS": "INFY",
            "ICICI": "ICICIBANK", "TATA MOTORS": "TATAMOTORS", "SBI": "SBIN", "STATE BANK": "SBIN",
            "BHARTI AIRTEL": "BHARTIARTL", "AIRTEL": "BHARTIARTL", "ITC": "ITC", "KOTAK": "KOTAKBANK",
            "L&T": "LT", "LARSEN": "LT", "MARUTI": "MARUTI", "WIPRO": "WIPRO", "AXIS": "AXISBANK",
            "BAJAJ": "BAJFINANCE", "TITAN": "TITAN", "SUN PHARMA": "SUNPHARMA", "TATA STEEL": "TATASTEEL"
        }
        for keyword, sym in ticker_map.items():
            if keyword in text and sym not in tickers:
                tickers.append(sym)

        # Criticality / Impact
        critical_keywords = [
            "WAR", "MISSILE", "ATTACK", "CRUDE JUMPS", "RBI HIKES", "RBI CUTS", "RATE HIKE", 
            "RATE CUT", "FED SURPRISE", "SEBI BANS", "SEBI CRACKDOWN", "SANCTIONS", "CRASH",
            "RECORD SURGE", "EMERGENCY", "OUTBREAK", "INVASION", "CEASEFIRE"
        ]
        high_keywords = [
            "EARNINGS", "PROFIT RISES", "PROFIT JUMPS", "NET LOSS", "REVENUE", "ACQUISITION", 
            "MERGER", "INFLATION", "GDP", "DEFICIT", "DIVIDEND", "IPO", "STAKE SALE"
        ]

        if any(w in text for w in critical_keywords):
            impact = "CRITICAL"
        elif any(w in text for w in high_keywords):
            impact = "HIGH"
        else:
            impact = "MEDIUM"

        # Sentiment Analysis
        bullish_words = ["SURGES", "JUMPS", "RISES", "HIGHER", "PROFIT UP", "BEATS", "GROWTH", "BOOST", "RALLY", "UPGRADE", "EXPANSION", "DIVIDEND"]
        bearish_words = ["PLUNGES", "DROPS", "SLUMPS", "FALLS", "LOSS", "MISSES", "DECLINE", "CRASH", "PROBE", "FINED", "DOWNGRADE", "WAR", "TENSION", "INFLATION RISES"]

        bull_count = sum(1 for w in bullish_words if w in text)
        bear_count = sum(1 for w in bearish_words if w in text)

        if bull_count > bear_count:
            sentiment = "BULLISH"
            sentiment_score = min(95, 50 + (bull_count - bear_count) * 15)
        elif bear_count > bull_count:
            sentiment = "BEARISH"
            sentiment_score = max(-95, -50 - (bear_count - bull_count) * 15)
        else:
            sentiment = "NEUTRAL"
            sentiment_score = 0

        # Synthesis of Questions
        people_reaction = (
            "Bullish momentum and accumulation observed across market participants."
            if sentiment == "BULLISH"
            else "Cautionary sentiment and profit booking or risk-off hedging prevalent."
            if sentiment == "BEARISH"
            else "Cautious wait-and-watch approach ahead of further developments."
        )

        probable_next_move = (
            f"Expect potential upward strength or gap-up continuation; watch nearest resistance for breakout."
            if sentiment == "BULLISH"
            else f"Risk of downward retest or profit-taking; monitor critical support for invalidation."
            if sentiment == "BEARISH"
            else "Range-bound consolidation likely as market digests this development."
        )

        return {
            "sector": sector,
            "tickers": tickers,
            "impact": impact,
            "sentiment": sentiment,
            "sentiment_score": sentiment_score,
            "people_reaction": people_reaction,
            "probable_next_move": probable_next_move
        }

    def fetch_indian_market_news(self) -> List[Dict[str, Any]]:
        """Fetches live real-time financial and stock market news for Indian markets."""
        now = time.time()
        if self._cache_india_news and (now - self._last_india_fetch < self._cache_ttl):
            return self._cache_india_news

        rss_urls = [
            "https://news.google.com/rss/search?q=NSE+BSE+Indian+Stock+Market+when:2d&hl=en-IN&gl=IN&ceid=IN:en",
            "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms",
            "https://www.livemint.com/rss/markets"
        ]

        items = []
        seen_titles = set()

        for url in rss_urls:
            try:
                resp = requests.get(url, timeout=4, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
                if resp.status_code == 200:
                    root = ET.fromstring(resp.content)
                    for item in root.findall(".//item")[:15]:
                        title = self._clean_html(item.findtext("title", ""))
                        link = item.findtext("link", "").strip()
                        pub_date = item.findtext("pubDate", "")
                        desc = self._clean_html(item.findtext("description", ""))

                        norm_title = re.sub(r'[^a-zA-Z0-9]', '', title.lower())
                        if not norm_title or norm_title in seen_titles:
                            continue
                        seen_titles.add(norm_title)

                        # Parse source name
                        source = "Financial Media"
                        if " - " in title:
                            parts = title.rsplit(" - ", 1)
                            title = parts[0]
                            source = parts[1]

                        meta = self._infer_metadata(title, desc, is_global=False)

                        # Structured summary bullets
                        summary_bullets = [
                            f"Key focus on {meta['sector']}: {title[:110]}...",
                            f"Overall market sentiment currently graded as {meta['sentiment']} with {meta['impact']} importance.",
                            f"Actionable catalyst tracking: {meta['probable_next_move']}"
                        ]

                        items.append({
                            "id": f"in_{len(items)+1}_{int(now)}",
                            "title": title,
                            "summary": desc if desc and len(desc) > 30 else f"Live market report regarding {title}. Affects {meta['sector']} with {meta['sentiment']} posture.",
                            "summary_bullets": summary_bullets,
                            "link": link or "https://www.nseindia.com",
                            "source": source,
                            "published_at": pub_date or datetime.now(tz=IST).strftime("%a, %d %b %Y %H:%M:%S IST"),
                            "category": "INDIA_EQUITIES",
                            **meta
                        })
            except Exception as e:
                continue

        # Sort with CRITICAL first, then HIGH, then others
        impact_priority = {"CRITICAL": 3, "HIGH": 2, "MEDIUM": 1, "LOW": 0}
        items.sort(key=lambda x: impact_priority.get(x["impact"], 0), reverse=True)

        if items:
            self._cache_india_news = items
            self._last_india_fetch = now

        return self._cache_india_news

    def fetch_global_macro_news(self) -> List[Dict[str, Any]]:
        """Fetches live global macro, war/geopolitics, central banks, and US/European market developments."""
        now = time.time()
        if self._cache_global_news and (now - self._last_global_fetch < self._cache_ttl):
            return self._cache_global_news

        rss_urls = [
            "https://news.google.com/rss/search?q=Global+Stock+Market+Federal+Reserve+Crude+War+when:2d&hl=en-US&gl=US&ceid=US:en",
            "https://www.cnbc.com/id/100003114/device/rss/rss.html"
        ]

        items = []
        seen_titles = set()

        for url in rss_urls:
            try:
                resp = requests.get(url, timeout=4, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
                if resp.status_code == 200:
                    root = ET.fromstring(resp.content)
                    for item in root.findall(".//item")[:15]:
                        title = self._clean_html(item.findtext("title", ""))
                        link = item.findtext("link", "").strip()
                        pub_date = item.findtext("pubDate", "")
                        desc = self._clean_html(item.findtext("description", ""))

                        norm_title = re.sub(r'[^a-zA-Z0-9]', '', title.lower())
                        if not norm_title or norm_title in seen_titles:
                            continue
                        seen_titles.add(norm_title)

                        source = "Global Wire"
                        if " - " in title:
                            parts = title.rsplit(" - ", 1)
                            title = parts[0]
                            source = parts[1]

                        meta = self._infer_metadata(title, desc, is_global=True)

                        summary_bullets = [
                            f"Global Macro Watch: {title[:110]}...",
                            f"Macro risk factor for emerging markets and commodities classified as {meta['impact']}.",
                            f"Cross-border ripple effect: {meta['probable_next_move']}"
                        ]

                        items.append({
                            "id": f"gl_{len(items)+1}_{int(now)}",
                            "title": title,
                            "summary": desc if desc and len(desc) > 30 else f"International market development on {title}. Global impact ranked as {meta['impact']}.",
                            "summary_bullets": summary_bullets,
                            "link": link or "https://www.reuters.com/markets",
                            "source": source,
                            "published_at": pub_date or datetime.now(tz=IST).strftime("%a, %d %b %Y %H:%M:%S IST"),
                            "category": "GLOBAL_MACRO",
                            **meta
                        })
            except Exception:
                continue

        impact_priority = {"CRITICAL": 3, "HIGH": 2, "MEDIUM": 1, "LOW": 0}
        items.sort(key=lambda x: impact_priority.get(x["impact"], 0), reverse=True)

        if items:
            self._cache_global_news = items
            self._last_global_fetch = now

        return self._cache_global_news

    def get_critical_breaking_news(self) -> List[Dict[str, Any]]:
        """Returns the top critical, market-moving events of the day for the floating header strip."""
        all_news = self.fetch_indian_market_news() + self.fetch_global_macro_news()
        critical_items = [n for n in all_news if n.get("impact") in ["CRITICAL", "HIGH"]]
        if not critical_items:
            critical_items = all_news[:5]
        return critical_items[:6]

    def get_upcoming_earnings_calendar(self) -> List[Dict[str, Any]]:
        """
        Returns structured calendar of upcoming earnings announcements & board meetings
        sourced directly from verified exchange disclosures and genuine market estimates.
        """
        try:
            from earnings_service import earnings_pipeline
            return earnings_pipeline.get_upcoming_earnings_calendar(limit=35)
        except Exception as e:
            logger.error(f"Error fetching verified earnings pipeline: {e}")
            return []

    def _extract_ipos_via_ai_from_rss(self, headlines: List[str]) -> List[Dict[str, Any]]:
        """
        Uses Gemini AI to intelligently parse unstructured RSS headlines from
        Economic Times and Google News, accurately determining company name, status
        (OPEN, UPCOMING, or CLOSED), tentative dates, issue size, and sector.
        """
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key or not headlines:
            return []

        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key, http_options=types.HttpOptions(api_version="v1beta"))
            
            prompt = f"""
You are an expert financial market analyst specializing in Indian IPOs (NSE/BSE).
Analyze these raw financial news headlines and articles from Economic Times and Google News:

```
{json.dumps(headlines[:30], indent=2)}
```

Extract verified Indian IPOs. Strictly follow these classification rules:
1. "status":
   - "OPEN": Only if the subscription is currently open or active right now.
   - "UPCOMING": If the company filed DRHP with SEBI, received SEBI approval, or is planning an IPO in the future (e.g. late 2026 or 2027). They are NOT yet open or listed.
   - "CLOSED": If the IPO has already closed, listed, or completed allotment. Only include if closed in 2025, 2026, or 2027.
2. Return a strict JSON array of objects with these exact keys:
   - "company_name": Full name of the company
   - "symbol": 4-10 char ticker
   - "category": "Mainboard" or "SME"
   - "status": "OPEN", "UPCOMING", or "CLOSED"
   - "issue_period": Date range or tentative timeframe (e.g. "Late Nov 2026", "Q1 2027", "28 - 30 Oct 2026")
   - "price_band": String like "₹120 - ₹130" or "TBA"
   - "issue_size": String like "₹450 Cr" or "TBA"
   - "lot_size": estimated integer or string
   - "gmp": Grey market premium if mentioned or "TBA"
   - "sector": Industry sector
   - "closed_date": Date if status is CLOSED (e.g. "04 Nov 2026"), else null
   - "listing_gain": Listing gain percentage string if CLOSED (e.g. "+34.5%"), else null

Output JSON only without markdown formatting.
"""
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.1
                )
            )
            parsed = json.loads(response.text)
            if isinstance(parsed, list):
                return parsed
            elif isinstance(parsed, dict) and "ipos" in parsed:
                return parsed["ipos"]
            return []
        except Exception as e:
            print(f"AI IPO extraction fallback: {e}")
            return []

    def get_ipo_tracker_data(self) -> Dict[str, List[Dict[str, Any]]]:
        """
        Returns structured active, upcoming, and closed/listed IPOs
        collected from official exchange sources and SEBI filings.
        """
        try:
            from ipo_service import ipo_pipeline
            return ipo_pipeline.get_structured_ipo_radar()
        except Exception as e:
            logger.error(f"Error fetching structured IPO radar: {e}")
            return {"ongoing": [], "upcoming": [], "closed": []}


news_service = FinancialNewsService()
