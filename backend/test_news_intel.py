"""Accuracy regression tests for news classification (no network). Run: python -m unittest test_news_intel.py"""
import unittest

import news_intel as n


class NewsIntelTest(unittest.TestCase):
    def test_no_substring_false_positives(self):
        # "said", "rail", "award", "forward", "event", "toward" must not trigger AI / WAR / EV
        text = "Officials said the award event toward forward rail plans went ahead"
        self.assertNotEqual(n.classify_sector(text, []), "Information Technology")
        self.assertEqual(n.impact(text, False)[0], "MEDIUM")
        self.assertNotEqual(n.keyword_sector("Railway minister said"), "Information Technology")

    def test_sentiment_phrases(self):
        cases = {
            "Infosys Q2 net profit falls 4%, misses estimates": "BEARISH",
            "TCS signs $1 Billion mega deal with European rail operator": "BULLISH",
            "EU imposes anti-dumping duties on Indian steelmakers": "BEARISH",
            "Bajaj Finance shares hit 52-week high after strong quarter": "BULLISH",
            "Tata Motors loss widens as JLR volumes slump": "BEARISH",
            "Company announces board meeting date": "NEUTRAL",
            "Pricol sinks 20% after Street's thumbs down to auto electronics arm sale": "BEARISH",
            "Morgan Stanley sees Sensex at 95K, an upside of 16%": "BULLISH",
        }
        for text, expected in cases.items():
            self.assertEqual(n.sentiment(text)[0], expected, text)

    def test_sectors(self):
        self.assertEqual(n.classify_sector("EU imposes anti-dumping duties on Indian steelmakers", []), "Metals & Mining")
        self.assertEqual(n.classify_sector("Railway stocks rally after capex push", []), "Infrastructure & Capital Goods")
        self.assertEqual(n.classify_sector("Trade setup: Nifty eyes 25,400 amid AI trade", []), "Broad Market")
        self.assertEqual(n.classify_sector("Fed holds rates, crude slips", []), "Energy, Oil & Gas")
        self.assertEqual(n.classify_sector("FOMC minutes signal patience on inflation", []), "Geopolitics & Commodities")

    def test_entity_beats_keywords(self):
        ents = [{"symbol": "HDFCBANK", "mention_type": "PRIMARY", "sector": "Banking & Financials"}]
        self.assertEqual(n.classify_sector("HDFC Bank launches AI cloud platform", ents), "Banking & Financials")

    def test_impact_tiers(self):
        self.assertEqual(n.impact("RBI cuts repo rate by 25 bps", False)[0], "CRITICAL")
        self.assertEqual(n.impact("TCS signs $1 billion deal", False)[0], "HIGH")
        self.assertEqual(n.impact("Analyst meet scheduled", False)[0], "MEDIUM")

    def test_india_and_market_relevance(self):
        self.assertFalse(n.is_india_relevant("Berkshire boosts Delta stake to almost 10%"))
        self.assertTrue(n.is_india_relevant("Sensex ends higher as FPIs buy"))
        self.assertTrue(n.is_market_relevant("Shares of NSE surge to all-time high"))


if __name__ == "__main__":
    unittest.main()
