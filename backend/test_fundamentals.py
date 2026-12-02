"""Fundamentals parsing + screener filtering (offline). Run in its OWN process: python -m unittest test_fundamentals"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone

if "models" in sys.modules:
    raise unittest.SkipTest("Run test_fundamentals in a separate process")

_TMP = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(_TMP, 'fund.db')}".replace("\\", "/")
os.environ["DISABLE_NEWS_REFRESH"] = os.environ["DISABLE_ALERTS"] = os.environ["DISABLE_BROKER"] = "1"
os.environ["DISABLE_FUNDAMENTALS"] = "1"
os.environ.setdefault("SECRET_KEY", "test-secret")

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session  # noqa: E402

import fundamentals as fd  # noqa: E402
import main  # noqa: E402
from models import Fundamentals, create_db_and_tables, engine  # noqa: E402

INFO = {"longName": "Test Co", "currentPrice": 2400.0, "dividendRate": 48.0, "dividendYield": 1.99, "trailingPE": 16.7,
        "priceToBook": 7.2, "returnOnEquity": 0.456, "debtToEquity": 9.83, "marketCap": 8.6e12, "profitMargins": 0.19,
        "heldPercentInsiders": 0.718, "heldPercentInstitutions": 0.176, "fiftyTwoWeekHigh": 3000.0, "totalRevenue": 2.67e12}


class ParseTest(unittest.TestCase):
    def test_units(self):
        p = fd.parse_info(INFO)
        self.assertEqual(p["roe"], 45.6)                 # fraction -> percent
        self.assertEqual(p["debt_to_equity"], 0.1)       # Yahoo percent -> ratio
        self.assertEqual(p["dividend_yield"], 2.0)       # from rate / price, not the ambiguous yield field
        self.assertEqual(p["market_cap_cr"], 860000)     # rupees -> crore
        self.assertEqual(p["promoter_pct"], 71.8)

    def test_market_cap_fallback_when_yahoo_omits_it(self):
        info = {k: v for k, v in INFO.items() if k != "marketCap"}
        self.assertEqual(fd.parse_info({**info, "sharesOutstanding": 1e9, "currentPrice": 2000})["market_cap_cr"], 200000)
        self.assertEqual(fd.parse_info({**info, "trailingPE": 20, "netIncomeToCommon": 5e11})["market_cap_cr"], 1000000)
        self.assertEqual(fd.estimate_market_cap_cr({"pe": 18.4, "net_income_cr": 51608.0}), 949587.0)
        self.assertIsNone(fd.estimate_market_cap_cr({"pe": None, "net_income_cr": 51608.0}))

    def test_loss_maker_has_no_pe(self):
        self.assertIsNone(fd.parse_info({**INFO, "trailingPE": -12})["pe"])

    def test_cagr_and_roce(self):
        self.assertEqual(fd.cagr([100, 121]), 21.0)
        self.assertAlmostEqual(fd.cagr([100, 110, 121]), 10.0)
        self.assertIsNone(fd.cagr([-5, 10]))
        inc = [{"date": "2026-03-31", "operating_profit": 50.0}]
        bal = [{"date": "2026-03-31", "total_assets": 300.0, "current_liabilities": 100.0}]
        self.assertEqual(fd.compute_roce(inc, bal), 25.0)


class ScreenTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        create_db_and_tables()
        now = datetime.now(timezone.utc)
        rows = [("AAA", "IT", 20, 30, 0.1, 5000), ("BBB", "IT", 45, 12, 0.5, 90000), ("CCC", "Banks", 12, 15, None, 300000),
                ("DDD", "Banks", None, 8, 1.2, 1000)]
        with Session(engine) as s:
            for sym, sec, pe, roe, de, mc in rows:
                s.add(Fundamentals(symbol=sym, name=sym + " Ltd", sector=sec, in_universe=True, pe=pe, roe=roe,
                                   debt_to_equity=de, market_cap_cr=mc, price=100, high_52w=125, updated_at=now))
            s.add(Fundamentals(symbol="OUT", sector="IT", in_universe=False, pe=10, roe=40, market_cap_cr=10, updated_at=now))
            s.commit()
        cls.c = TestClient(main.app)

    def test_filters_exclude_missing_and_out_of_universe(self):
        r = fd.screen({"pe": {"max": 25}, "roe": {"min": 14}})
        self.assertEqual([x["symbol"] for x in r["results"]], ["CCC", "AAA"])   # sorted by market cap desc
        self.assertEqual(r["universe_count"], 4)

    def test_sector_sort_and_derived_field(self):
        r = fd.screen({}, sector="IT", sort="pe", order="asc")
        self.assertEqual([x["symbol"] for x in r["results"]], ["AAA", "BBB"])
        self.assertEqual(r["results"][0]["from_high_pct"], 20.0)
        self.assertEqual(fd.screen({}, sort="pe", order="desc")["results"][-1]["symbol"], "DDD")   # missing last

    def test_api(self):
        r = self.c.get("/api/screener", params={"filters": '{"roe": {"min": 20}}'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual([x["symbol"] for x in r.json()["results"]], ["AAA"])
        self.assertEqual(self.c.get("/api/screener", params={"filters": '{"bogus": {"min": 1}}'}).status_code, 400)
        self.assertEqual(self.c.get("/api/screener", params={"filters": "nope"}).status_code, 400)


class RefreshTest(unittest.TestCase):
    def tearDown(self):
        from sqlmodel import delete
        with Session(engine) as s:
            s.exec(delete(Fundamentals).where(Fundamentals.symbol.in_(["NEW1", "ZZZ", "GONE"])))
            s.commit()

    def test_universe_refresh_flags_and_fetches_stale_rows(self):
        create_db_and_tables()
        orig_u, orig_f, orig_d = fd.nifty500_symbols, fd.fetch_snapshot, fd.fetch_detail
        fd.fetch_detail = lambda sym: {"roce": 31.5, "annual": [], "quarterly": [], "balance": [], "cashflow": []}
        fd.nifty500_symbols = lambda: [{"symbol": "NEW1", "name": ""}, {"symbol": "ZZZ", "name": ""}]
        fd.fetch_snapshot = lambda sym: fd.parse_info(INFO)
        with Session(engine) as s:
            s.add(Fundamentals(symbol="ZZZ", in_universe=False, market_cap_cr=1))   # stale: never updated
            s.add(Fundamentals(symbol="GONE", in_universe=True, market_cap_cr=1))   # dropped from the index
            s.commit()
        try:
            prog = fd.refresher.refresh_universe(workers=2)
        finally:
            fd.nifty500_symbols, fd.fetch_snapshot, fd.fetch_detail = orig_u, orig_f, orig_d
        self.assertEqual(prog["failed"], 0)
        with Session(engine) as s:
            from sqlmodel import select
            new = s.exec(select(Fundamentals).where(Fundamentals.symbol == "NEW1")).first()
            self.assertTrue(new.in_universe)
            self.assertEqual(new.roe, 45.6)
            self.assertEqual(new.roce, 31.5)                                 # statements fetched in the daily refresh
            self.assertEqual(s.exec(select(Fundamentals).where(Fundamentals.symbol == "ZZZ")).first().roe, 45.6)
            self.assertFalse(s.exec(select(Fundamentals).where(Fundamentals.symbol == "GONE")).first().in_universe)


if __name__ == "__main__":
    unittest.main()
