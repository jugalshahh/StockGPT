"""
Tests for Indian index support and the Copilot's local RAG (routing, BM25 search, retrieval ordering).
Pure in-memory: no network, no database writes.
    python -m unittest test_copilot_rag
"""
import time
import unittest
from datetime import datetime, timedelta, timezone

from indices import INDICES, is_index, resolve_index, search_indices, yahoo_ticker
from rag.bm25 import BM25Index, expand_query, tokenize
from rag.retriever import Corpus, Doc, LocalRAG, route


class IndicesTest(unittest.TestCase):
    def test_aliases_resolve(self):
        for text, sym in [("NIFTY 50", "NIFTY50"), ("nifty", "NIFTY50"), ("^NSEI", "NIFTY50"), ("Bank Nifty", "BANKNIFTY"),
                          ("sensex", "SENSEX"), ("fin nifty", "FINNIFTY"), ("India VIX", "INDIAVIX"), ("nifty it", "NIFTYIT")]:
            self.assertEqual(resolve_index(text), sym, text)
        self.assertIsNone(resolve_index("RELIANCE"))
        self.assertFalse(is_index("TCS"))

    def test_yahoo_tickers(self):
        self.assertEqual(yahoo_ticker("NIFTY50"), "^NSEI")
        self.assertEqual(yahoo_ticker("bank nifty"), "^NSEBANK")
        self.assertEqual(yahoo_ticker("RELIANCE"), "RELIANCE.NS")

    def test_search_ranks_headline_index_first(self):
        self.assertEqual(search_indices("nifty")[0]["symbol"], "NIFTY50")
        self.assertEqual(search_indices("nifty 50")[0]["symbol"], "NIFTY50")
        self.assertTrue(all(r["tradable"] is False and r["type"] == "INDEX" for r in search_indices("nifty")))
        self.assertGreaterEqual(len(INDICES), 30)


class RoutingTest(unittest.TestCase):
    CASES = [
        ("why is reliance falling today?", {"news"}, {"portfolio"}),
        ("latest RBI news", {"news"}, set()),
        ("what mistakes do I repeat in my trades?", {"journal", "portfolio"}, set()),
        ("how do I trade nifty 50?", {"help"}, {"portfolio"}),
        ("what is VWAP", {"concept"}, {"chart"}),
        ("what is my win rate", {"portfolio"}, {"concept"}),
        ("where is support?", {"chart"}, {"help", "concept"}),
        ("is this a good spot to buy?", {"chart"}, {"news"}),
        ("when are TCS results", {"earnings"}, set()),
        ("how do I upload a python strategy", {"help"}, {"portfolio"}),
        ("what is happening with HDFC Bank", {"news"}, {"concept"}),
        ("how am I doing", {"portfolio"}, set()),
    ]

    def test_routes(self):
        for q, must, must_not in self.CASES:
            got = route(q)
            self.assertTrue(must <= got, f"{q!r}: expected {must} in {got}")
            self.assertFalse(must_not & got, f"{q!r}: {must_not & got} should not be in {got}")


class BM25Test(unittest.TestCase):
    def test_ranking_and_stemming(self):
        docs = ["HDFC Bank quarterly earnings beat estimates", "Crude oil prices fall on supply glut",
                "RBI keeps repo rate unchanged", "Infosys wins large deal"]
        idx = BM25Index().build(tokenize(d) for d in docs)
        top = idx.search(expand_query(tokenize("hdfc bank results")), k=2)
        self.assertEqual(top[0][0], 0)  # "results" expands to earnings
        self.assertEqual(idx.search(expand_query(tokenize("repo rate")), k=1)[0][0], 2)
        self.assertEqual(idx.search(expand_query(tokenize("oil falling")), k=1)[0][0], 1)  # falling ~ fall

    def test_filler_words_do_not_drive_matches(self):
        terms = dict(expand_query(tokenize("latest news on RBI")))
        self.assertIn("rbi", terms)
        self.assertNotIn("latest", terms)


class RetrieverTest(unittest.TestCase):
    def setUp(self):
        now = datetime.now(timezone.utc)
        rag = LocalRAG()
        rag.knowledge = Corpus([
            Doc(kind="help", title="Indices can't be traded", text="NIFTY 50 and SENSEX are view-only, BUY/SELL disabled."),
            Doc(kind="concept", title="VWAP (Volume Weighted Average Price)", text="VWAP is the volume weighted average price."),
            Doc(kind="help", title="Trading journal", text="Every trade has a journal button: setup, emotion, mistakes, lessons."),
        ], 3)
        rag.news = Corpus([
            Doc(kind="news", title="Old HDFC Bank story", text="HDFC Bank older update", date=now - timedelta(days=20),
                symbols=("HDFCBANK",), meta={"priority": 50}),
            Doc(kind="news", title="HDFC Bank hits record high", text="HDFC Bank shares rally", date=now - timedelta(hours=3),
                symbols=("HDFCBANK",), meta={"priority": 70}),
            Doc(kind="news", title="RBI keeps repo rate unchanged", text="Reserve Bank monetary policy",
                date=now - timedelta(hours=5), meta={"priority": 80}),
            Doc(kind="news", title="Crude oil falls", text="Oil prices slide", date=now - timedelta(hours=1), meta={"priority": 40}),
        ], 2)
        rag.companies = Corpus([Doc(kind="company", title="HDFCBANK - HDFC Bank Limited", text="HDFC Bank, sector Banking",
                                    symbols=("HDFCBANK",))], 2)
        rag.earnings = Corpus([], 1)
        rag._company_names = {"HDFCBANK": "HDFC Bank Limited", "TCS": "Tata Consultancy Services Limited"}
        rag._built_at = time.time()
        self.rag = rag

    def test_named_company_news_freshest_first(self):
        r = self.rag.retrieve("what is happening with HDFC Bank?", active_symbol="TCS")
        self.assertIn("HDFCBANK", r["symbols"])
        news = [d.title for d in r["docs"] if d.kind == "news"]
        self.assertEqual(news[0], "HDFC Bank hits record high")
        self.assertNotIn("Crude oil falls", news)

    def test_generic_news_does_not_leak_active_symbol(self):
        r = self.rag.retrieve("latest RBI news", active_symbol="HDFCBANK")
        self.assertEqual(r["docs"][0].title, "RBI keeps repo rate unchanged")
        self.assertNotIn("HDFCBANK", r["symbols"])

    def test_help_question_uses_knowledge_and_sources_are_numbered(self):
        r = self.rag.retrieve("can I buy nifty 50?", active_symbol="NIFTY50")
        self.assertEqual(r["docs"][0].title, "Indices can't be traded")
        self.assertEqual([s["n"] for s in r["sources"]], list(range(1, len(r["sources"]) + 1)))
        self.assertIn("[1]", r["context"])

    def test_pure_chart_question_adds_no_knowledge_noise(self):
        r = self.rag.retrieve("is this a good spot to buy?", active_symbol="TCS")
        self.assertEqual(r["intents"], ["chart"])
        self.assertFalse([d for d in r["docs"] if d.kind in ("help", "concept", "news")])


if __name__ == "__main__":
    unittest.main()
