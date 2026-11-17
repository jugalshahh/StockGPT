import logging
import re
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional, Tuple
from sqlmodel import Session, select, or_, and_

from models import (
    engine, NewsArticle, NewsArticleEntity, CompanyMetadata,
    NewsPriority, NewsSentiment, VerificationStatus
)
from stock_master_service import stock_master_service, CURATED_COMPANY_MASTER

logger = logging.getLogger("stock_news_finder")

IST = timezone(timedelta(hours=5, minutes=30))

class StockNewsFinder:
    """
    Implements Stock-Centric News Search with Strict Relevance Hierarchy:
    LEVEL 1: EXACT STOCK NEWS (Primary/Secondary entity matches only; no competitors or incidental)
    LEVEL 2: SECTOR-RELATED NEWS (Fallback only if zero exact-stock articles exist)
    LEVEL 3: NO MATCH ("No recent relevant news found for this stock or its sector.")
    """

    # Indicators of competitor mentions vs primary subject
    COMPETITOR_PATTERNS = [
        re.compile(r'\brival(?:s|ing|ed)?\b', re.IGNORECASE),
        re.compile(r'\bcompet(?:e|ing|itor|itors)\b', re.IGNORECASE),
        re.compile(r'\bchalleng(?:e|ing|ed)\b', re.IGNORECASE),
        re.compile(r'\bversus\b|\bvs\.?\b', re.IGNORECASE),
        re.compile(r'\bcompared to\b|\bas against\b', re.IGNORECASE),
        re.compile(r'\balternative to\b', re.IGNORECASE),
    ]

    # Indicators of incidental market-wrap mentions
    INCIDENTAL_PATTERNS = [
        re.compile(r'\bamong other gainers\b|\bamong other losers\b', re.IGNORECASE),
        re.compile(r'\bother active stocks\b|\bshares also fell\b|\bshares also rose\b', re.IGNORECASE),
        re.compile(r'\balong with\b|\bin tandem with\b', re.IGNORECASE),
    ]

    def __init__(self):
        pass

    def classify_company_mention(
        self,
        headline: str,
        summary: str,
        symbol: str,
        company_name: str,
        aliases: List[str]
    ) -> Tuple[str, int]:
        """
        Classifies mention type and assigns a relevance score (0-100).
        Types:
        - PRIMARY: Central topic of headline or main focus of the article.
        - SECONDARY: Direct core participant in the action (M&A target, partnership, regulatory action).
        - COMPETITOR: Mentioned purely as a rival or comparison.
        - INCIDENTAL: Passing mention in a list or market round-up.
        """
        combined = f"{headline}. {summary}".strip()
        headline_upper = headline.upper()
        summary_upper = summary.upper()

        terms = [symbol]
        if company_name and len(company_name) > 3:
            terms.append(company_name)
            # Shortened name (e.g. "Tata Consultancy Services" -> "Tata Consultancy")
            short_name = re.sub(r'\s+(Limited|Ltd\.?|Corp\.?|Corporation)\b', '', company_name, flags=re.IGNORECASE)
            if len(short_name) > 3:
                terms.append(short_name)
        for a in aliases:
            if len(a) >= 2:
                terms.append(a)

        # Check if company occurs in headline
        headline_match = False
        for t in terms:
            # Word boundary regex to prevent substring false positives (e.g. "ITC" in "SWITCH")
            pattern = re.compile(rf'\b{re.escape(t)}\b', re.IGNORECASE)
            if pattern.search(headline):
                headline_match = True
                break

        # Check if competitor context applies
        is_competitor = False
        for comp_pat in self.COMPETITOR_PATTERNS:
            if comp_pat.search(headline) or comp_pat.search(summary):
                # Check proximity of competitor word to our company name
                for t in terms:
                    prox_pattern = re.compile(rf'(?:{comp_pat.pattern}).{{1,50}}\b{re.escape(t)}\b|\b{re.escape(t)}\b.{{1,50}}(?:{comp_pat.pattern})', re.IGNORECASE)
                    if prox_pattern.search(combined):
                        is_competitor = True
                        break

        # Check if incidental list context applies
        is_incidental = False
        for inc_pat in self.INCIDENTAL_PATTERNS:
            if inc_pat.search(summary):
                is_incidental = True
                break

        # Count occurrences in body
        occurrence_count = 0
        for t in terms:
            pattern = re.compile(rf'\b{re.escape(t)}\b', re.IGNORECASE)
            occurrence_count += len(pattern.findall(combined))

        if is_competitor:
            return "COMPETITOR", 35

        if headline_match:
            # If in headline and multiple body occurrences -> PRIMARY
            score = 95 if occurrence_count >= 2 else 90
            return "PRIMARY", score

        if occurrence_count >= 3 and not is_incidental:
            return "PRIMARY", 85

        if occurrence_count >= 1 and not is_incidental:
            return "SECONDARY", 70

        if is_incidental or occurrence_count == 1:
            return "INCIDENTAL", 40

        return "INCIDENTAL", 20

    def _build_company_matchers(self, session: Session) -> List[Tuple[CompanyMetadata, re.Pattern, List[str]]]:
        """Pre-compiles word-boundary regex patterns for all companies for fast matching."""
        companies = session.exec(select(CompanyMetadata)).all()
        matchers = []
        for c in companies:
            terms = set()
            if len(c.symbol) >= 2:
                terms.add(re.escape(c.symbol))
            if c.bse_code:
                terms.add(re.escape(c.bse_code))
            if c.company_name and len(c.company_name) > 3:
                short = re.sub(r'\s+(Limited|Ltd\.?|Corp\.?|Corporation)\b', '', c.company_name, flags=re.IGNORECASE).strip()
                if len(short) > 3:
                    terms.add(re.escape(short))
            if c.aliases:
                for a in c.aliases.split(","):
                    a_clean = a.strip()
                    if len(a_clean) >= 2:
                        terms.add(re.escape(a_clean))

            if not terms:
                continue

            pattern = re.compile(rf'\b(?:{"|".join(terms)})\b', re.IGNORECASE)
            aliases_list = [a.strip() for a in (c.aliases or "").split(",") if a.strip()]
            matchers.append((c, pattern, aliases_list))
        return matchers

    def _build_matcher_for_single_company(self, c: CompanyMetadata) -> Tuple[re.Pattern, List[str]]:
        """Pre-compiles word-boundary regex pattern for a single company."""
        terms = set()
        if len(c.symbol) >= 2:
            terms.add(re.escape(c.symbol))
        if c.bse_code:
            terms.add(re.escape(c.bse_code))
        if c.company_name and len(c.company_name) > 3:
            short = re.sub(r'\s+(Limited|Ltd\.?|Corp\.?|Corporation)\b', '', c.company_name, flags=re.IGNORECASE).strip()
            if len(short) > 3:
                terms.add(re.escape(short))
        if c.aliases:
            for a in c.aliases.split(","):
                a_clean = a.strip()
                if len(a_clean) >= 2:
                    terms.add(re.escape(a_clean))

        if not terms:
            terms.add(re.escape(c.symbol))

        pattern = re.compile(rf'\b(?:{"|".join(terms)})\b', re.IGNORECASE)
        aliases_list = [a.strip() for a in (c.aliases or "").split(",") if a.strip()]
        return pattern, aliases_list

    def sync_entities_for_article(
        self,
        article: NewsArticle,
        session: Session,
        matchers: Optional[List[Tuple[CompanyMetadata, re.Pattern, List[str]]]] = None
    ) -> List[NewsArticleEntity]:
        """
        Scans an article and associates verified NewsArticleEntity records.
        """
        combined = f"{article.headline}. {article.summary}"

        # Delete existing entities for this article to re-sync
        existing = session.exec(
            select(NewsArticleEntity).where(NewsArticleEntity.article_id == article.article_id)
        ).all()
        for e in existing:
            session.delete(e)

        if matchers is None:
            matchers = self._build_company_matchers(session)

        added_entities = []
        seen_symbols = set()

        for c, pattern, aliases_list in matchers:
            if c.symbol in seen_symbols:
                continue

            if pattern.search(article.headline) or pattern.search(article.summary):
                mention_type, score = self.classify_company_mention(
                    headline=article.headline,
                    summary=article.summary,
                    symbol=c.symbol,
                    company_name=c.company_name,
                    aliases=aliases_list
                )

                is_primary = (mention_type == "PRIMARY")
                ent = NewsArticleEntity(
                    article_id=article.article_id,
                    symbol=c.symbol,
                    bse_code=c.bse_code,
                    company_name=c.company_name,
                    is_primary=is_primary,
                    mention_type=mention_type,
                    relevance_score=score
                )
                session.add(ent)
                added_entities.append(ent)
                seen_symbols.add(c.symbol)

        return added_entities

    def sync_all_database_entities(self) -> int:
        """
        Runs full entity extraction and classification across all stored news articles in the DB.
        """
        stock_master_service.sync_curated_master()
        with Session(engine) as session:
            articles = session.exec(select(NewsArticle)).all()
            matchers = self._build_company_matchers(session)
            total_tagged = 0
            for a in articles:
                ents = self.sync_entities_for_article(a, session, matchers=matchers)
                total_tagged += len(ents)
            session.commit()
            logger.info(f"Synchronized {total_tagged} entity mentions across {len(articles)} articles.")
            return total_tagged

    def search_stock_news(
        self,
        symbol_or_query: str,
        page: int = 1,
        limit: int = 20,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        priority: Optional[str] = None,
        sentiment: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Executes strict hierarchical stock news retrieval.
        LEVEL 1: Exact company news (PRIMARY or SECONDARY only).
        LEVEL 2: Sector fallback (Only if LEVEL 1 yields 0 exact articles).
        LEVEL 3: No match.
        """
        # Ensure company master data is ready
        stock_master_service.sync_curated_master()

        # Step 1: Resolve Company
        company = stock_master_service.resolve_company(symbol_or_query)
        if not company:
            return {
                "error": f"Stock symbol, BSE code, or company '{symbol_or_query}' not found in master database.",
                "company": None,
                "result_type": "NO_MATCH",
                "fallback_status": False,
                "total_matches": 0,
                "articles": []
            }

        company_dict = {
            "symbol": company.symbol,
            "company_name": company.company_name,
            "bse_code": company.bse_code,
            "isin": company.isin,
            "sector": company.sector,
            "industry": company.industry,
            "aliases": [a.strip() for a in (company.aliases or "").split(",") if a.strip()]
        }

        # Validate sector per requirement: If sector mapping is missing, return a clear mapping error
        if not company.sector or company.sector.strip() == "" or company.sector == "Unknown":
            return {
                "error": f"Sector mapping is missing for company {company.symbol} ({company.company_name}).",
                "company": company_dict,
                "result_type": "MAPPING_ERROR",
                "fallback_status": False,
                "total_matches": 0,
                "articles": []
            }

        # Step 2: LEVEL 1 - EXACT STOCK NEWS
        with Session(engine) as session:
            # Query exact entities with mention_type PRIMARY or SECONDARY
            exact_query = (
                select(NewsArticle, NewsArticleEntity)
                .join(NewsArticleEntity, NewsArticle.article_id == NewsArticleEntity.article_id)
                .where(
                    or_(
                        NewsArticleEntity.symbol == company.symbol,
                        and_(NewsArticleEntity.bse_code != None, NewsArticleEntity.bse_code == company.bse_code)
                    ),
                    NewsArticleEntity.mention_type.in_(["PRIMARY", "SECONDARY"])
                )
            )
            exact_query = self._apply_filters(exact_query, from_date, to_date, priority, sentiment)
            exact_query = exact_query.order_by(NewsArticle.published_at.desc())
            exact_pairs = session.exec(exact_query).all()

            # If no entity records found, perform an instant targeted scan of articles for THIS specific company
            if not exact_pairs:
                pattern, aliases_list = self._build_matcher_for_single_company(company)
                articles = session.exec(select(NewsArticle)).all()
                for art in articles:
                    if pattern.search(art.headline) or pattern.search(art.summary):
                        mention_type, score = self.classify_company_mention(
                            headline=art.headline,
                            summary=art.summary,
                            symbol=company.symbol,
                            company_name=company.company_name,
                            aliases=aliases_list
                        )
                        is_primary = (mention_type == "PRIMARY")
                        ent = NewsArticleEntity(
                            article_id=art.article_id,
                            symbol=company.symbol,
                            bse_code=company.bse_code,
                            company_name=company.company_name,
                            is_primary=is_primary,
                            mention_type=mention_type,
                            relevance_score=score
                        )
                        session.add(ent)
                session.commit()

                # Re-query exact pairs for this company
                exact_pairs = session.exec(exact_query).all()

            if exact_pairs:
                # Deduplicate by article_id
                seen_articles = set()
                exact_articles = []
                for art, ent in exact_pairs:
                    if art.article_id not in seen_articles:
                        seen_articles.add(art.article_id)
                        payload = self._format_article(art, ent.mention_type, ent.relevance_score, session)
                        exact_articles.append(payload)

                total_count = len(exact_articles)
                offset = max(0, (page - 1) * limit)
                paged_articles = exact_articles[offset: offset + limit]

                return {
                    "company": company_dict,
                    "result_type": "EXACT_STOCK",
                    "fallback_status": False,
                    "message": f"Found {total_count} exact company articles for {company.symbol}.",
                    "total_matches": total_count,
                    "page": page,
                    "limit": limit,
                    "articles": paged_articles
                }

            # Step 3: LEVEL 2 - SECTOR-RELATED NEWS (Fallback)
            # Only reached if EXACT STOCK articles count is 0
            from news_intel import normalise_sector
            sector_name = normalise_sector(company.sector)
            sector_query = select(NewsArticle).where(NewsArticle.sector == sector_name)
            sector_query = self._apply_filters(sector_query, from_date, to_date, priority, sentiment)
            sector_query = sector_query.order_by(NewsArticle.published_at.desc())

            sector_records = session.exec(sector_query).all()

            if sector_records:
                sector_articles = []
                for art in sector_records:
                    payload = self._format_article(art, "SECTOR", 75, session)
                    sector_articles.append(payload)

                total_sector = len(sector_articles)
                offset = max(0, (page - 1) * limit)
                paged_sector = sector_articles[offset: offset + limit]

                return {
                    "company": company_dict,
                    "result_type": "SECTOR_FALLBACK",
                    "fallback_status": True,
                    "message": f"No direct company-specific news found. Displaying {total_sector} sector developments for {sector_name}.",
                    "total_matches": total_sector,
                    "page": page,
                    "limit": limit,
                    "articles": paged_sector
                }

            # Step 4: LEVEL 3 - NO MATCH
            return {
                "company": company_dict,
                "result_type": "NO_MATCH",
                "fallback_status": False,
                "message": "No recent relevant news found for this stock or its sector.",
                "total_matches": 0,
                "page": page,
                "limit": limit,
                "articles": []
            }

    def _apply_filters(self, query, from_date, to_date, priority, sentiment):
        """Applies date, priority, and sentiment filters to SQLModel query."""
        if from_date:
            try:
                dt_from = datetime.strptime(from_date, "%Y-%m-%d")
                query = query.where(NewsArticle.published_at >= dt_from)
            except ValueError:
                pass

        if to_date:
            try:
                dt_to = datetime.strptime(to_date, "%Y-%m-%d") + timedelta(days=1)
                query = query.where(NewsArticle.published_at < dt_to)
            except ValueError:
                pass

        if priority and priority != "ALL":
            try:
                p_enum = NewsPriority(priority)
                query = query.where(NewsArticle.priority == p_enum)
            except Exception:
                pass

        if sentiment and sentiment != "ALL":
            try:
                s_enum = NewsSentiment(sentiment)
                query = query.where(NewsArticle.sentiment == s_enum)
            except Exception:
                pass

        return query

    def _format_article(self, a: NewsArticle, mention_type: str, relevance_score: int, session: Session) -> Dict[str, Any]:
        """Formats comprehensive article payload with mention_type and relevance_score."""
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
            "section": a.section.value if hasattr(a.section, 'value') else a.section,
            "sector": a.sector,
            "priority": a.priority.value if hasattr(a.priority, 'value') else a.priority,
            "priority_score": a.priority_score,
            "sentiment": a.sentiment.value if hasattr(a.sentiment, 'value') else a.sentiment,
            "impact": a.market_impact,
            "impact_duration": a.impact_duration,
            "verification_status": a.verification_status.value if hasattr(a.verification_status, 'value') else a.verification_status,
            "is_official": a.is_official_evidence,
            "mention_type": mention_type,
            "relevance_score": relevance_score,
            "symbols": symbols
        }

stock_news_finder = StockNewsFinder()
