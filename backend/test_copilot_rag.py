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


class PeriodTest(unittest.TestCase):
    def setUp(self):
        from rag.periods import IST
        self.now = datetime(2026, 11, 17, 19, 30, tzinfo=IST)  # a Tuesday

    def p(self, text, future=False):
        from rag.periods import parse_period
        r = parse_period(text, now=self.now, future=future)
        return (r[0].strftime("%Y-%m-%d"), r[1].strftime("%Y-%m-%d"), r[2]) if r else None

    def test_periods(self):
        self.assertEqual(self.p("my trades today")[:2], ("2026-11-17", "2026-11-18"))
        self.assertEqual(self.p("yesterday")[:2], ("2026-11-16", "2026-11-17"))
        self.assertEqual(self.p("last week")[:2], ("2026-11-09", "2026-11-16"))
        self.assertEqual(self.p("this week")[:2], ("2026-11-16", "2026-11-18"))
        self.assertEqual(self.p("this week", future=True)[:2], ("2026-11-17", "2026-11-23"))
        self.assertEqual(self.p("trades summary for october")[:2], ("2026-10-01", "2026-11-01"))
        self.assertEqual(self.p("in december")[:2], ("2025-12-01", "2026-01-01"))  # past month assumed for trades
        self.assertEqual(self.p("last 7 days")[:2], ("2026-11-11", "2026-11-18"))
        self.assertEqual(self.p("since 1 Nov")[:2], ("2026-11-01", "2026-11-18"))
        self.assertEqual(self.p("between 2026-10-01 and 2026-10-15")[:2], ("2026-10-01", "2026-10-16"))
        self.assertEqual(self.p("from 05/11/2026 to 10/11/2026")[:2], ("2026-11-05", "2026-11-11"))
        self.assertEqual(self.p("lifetime")[2], "lifetime")
        self.assertIsNone(self.p("how is RELIANCE looking"))


class LivePlannerTest(unittest.TestCase):
    """Which live tools a question triggers (tools are stubbed: no network/DB)."""

    def setUp(self):
        import rag.live as live
        self.live = live
        self.saved = {n: getattr(live, n) for n in ("tool_quotes", "tool_snapshots", "tool_status", "tool_market",
                                                    "tool_movers", "tool_top_news", "tool_earnings", "tool_sizing")}
        stub = lambda kind: (lambda *a, **k: [Doc(kind=kind, title=kind, text=kind)])
        live.tool_quotes, live.tool_snapshots = stub("quote"), stub("snapshot")
        live.tool_status, live.tool_market, live.tool_movers = stub("status"), stub("market"), stub("movers")
        live.tool_top_news, live.tool_earnings, live.tool_sizing = stub("screener"), stub("earnings"), stub("calc")

    def tearDown(self):
        for n, f in self.saved.items():
            setattr(self.live, n, f)

    def tools(self, q, intents, explicit, active="RELIANCE"):
        docs, info = self.live.plan_and_fetch(q, {"intents": intents, "explicit_symbols": explicit}, None, None, active, "15m")
        return set(info["tools"]), info

    def test_other_symbol_price_on_any_chart(self):
        tools, info = self.tools("infy price ltp ?", ["chart"], ["INFY"])
        self.assertIn("quotes", tools)
        self.assertFalse(info["about_active"])

    def test_sections_of_the_site(self):
        self.assertIn("top_news", self.tools("top news", ["news"], [])[0])
        self.assertIn("earnings", self.tools("upcoming earnings this week", ["earnings"], [])[0])
        self.assertTrue({"market", "top_news"} <= self.tools("how's the market today?", ["news"], [])[0])
        self.assertIn("market", self.tools("which sector is doing best today", ["company"], [])[0])
        self.assertIn("movers", self.tools("top gainers in my watchlist", ["portfolio"], [])[0])
        self.assertIn("status", self.tools("is the market open?", ["chart"], [])[0])
        self.assertIn("sizing", self.tools("how many shares with 1% risk and stop at 2350", ["chart"], [])[0])
        self.assertTrue({"quotes", "snapshot"} <= self.tools("compare TCS and INFY", ["chart"], ["TCS", "INFY"])[0])

    def test_personal_questions_flag_login_when_logged_out(self):
        _, info = self.tools("give my trades summary for october", ["portfolio"], [])
        self.assertTrue(info["needs_login"])


class SizingTest(unittest.TestCase):
    def test_position_size_math(self):
        from rag.live import tool_sizing

        class U:
            balance = 1_000_000.0
        d = tool_sizing("how many shares with 1% risk, entry at 2400 and stop at 2350", None, U())[0]
        self.assertIn("buy 200 shares", d.text)  # 10,000 risk / 50 per share
        self.assertIn("₹2,475.00", d.text)       # 1.5R target


class VerifierTest(unittest.TestCase):
    def test_supported_and_unsupported_figures(self):
        from ai_service import verify_figures
        ev = "INFY LTP ₹1,130.00, change -15.10 (-1.32%) prev close ₹1,145.10 RSI 39.11"
        ok = verify_figures("INFY is at **₹1,130.00**, down -1.32% [1]. RSI 39.1. 3 steps at 14:34 in 2026.", ev)
        self.assertEqual(ok["unsupported"], [])
        self.assertGreaterEqual(ok["checked"], 3)
        bad = verify_figures("INFY is at ₹1,180.50, up 2.4%, target ₹1,250.", ev)
        self.assertEqual(len(bad["unsupported"]), 3)


class DeepToolsTest(unittest.TestCase):
    def test_candle_time_parsing(self):
        from rag.deep import _parse_tf, _parse_times
        self.assertEqual(_parse_times("open of the 1 minute candle at 2:34 pm"), [(14, 34)])
        self.assertEqual(_parse_times("at 2:34"), [(14, 34)])           # market-hours inference
        self.assertEqual(_parse_times("between 10 am and 11:30 am"), [(10, 0), (11, 30)])
        self.assertEqual(_parse_times("at 9:15 am"), [(9, 15)])
        self.assertEqual(_parse_tf("1 minute candle", "5m"), "1m")
        self.assertEqual(_parse_tf("15 min bar", "5m"), "15m")
        self.assertEqual(_parse_tf("hourly candle", "5m"), "1h")

    def test_round_trips_fifo_with_partial_exit(self):
        from datetime import datetime, timezone
        from rag.deep import round_trips

        class T:
            def __init__(self, i, side, qty, price, minute):
                self.id, self.symbol, self.order_type, self.quantity, self.price = i, "TCS", side, qty, price
                self.timestamp = datetime(2026, 11, 2, 10, minute, tzinfo=timezone.utc)
                self.total_charges, self.product_type = 0.0, "MIS"
        trips = round_trips([T(1, "BUY", 10, 100, 0), T(2, "BUY", 10, 110, 1), T(3, "SELL", 15, 120, 2)])
        closed = [t for t in trips if not t.get("open")]
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["qty"], 15)
        self.assertAlmostEqual(closed[0]["gross"], 10 * 20 + 5 * 10)        # FIFO: 10@100 then 5@110
        still_open = [t for t in trips if t.get("open")]
        self.assertEqual(still_open[0]["qty"], 5)


if __name__ == "__main__":
    unittest.main()
