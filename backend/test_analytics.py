"""Portfolio analytics: XIRR maths, daily reconstruction, time-weighted return vs NIFTY, sector split.
Run in its OWN process: python -m unittest test_analytics"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, time, timedelta, timezone

if "models" in sys.modules:
    raise unittest.SkipTest("Run test_analytics in a separate process")

_TMP = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(_TMP, 'an.db')}".replace("\\", "/")
os.environ["DISABLE_NEWS_REFRESH"] = os.environ["DISABLE_ALERTS"] = os.environ["DISABLE_BROKER"] = "1"
os.environ["DISABLE_FUNDAMENTALS"] = "1"
os.environ.setdefault("SECRET_KEY", "test-secret")

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

import analytics  # noqa: E402
import main  # noqa: E402
import market_clock  # noqa: E402
from market_data import market_data  # noqa: E402
from models import (CashLedger, CompanyMetadata, Order, OrderCategory, OrderProduct, OrderStatus, OrderType,  # noqa: E402
                    Position, Trade, User, engine)

TODAY = market_clock.now_ist().date()
DAYS = [TODAY - timedelta(days=i) for i in range(14, -1, -1)]          # 15 calendar days, all treated as sessions


def _ts(d):
    return int(datetime.combine(d, time(0, 0), tzinfo=market_clock.IST).timestamp())


def fake_candles(symbol, interval="1d", period="1mo"):
    rows = []
    for i, d in enumerate(DAYS):
        close = 20000 * (1.002 ** i) if symbol == "NIFTY50" else (100.0 if i < 10 else 110.0)
        rows.append({"time": _ts(d), "open": close, "high": close, "low": close, "close": close})
    market_data._candle_cache[(market_data._normalize_symbol(symbol), interval, period)] = (1e18, rows)
    return rows


market_data.get_historical_candles = fake_candles
market_data._candle_cache = {}
market_data.get_live_quote = lambda s, *a, **k: {"symbol": s, "ltp": 110.0, "prev_close": 110.0}


def at(d, hh=10):
    return datetime.combine(d, time(hh, 0), tzinfo=market_clock.IST).astimezone(timezone.utc)


class XirrTest(unittest.TestCase):
    def test_one_year_ten_percent(self):
        t0 = datetime(2025, 1, 1, tzinfo=timezone.utc)
        self.assertAlmostEqual(analytics.xirr([(t0, -1000), (t0 + timedelta(days=365), 1100)]), 0.10, places=4)

    def test_with_mid_year_deposit(self):
        t0 = datetime(2025, 1, 1, tzinfo=timezone.utc)
        r = analytics.xirr([(t0, -1000), (t0 + timedelta(days=182), -1000), (t0 + timedelta(days=365), 2200)])
        npv = -1000 - 1000 / (1 + r) ** (182 / 365) + 2200 / (1 + r)
        self.assertAlmostEqual(npv, 0, places=3)
        self.assertGreater(r, 0.10)                     # the 2nd 1000 was invested only half a year

    def test_drawdown(self):
        self.assertAlmostEqual(analytics.max_drawdown([100, 120, 90, 130]), -0.25)


class ReconstructionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = TestClient(main.app)
        cls.c.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.c.__exit__(None, None, None)

    def _user(self, name, deposit=False):
        token = self.c.post("/api/auth/signup", json={"username": name, "password": "secret123"}).json()["user"]["token"]
        with Session(engine) as s:
            u = s.exec(select(User).where(User.username == name)).first()
            u.created_at = at(DAYS[1], 9)
            o = Order(symbol="XYZ", quantity=1000, price=100, order_type=OrderType.BUY, product_type=OrderProduct.CNC,
                      category=OrderCategory.MARKET, status=OrderStatus.COMPLETED, executed_price=100, user_id=u.id)
            s.add(o)
            s.commit()
            s.add(Trade(order_id=o.id, symbol="XYZ", order_type=OrderType.BUY, product_type=OrderProduct.CNC, quantity=1000,
                        price=100, turnover=100000, brokerage=0, stt=100, exchange_charges=0, sebi_charges=0, stamp_duty=0,
                        gst=0, total_charges=100, user_id=u.id, timestamp=at(DAYS[3]), account_cycle=1))
            s.add(Position(symbol="XYZ", product_type=OrderProduct.CNC, quantity=1000, avg_price=100, user_id=u.id))
            u.balance = 1_000_000 - 100_100
            if deposit:
                u.balance += 500_000
                u.starting_balance += 500_000
                s.add(CashLedger(user_id=u.id, kind="DEPOSIT", amount=500_000, balance_after=u.balance, created_at=at(DAYS[6])))
            if not s.exec(select(CompanyMetadata).where(CompanyMetadata.symbol == "XYZ")).first():
                s.add(CompanyMetadata(symbol="XYZ", company_name="XYZ Ltd", sector="Information Technology"))
            s.add(u)
            s.commit()
        return {"Authorization": "Bearer " + token}

    def test_twr_vs_nifty_and_exact_today(self):
        h = self._user("anlone")
        a = self.c.get("/api/portfolio/analytics", headers=h).json()
        self.assertEqual(a["value_now"], 1_000_000 - 100_100 + 110_000)
        self.assertAlmostEqual(a["reconstruction_drift"], 0, places=2)        # cash rebuilt back to the capital
        self.assertAlmostEqual(a["twr_pct"], (1_009_900 / 1_000_000 - 1) * 100, places=2)
        self.assertAlmostEqual(a["nifty_return_pct"], (1.002 ** 14 - 1) * 100, places=2)   # close before the start -> today
        self.assertEqual(a["sectors"][0]["sector"], "Information Technology")
        self.assertEqual(a["sectors"][0]["weight"], 100.0)
        self.assertGreater(a["xirr_pct"], 0)

    def test_deposit_does_not_count_as_return(self):
        h = self._user("andep", deposit=True)
        a = self.c.get("/api/portfolio/analytics", headers=h).json()
        self.assertEqual(a["capital_contributed"], 1_500_000)
        self.assertAlmostEqual(a["absolute_return"], 9_900, places=2)
        self.assertAlmostEqual(a["reconstruction_drift"], 0, places=2)
        # TWR: -100 (charges) before the deposit, then +10,000 on 1,399,900 after it
        expected = (999_900 / 1_000_000) * (1_509_900 / 1_499_900) - 1
        self.assertAlmostEqual(a["twr_pct"], expected * 100, places=2)

    def test_leaderboard_ranks_registered_traders(self):
        h = self._user("anlb")
        lb = self.c.get("/api/leaderboard", headers=h).json()
        me = lb["me"]
        self.assertIsNotNone(me)
        self.assertAlmostEqual(me["return_pct"], 0.99, places=2)          # 1,009,900 on 10 lakh
        self.assertEqual([r["rank"] for r in lb["top"]], list(range(1, len(lb["top"]) + 1)))
        g = self.c.post("/api/auth/guest", json={}).json()
        token = (g.get("user") or g).get("token")
        glb = self.c.get("/api/leaderboard", headers={"Authorization": "Bearer " + token}).json()
        self.assertIsNone(glb["me"])                                      # guests are never ranked


if __name__ == "__main__":
    unittest.main()
