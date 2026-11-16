import os
import re
import time
import hashlib
import logging
import threading
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional, Tuple
from rapidfuzz import fuzz
from sqlmodel import Session, select

from models import (
    engine,
    NewsSource,
    NewsArticle,
    NewsStoryCluster,
    NewsArticleEntity,
    NewsFetchLog,
    NewsPriority,
    NewsSentiment,
    NewsSection,
    VerificationStatus
)
from news_connectors import ALL_CONNECTORS, normalize_url, compute_headline_hash

logger = logging.getLogger("news_pipeline")
logger.setLevel(logging.INFO)

IST = timezone(timedelta(hours=5, minutes=30))

class UnifiedNewsIntelligencePipeline:
    """
    Core Ingestion, Deduplication, NLP/Priority Engine, and Query Service
    for Market Intelligence, Global Macro, and the Live News Feed.
    """

    SECTOR_RULES = {
        "Banking & Financials": ["BANK", "HDFC", "ICICI", "SBIN", "KOTAK", "AXIS", "RBI", "REPO", "NPA", "LOAN", "CREDIT", "NBFC", "BAJFINANCE"],
        "Information Technology": ["TCS", "INFOSYS", "INFY", "WIPRO", "HCLTECH", "TECHM", "AI", "SAAS", "SOFTWARE", "CLOUD", "GENAI", "CHIP", "SEMICONDUCTOR"],
        "Automobile": ["AUTO", "TATA MOTORS", "MARUTI", "MAHINDRA", "BAJAJ AUTO", "EICHER", "EV", "ELECTRIC VEHICLE"],
        "Energy, Oil & Gas": ["OIL", "GAS", "CRUDE", "RELIANCE", "ONGC", "BPCL", "IOC", "PETROL", "DIESEL", "OPEC", "REFINERY"],
        "Pharmaceuticals & Healthcare": ["PHARMA", "DRUG", "HEALTHCARE", "SUN PHARMA", "CIPLA", "DR REDDY", "FDA", "HOSPITAL", "APOLLO"],
        "Metals & Mining": ["STEEL", "TATA STEEL", "JSW STEEL", "HINDALCO", "COAL", "MINING", "COPPER", "ALUMINIUM"],
        "Geopolitics & Commodities": ["WAR", "CONFLICT", "ISRAEL", "IRAN", "UKRAINE", "RUSSIA", "MISSILE", "TARIFF", "TRADE", "GOLD", "SILVER", "FED", "INFLATION", "GDP"]
    }

    TICKER_MAP = {
        "RELIANCE": ("Reliance Industries Ltd", "Energy, Oil & Gas"),
        "TCS": ("Tata Consultancy Services Ltd", "Information Technology"),
        "INFY": ("Infosys Limited", "Information Technology"),
        "HDFCBANK": ("HDFC Bank Limited", "Banking & Financials"),
        "ICICIBANK": ("ICICI Bank Limited", "Banking & Financials"),
        "SBIN": ("State Bank of India", "Banking & Financials"),
        "BHARTIARTL": ("Bharti Airtel Limited", "Telecommunications"),
        "TATAMOTORS": ("Tata Motors Limited", "Automobile"),
        "ITC": ("ITC Limited", "FMCG"),
        "LT": ("Larsen & Toubro Limited", "Infrastructure & EPC"),
        "WIPRO": ("Wipro Limited", "Information Technology"),
        "HCLTECH": ("HCL Technologies Limited", "Information Technology"),
        "MARUTI": ("Maruti Suzuki India Limited", "Automobile"),
        "SUNPHARMA": ("Sun Pharmaceutical Industries Ltd", "Pharmaceuticals & Healthcare"),
        "TATASTEEL": ("Tata Steel Limited", "Metals & Mining"),
        "BAJFINANCE": ("Bajaj Finance Limited", "Banking & Financials")
    }

    def __init__(self):
        self._last_full_sync: Optional[datetime] = None
        self._sync_lock = threading.Lock()
        self._refresher_started = False

    def _ensure_data(self, session: Session, section: Optional[NewsSection] = None) -> None:
        """Syncs only when the table (or section) is empty. Uses .first() instead of loading every row."""
        q = select(NewsArticle.id)
        if section is not None:
            q = q.where(NewsArticle.section == section)
        if session.exec(q.limit(1)).first() is None:
            self.sync_all_sources()

    def start_background_refresh(self, interval_seconds: int = 600) -> None:
        """Warms the news DB right after startup and keeps it fresh, so user requests never block on ingestion."""
        if self._refresher_started:
            return
        self._refresher_started = True

        def _loop():
            while True:
                try:
                    self.sync_all_sources()
                except Exception as e:
                    logger.error(f"Background news refresh failed: {e}")
                time.sleep(interval_seconds)

        threading.Thread(target=_loop, name="news-refresher", daemon=True).start()

    def _infer_sector(self, text: str) -> str:
        upper = text.upper()
        for sector, keywords in self.SECTOR_RULES.items():
            if any(k in upper for k in keywords):
                return sector
        return "Broad Market"

    def _infer_sentiment_and_impact(self, text: str) -> Tuple[NewsSentiment, str, str]:
        upper = text.upper()
        bull_words = ["SURGE", "JUMP", "PROFIT", "BEAT", "RALLY", "HIGHER", "EXPANDS", "GAINS", "BULLISH", "DIVIDEND", "UPGRADE", "APPROVAL"]
        bear_words = ["FALL", "DROP", "CRASH", "LOSS", "DECLINE", "PROBE", "PENALTY", "INVESTIGATION", "DOWNGRADE", "WAR", "ESCALATION", "MISSILE", "SLUMPS"]

        b_score = sum(1 for w in bull_words if w in upper)
        s_score = sum(1 for w in bear_words if w in upper)

        if b_score > 0 and s_score > 0:
            sentiment = NewsSentiment.MIXED
        elif b_score > s_score:
            sentiment = NewsSentiment.BULLISH
        elif s_score > b_score:
            sentiment = NewsSentiment.BEARISH
        else:
            sentiment = NewsSentiment.NEUTRAL

        # Market Impact
        critical_words = ["RBI ANNOUNCES", "FED RATE", "INTEREST RATE", "REPO RATE", "WAR", "CRASH", "MERGER", "EARNINGS", "DISALLOWS"]
        high_words = ["SEBI", "QUARTERLY", "SANCTION", "EXPANSION", "DIVIDEND", "REVENUE"]

        if any(w in upper for w in critical_words):
            impact = "CRITICAL"
            duration = "Structural"
        elif any(w in upper for w in high_words):
            impact = "HIGH"
            duration = "Multi-Day"
        else:
            impact = "MEDIUM"
            duration = "Intraday"

        return sentiment, impact, duration

    def _calculate_priority_score(
        self,
        headline: str,
        summary: str,
        source_weight: int,
        is_official: bool,
        symbols_count: int,
        impact: str,
        pub_dt: datetime
    ) -> Tuple[int, NewsPriority, Dict[str, int]]:
        """
        100-Point Configurable Priority Scoring System:
        - Market Significance: 30 pts
        - Stock Relevance: 25 pts
        - Source Credibility: 20 pts
        - Potential Impact: 15 pts
        - Recency: 10 pts
        """
        # 1. Market Significance (30 pts)
        sig_pts = 15
        text_upper = f"{headline} {summary}".upper()
        if any(w in text_upper for w in ["RATE HIKE", "REPO RATE", "MONETARY POLICY", "SEBI", "RBI", "INFLATION", "WAR", "CRUDE OIL"]):
            sig_pts = 30
        elif any(w in text_upper for w in ["EARNINGS", "PROFIT", "REVENUE", "MERGER", "ACQUISITION"]):
            sig_pts = 24
        elif is_official:
            sig_pts = 26

        # 2. Stock Relevance (25 pts)
        rel_pts = 5
        if symbols_count >= 2:
            rel_pts = 25
        elif symbols_count == 1:
            rel_pts = 20
        elif any(b in text_upper for b in ["NIFTY", "SENSEX", "BANK NIFTY"]):
            rel_pts = 18

        # 3. Source Credibility (20 pts)
        cred_pts = min(source_weight, 20)

        # 4. Potential Impact (15 pts)
        if impact == "CRITICAL":
            imp_pts = 15
        elif impact == "HIGH":
            imp_pts = 12
        elif impact == "MEDIUM":
            imp_pts = 8
        else:
            imp_pts = 4

        # 5. Recency (10 pts)
        now_utc = datetime.now(timezone.utc)
        age_hours = (now_utc - pub_dt).total_seconds() / 3600.0
        if age_hours <= 2:
            rec_pts = 10
        elif age_hours <= 8:
            rec_pts = 8
        elif age_hours <= 24:
            rec_pts = 6
        elif age_hours <= 48:
            rec_pts = 3
        else:
            rec_pts = 1

        total_score = sig_pts + rel_pts + cred_pts + imp_pts + rec_pts

        if total_score >= 80:
            priority = NewsPriority.P0
        elif total_score >= 60:
            priority = NewsPriority.P1
        elif total_score >= 35:
            priority = NewsPriority.P2
        else:
            priority = NewsPriority.P3

        breakdown = {
            "market_significance": sig_pts,
            "stock_relevance": rel_pts,
            "source_credibility": cred_pts,
            "potential_impact": imp_pts,
            "recency": rec_pts
        }

        return total_score, priority, breakdown

    def _extract_stock_entities(self, text: str) -> List[Tuple[str, str, bool]]:
        """Finds matching NSE symbols and company names."""
        upper = text.upper()
        found = []
        seen = set()
        for sym, (name, _) in self.TICKER_MAP.items():
            if f" {sym} " in f" {upper} " or sym in upper.split() or name.upper() in upper:
                if sym not in seen:
                    is_primary = (len(found) == 0)
                    found.append((sym, name, is_primary))
                    seen.add(sym)
        return found

    def sync_all_sources(self) -> Dict[str, Any]:
        """Thread-safe entry point: concurrent callers wait for the in-flight sync instead of duplicating it."""
        if not self._sync_lock.acquire(blocking=False):
            # Another sync is running; wait for it to finish, then serve its results
            with self._sync_lock:
                return {"status": "SUCCESS", "message": "Joined in-flight sync"}
        try:
            return self._sync_all_sources_impl()
        finally:
            self._sync_lock.release()

    def _sync_all_sources_impl(self) -> Dict[str, Any]:
        """
        Runs independent connectors, normalizes, applies multi-tier deduplication,
        scores priority, creates story clusters, and saves to database.
        """
        start_time = time.time()
        total_found = 0
        total_new = 0

        with Session(engine) as session:
            # Query recent articles for fuzzy deduplication
            existing_recent = session.exec(
                select(NewsArticle).order_by(NewsArticle.published_at.desc()).limit(200)
            ).all()

            for connector in ALL_CONNECTORS:
                t0 = time.time()
                raw_items = connector.fetch_articles()
                dur_ms = int((time.time() - t0) * 1000)
                new_connector_count = 0

                for item in raw_items:
                    total_found += 1
                    headline = item["headline"].strip()
                    url = item["url"].strip()
                    summary = item["summary"].strip()
                    pub_dt = item["published_at"]
                    source_id = item["source_id"]
                    source_name = item["source_name"]
                    is_official = item["is_official"]
                    default_section = NewsSection(item["section"])

                    # Ensure strictly English text: translate if Hindi/Indic, otherwise discard non-English
                    from news_connectors import translate_to_english_if_needed
                    eng_head = translate_to_english_if_needed(headline)
                    if not eng_head:
                        continue  # Exclude non-English
                    headline = eng_head

                    eng_sum = translate_to_english_if_needed(summary) if summary else headline
                    if not eng_sum:
                        eng_sum = headline
                    summary = eng_sum

                    # Level 1 & 2: Hash Deduplication
                    art_id = compute_headline_hash(f"{headline}_{url}")
                    exists = session.exec(select(NewsArticle).where(NewsArticle.article_id == art_id)).first()
                    if exists:
                        continue

                    # Level 3: Canonical URL match
                    url_exists = session.exec(select(NewsArticle).where(NewsArticle.canonical_url == url)).first()
                    if url_exists:
                        continue

                    # Level 4: RapidFuzz headline similarity
                    is_dupe = False
                    matched_cluster_id = None
                    for prev in existing_recent:
                        ratio = fuzz.token_sort_ratio(headline.lower(), prev.headline.lower())
                        if ratio > 88:
                            # Too close to be distinct article: skip duplicate
                            is_dupe = True
                            break
                        elif ratio > 65:
                            # Related article: link to common story cluster!
                            matched_cluster_id = prev.story_cluster_id

                    if is_dupe:
                        continue

                    # Assign or create story cluster
                    if not matched_cluster_id:
                        matched_cluster_id = f"STORY_{datetime.now(timezone.utc).strftime('%Y%m%d')}_{art_id[:8]}"
                        new_cluster = NewsStoryCluster(
                            cluster_id=matched_cluster_id,
                            headline=headline,
                            summary=summary[:150]
                        )
                        session.add(new_cluster)

                    # Extract affected stocks & sector
                    combined_text = f"{headline} {summary}"
                    sector = self._infer_sector(combined_text)
                    entities = self._extract_stock_entities(combined_text)

                    # Determine Section
                    if default_section == NewsSection.GLOBAL_MACRO or sector == "Geopolitics & Commodities":
                        final_section = NewsSection.GLOBAL_MACRO
                    else:
                        final_section = NewsSection.MARKET_INTELLIGENCE

                    # Sentiment, Impact, Priority Score
                    sentiment, impact, duration = self._infer_sentiment_and_impact(combined_text)
                    tot_score, priority, breakdown = self._calculate_priority_score(
                        headline=headline,
                        summary=summary,
                        source_weight=connector.credibility_weight,
                        is_official=is_official,
                        symbols_count=len(entities),
                        impact=impact,
                        pub_dt=pub_dt
                    )

                    # Affected assets display
                    affected_assets_str = ", ".join([e[0] for e in entities])
                    if final_section == NewsSection.GLOBAL_MACRO and not affected_assets_str:
                        affected_assets_str = "NIFTY, Crude Oil, Gold, USD/INR"

                    new_article = NewsArticle(
                        article_id=art_id,
                        canonical_url=url,
                        headline=headline,
                        summary=summary,
                        source_name=source_name,
                        source_id=source_id,
                        published_at=pub_dt,
                        ingested_at=datetime.now(timezone.utc),
                        section=final_section,
                        story_cluster_id=matched_cluster_id,
                        sector=sector,
                        priority=priority,
                        priority_score=tot_score,
                        market_significance_pts=breakdown["market_significance"],
                        stock_relevance_pts=breakdown["stock_relevance"],
                        source_credibility_pts=breakdown["source_credibility"],
                        potential_impact_pts=breakdown["potential_impact"],
                        recency_pts=breakdown["recency"],
                        sentiment=sentiment,
                        market_impact=impact,
                        impact_duration=duration,
                        affected_assets=affected_assets_str,
                        verification_status=VerificationStatus.VERIFIED if is_official else VerificationStatus.SOURCED,
                        is_official_evidence=is_official
                    )
                    session.add(new_article)
                    total_new += 1
                    new_connector_count += 1
                    existing_recent.insert(0, new_article)

                    # Add article entities
                    for sym, comp_name, is_pri in entities:
                        session.add(NewsArticleEntity(
                            article_id=art_id,
                            symbol=sym,
                            company_name=comp_name,
                            is_primary=is_pri,
                            mention_type="PRIMARY" if is_pri else "SECONDARY",
                            relevance_score=90 if is_pri else 70
                        ))

                # Log fetch record
                session.add(NewsFetchLog(
                    source_id=connector.source_id,
                    status_code=connector.last_status_code or 200,
                    articles_found=len(raw_items),
                    new_articles_ingested=new_connector_count,
                    error_message=connector.last_error,
                    duration_ms=dur_ms
                ))

            session.commit()
            self._last_full_sync = datetime.now(timezone.utc)
            logger.info(f"Sync completed in {time.time()-start_time:.2f}s: {total_new} new articles added.")

        return {
            "status": "SUCCESS",
            "articles_scanned": total_found,
            "new_articles_ingested": total_new,
            "duration_seconds": round(time.time() - start_time, 2)
        }

    def get_market_intelligence(
        self,
        sector: Optional[str] = None,
        priority: Optional[str] = None,
        sentiment: Optional[str] = None,
        limit: int = 40
    ) -> List[Dict[str, Any]]:
        """Retrieves verified Indian Market Intelligence news with AI metadata."""
        with Session(engine) as session:
            self._ensure_data(session, NewsSection.MARKET_INTELLIGENCE)

            query = select(NewsArticle).where(NewsArticle.section == NewsSection.MARKET_INTELLIGENCE)
            if sector and sector != "ALL":
                query = query.where(NewsArticle.sector == sector)
            if priority and priority != "ALL":
                query = query.where(NewsArticle.priority == priority)
            if sentiment and sentiment != "ALL":
                query = query.where(NewsArticle.sentiment == sentiment)

            articles = session.exec(query.order_by(NewsArticle.priority_score.desc(), NewsArticle.published_at.desc()).limit(limit)).all()
            return [self._format_article_payload(a, session) for a in articles]

    def get_global_macro(self, limit: int = 35) -> List[Dict[str, Any]]:
        """Retrieves Global Macro, Geopolitics, Commodities, and Central Bank stories."""
        with Session(engine) as session:
            self._ensure_data(session, NewsSection.GLOBAL_MACRO)

            articles = session.exec(
                select(NewsArticle)
                .where(NewsArticle.section == NewsSection.GLOBAL_MACRO)
                .order_by(NewsArticle.priority_score.desc(), NewsArticle.published_at.desc())
                .limit(limit)
            ).all()

            return [self._format_article_payload(a, session) for a in articles]

    def get_live_news_feed(
        self,
        category: Optional[str] = None,
        source: Optional[str] = None,
        limit: int = 50,
        offset: int = 0
    ) -> List[Dict[str, Any]]:
        """
        Real-time continuous timeline of all discovered articles sorted strictly
        by original publication timestamp (newest first).
        """
        with Session(engine) as session:
            self._ensure_data(session)

            query = select(NewsArticle)
            if category and category != "ALL":
                query = query.where(NewsArticle.section == category)
            if source and source != "ALL":
                query = query.where(NewsArticle.source_name == source)

            articles = session.exec(
                query.order_by(NewsArticle.published_at.desc())
                .offset(offset)
                .limit(limit)
            ).all()

            return [self._format_article_payload(a, session) for a in articles]

    def _format_article_payload(self, a: NewsArticle, session: Session) -> Dict[str, Any]:
        """Formats comprehensive article payload for frontend consumption."""
        # Convert UTC to IST
        pub_ist = a.published_at.replace(tzinfo=timezone.utc).astimezone(IST)
        ing_ist = a.ingested_at.replace(tzinfo=timezone.utc).astimezone(IST)

        entities = session.exec(
            select(NewsArticleEntity).where(NewsArticleEntity.article_id == a.article_id)
        ).all()
        symbols = [e.symbol for e in entities]

        return {
            "id": a.article_id,
            "title": a.headline,
            "summary": a.summary,
            "link": a.canonical_url,
            "source": a.source_name,
            "source_id": a.source_id,
            "published_at": pub_ist.strftime("%d %b %Y, %I:%M %p IST"),
            "published_at_raw": a.published_at.isoformat(),
            "ingested_at": ing_ist.strftime("%I:%M %p IST"),
            "section": a.section.value,
            "sector": a.sector,
            "priority": a.priority.value,
            "priority_score": a.priority_score,
            "sentiment": a.sentiment.value,
            "impact": a.market_impact,
            "impact_duration": a.impact_duration,
            "affected_assets": a.affected_assets or "Equities",
            "symbols": symbols,
            "story_cluster_id": a.story_cluster_id,
            "verification_status": a.verification_status.value,
            "is_official": a.is_official_evidence,
            "score_breakdown": {
                "market_significance": a.market_significance_pts,
                "stock_relevance": a.stock_relevance_pts,
                "source_credibility": a.source_credibility_pts,
                "potential_impact": a.potential_impact_pts,
                "recency": a.recency_pts
            }
        }

    def get_admin_audit_metrics(self) -> Dict[str, Any]:
        """Telemetry and quality monitoring metrics for admin dashboard."""
        with Session(engine) as session:
            total_articles = len(session.exec(select(NewsArticle)).all())
            official_count = len(session.exec(select(NewsArticle).where(NewsArticle.is_official_evidence == True)).all())
            p0_count = len(session.exec(select(NewsArticle).where(NewsArticle.priority == NewsPriority.P0)).all())
            p1_count = len(session.exec(select(NewsArticle).where(NewsArticle.priority == NewsPriority.P1)).all())
            total_clusters = len(session.exec(select(NewsStoryCluster)).all())
            logs = session.exec(select(NewsFetchLog).order_by(NewsFetchLog.fetched_at.desc()).limit(10)).all()

        return {
            "status": "HEALTHY",
            "total_articles": total_articles,
            "official_evidence_articles": official_count,
            "story_clusters": total_clusters,
            "priority_breakdown": {
                "P0_Critical": p0_count,
                "P1_High": p1_count
            },
            "sources_configured": len(ALL_CONNECTORS),
            "recent_fetch_logs": [
                {
                    "source_id": l.source_id,
                    "status_code": l.status_code,
                    "found": l.articles_found,
                    "new": l.new_articles_ingested,
                    "duration_ms": l.duration_ms,
                    "error": l.error_message
                }
                for l in logs
            ],
            "last_synced_at": self._last_full_sync.isoformat() if self._last_full_sync else "Live on demand"
        }

# Global singleton
unified_news_pipeline = UnifiedNewsIntelligencePipeline()
