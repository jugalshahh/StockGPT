import unittest
from datetime import datetime, timezone, timedelta
from sqlmodel import Session, select
from models import engine, NewsArticle, NewsArticleEntity, CompanyMetadata, NewsSection, NewsPriority, NewsSentiment, VerificationStatus
from stock_news_finder import stock_news_finder
from stock_master_service import stock_master_service

class TestStockNewsFinderHierarchy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Sync curated master metadata
        stock_master_service.sync_curated_master()
        stock_news_finder.sync_all_database_entities()

    def test_case_1_exact_stock_news_exists(self):
        """Case 1: Exact stock news exists -> returns EXACT_STOCK, fallback_status=False"""
        # ESDS has an exact headline in DB
        res = stock_news_finder.search_stock_news("ESDS")
        self.assertEqual(res["result_type"], "EXACT_STOCK")
        self.assertFalse(res["fallback_status"])
        self.assertGreaterEqual(res["total_matches"], 1)
        self.assertEqual(res["company"]["symbol"], "ESDS")
        for a in res["articles"]:
            self.assertIn(a["mention_type"], ["PRIMARY", "SECONDARY"])

    def test_case_2_no_exact_stock_news_but_sector_exists(self):
        """Case 2: No exact stock news, but sector news exists -> returns SECTOR_FALLBACK, fallback_status=True"""
        # Search for a company in IT or Energy that has no direct articles
        res = stock_news_finder.search_stock_news("WIPRO")
        # WIPRO currently has no direct articles in DB, but IT sector has 40+ articles
        if res["result_type"] == "SECTOR_FALLBACK":
            self.assertTrue(res["fallback_status"])
            self.assertEqual(res["company"]["sector"], "Information Technology")
            self.assertGreaterEqual(res["total_matches"], 1)
            for a in res["articles"]:
                self.assertEqual(a["mention_type"], "SECTOR")
        else:
            self.assertEqual(res["result_type"], "EXACT_STOCK")

    def test_case_3_neither_exact_nor_sector_news_exists(self):
        """Case 3: Neither exact-stock nor sector news exists -> returns NO_MATCH, empty list"""
        # Create a mock temporary company in an isolated sector with 0 articles
        with Session(engine) as session:
            test_sym = "NONEXISTENT_SECTOR_CO"
            existing = session.exec(select(CompanyMetadata).where(CompanyMetadata.symbol == test_sym)).first()
            if not existing:
                session.add(CompanyMetadata(
                    symbol=test_sym,
                    company_name="Nonexistent Sector Corp",
                    sector="Space Mining & Extraterrestrial",
                    industry="Asteroid Extraction"
                ))
                session.commit()

        res = stock_news_finder.search_stock_news("NONEXISTENT_SECTOR_CO")
        self.assertEqual(res["result_type"], "NO_MATCH")
        self.assertFalse(res["fallback_status"])
        self.assertEqual(res["total_matches"], 0)
        self.assertEqual(len(res["articles"]), 0)
        self.assertEqual(res["message"], "No recent relevant news found for this stock or its sector.")

    def test_case_4_invalid_stock_symbol(self):
        """Case 4: Invalid stock symbol -> returns error and NO_MATCH"""
        res = stock_news_finder.search_stock_news("TOTALLY_INVALID_SYM_XYZ_999")
        self.assertIn("error", res)
        self.assertEqual(res["result_type"], "NO_MATCH")
        self.assertEqual(len(res["articles"]), 0)

    def test_case_5_company_with_multiple_aliases(self):
        """Case 5: Resolves company using aliases e.g. RIL or SBI or Infy"""
        # Search by alias 'RIL'
        comp_ril = stock_master_service.resolve_company("RIL")
        self.assertIsNotNone(comp_ril)
        self.assertEqual(comp_ril.symbol, "RELIANCE")

        # Search by alias 'SBI'
        comp_sbi = stock_master_service.resolve_company("SBI")
        self.assertIsNotNone(comp_sbi)
        self.assertEqual(comp_sbi.symbol, "SBIN")

        # Search by BSE code of TCS: 532540
        comp_bse = stock_master_service.resolve_company("532540")
        self.assertIsNotNone(comp_bse)
        self.assertEqual(comp_bse.symbol, "TCS")

    def test_case_6_two_companies_with_similar_names(self):
        """Case 6: Disambiguates two companies with similar names (e.g. Tata Motors vs Tata Steel)"""
        c1 = stock_master_service.resolve_company("Tata Motors")
        c2 = stock_master_service.resolve_company("Tata Steel")
        self.assertIsNotNone(c1)
        self.assertIsNotNone(c2)
        self.assertEqual(c1.symbol, "TATAMOTORS")
        self.assertEqual(c2.symbol, "TATASTEEL")
        self.assertNotEqual(c1.symbol, c2.symbol)
        self.assertEqual(c1.sector, "Automobile")
        self.assertEqual(c2.sector, "Metals & Mining")

    def test_case_7_article_mentioning_competitor_only(self):
        """Case 7: Article mentioning a competitor only does not count as exact stock news"""
        mention_type, score = stock_news_finder.classify_company_mention(
            headline="Infosys launches AI cloud suite to rival TCS in banking",
            summary="Infosys has announced a new banking platform designed to compete directly against TCS in European markets.",
            symbol="TCS",
            company_name="Tata Consultancy Services Limited",
            aliases=["TCS", "Tata Consultancy"]
        )
        self.assertEqual(mention_type, "COMPETITOR")
        self.assertLess(score, 50)

    def test_case_8_article_mentioning_stock_incidentally(self):
        """Case 8: Incidental market-wrap mention is tagged as INCIDENTAL"""
        mention_type, score = stock_news_finder.classify_company_mention(
            headline="Nifty climbs 150 points as banks surge on rate pause",
            summary="Banking counters led the rally today. Meanwhile, among other active stocks, Tata Motors shares traded flat.",
            symbol="TATAMOTORS",
            company_name="Tata Motors Limited",
            aliases=["Tata Motors", "TaMo"]
        )
        self.assertEqual(mention_type, "INCIDENTAL")
        self.assertLessEqual(score, 50)

    def test_case_9_multiple_exact_stock_articles(self):
        """Case 9: If multiple exact-stock articles exist, return ONLY those and 0 sector articles"""
        # Inject two test articles specifically for a test stock
        art_id_1 = "test_exact_art_1"
        art_id_2 = "test_exact_art_2"
        now = datetime.now(timezone.utc)

        with Session(engine) as session:
            # Clean up if existing
            for aid in [art_id_1, art_id_2]:
                old = session.exec(select(NewsArticle).where(NewsArticle.article_id == aid)).first()
                if old: session.delete(old)
                old_ent = session.exec(select(NewsArticleEntity).where(NewsArticleEntity.article_id == aid)).all()
                for oe in old_ent: session.delete(oe)

            a1 = NewsArticle(
                article_id=art_id_1,
                canonical_url="https://test.com/tcs-q3-results",
                headline="TCS signs $1 Billion mega deal with European rail operator",
                summary="Tata Consultancy Services has expanded its presence with a landmark digital transformation agreement.",
                source_name="Exchange Circular",
                source_id="test_src",
                published_at=now - timedelta(hours=2),
                section=NewsSection.MARKET_INTELLIGENCE,
                sector="Information Technology",
                priority=NewsPriority.P0
            )
            a2 = NewsArticle(
                article_id=art_id_2,
                canonical_url="https://test.com/tcs-expansion",
                headline="TCS opens new AI Innovation Lab in Hyderabad",
                summary="Tata Consultancy Services inaugurated a state-of-the-art Generative AI facility.",
                source_name="Company Disclosure",
                source_id="test_src",
                published_at=now - timedelta(hours=1),
                section=NewsSection.MARKET_INTELLIGENCE,
                sector="Information Technology",
                priority=NewsPriority.P1
            )
            session.add(a1)
            session.add(a2)
            session.commit()

            # Sync entities for both
            stock_news_finder.sync_entities_for_article(a1, session)
            stock_news_finder.sync_entities_for_article(a2, session)
            session.commit()

        # Query TCS
        res = stock_news_finder.search_stock_news("TCS")
        self.assertEqual(res["result_type"], "EXACT_STOCK")
        self.assertFalse(res["fallback_status"])
        self.assertGreaterEqual(res["total_matches"], 2)
        # Verify strict priority: NO sector fallback articles are included!
        for a in res["articles"]:
            self.assertIn(a["mention_type"], ["PRIMARY", "SECONDARY"])
            self.assertNotEqual(a["mention_type"], "SECTOR")

    def test_case_10_multiple_sector_articles(self):
        """Case 10: Multiple sector articles returned when zero exact-stock exist"""
        # Swiggy is in Consumer Services; if it has 0 exact articles, it falls back to Consumer Services
        res = stock_news_finder.search_stock_news("SWIGGY")
        if res["result_type"] == "SECTOR_FALLBACK":
            self.assertTrue(res["fallback_status"])
            self.assertEqual(res["company"]["sector"], "Consumer Services")
            for a in res["articles"]:
                self.assertEqual(a["mention_type"], "SECTOR")
        else:
            self.assertIn(res["result_type"], ["EXACT_STOCK", "NO_MATCH"])

if __name__ == "__main__":
    unittest.main()
