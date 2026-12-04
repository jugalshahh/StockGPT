"""
Broker-accurate order handling: limit/SL/SL-M/GTT/AMO matching, modify, MIS cut-off + auto square-off,
day-order expiry, holdings T+1 and DP charges, blocked margin.
Run in its OWN process (throwaway SQLite DB, controllable clock and prices):
    python -m unittest test_broker
"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

if "models" in sys.modules:
    raise unittest.SkipTest("Run test_broker in a separate process")

_TMP = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(_TMP, 'broker.db')}".replace("\\", "/")
os.environ["DISABLE_NEWS_REFRESH"] = os.environ["DISABLE_ALERTS"] = os.environ["DISABLE_BROKER"] = "1"
os.environ.setdefault("SECRET_KEY", "test-secret")

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

import main  # noqa: E402
import market_clock  # noqa: E402
from engine import PaperTradingEngine  # noqa: E402
from market_data import market_data  # noqa: E402
from models import Order, OrderStatus, Position, Trade, engine  # noqa: E402

PRICES = {"RELIANCE": 1000.0, "TCS": 3000.0}
CLOCK = {"open": True, "cutoff": False}
market_data.get_live_quote = lambda sym, *a, **k: {"symbol": sym, "ltp": PRICES.get(sym, 500.0), "open": PRICES.get(sym, 500.0) - 5,
                                                   "prev_close": PRICES.get(sym, 500.0) - 10, "change": 0, "change_percent": 0}
market_data.is_valid_nse_symbol = lambda s: True
market_clock.is_market_open = lambda *a, **k: CLOCK["open"]
market_clock.after_mis_cutoff = lambda *a, **k: CLOCK["cutoff"]
quote = lambda s: market_data.get_live_quote(s)
ENG = PaperTradingEngine()


class BrokerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = TestClient(main.app)
        cls.c.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.c.__exit__(None, None, None)

    def setUp(self):
        CLOCK.update(open=True, cutoff=False)
        PRICES.update(RELIANCE=1000.0, TCS=3000.0)
        name = f"u{self._testMethodName[-20:]}"
        self.h = {"Authorization": "Bearer " + self.c.post("/api/auth/signup", json={"username": name, "password": "secret123"}).json()["user"]["token"]}

    def order(self, **kw):
        body = {"symbol": "RELIANCE", "quantity": 10, "order_type": "BUY", "product_type": "CNC", "category": "MARKET", **kw}
        return self.c.post("/api/orders", headers=self.h, json=body)

    def tick(self, sym, px):
        PRICES[sym] = px
        with Session(engine, expire_on_commit=False) as s:
            for o in s.exec(select(Order).where(Order.status == OrderStatus.PENDING, Order.variety != "AMO")).all():
                ENG.process_order(s, o, PRICES.get(o.symbol, 500.0))

    def status(self, oid):
        with Session(engine) as s:
            o = s.get(Order, oid)
            return o.status.value, o.executed_price, o.category.value

    def test_limit_waits_then_fills_at_market_or_better(self):
        r = self.order(category="LIMIT", price=990)
        self.assertEqual(r.status_code, 200, r.text)
        oid = r.json()["order"]["id"]
        self.assertEqual(self.status(oid)[0], "PENDING")          # 990 limit while market is 1000: must wait
        self.assertIn("Limit order open", r.json()["message"])
        self.tick("RELIANCE", 995)
        self.assertEqual(self.status(oid)[0], "PENDING")
        self.tick("RELIANCE", 985)
        st, px, _ = self.status(oid)
        self.assertEqual((st, px), ("COMPLETED", 985.0))           # filled at the better market price
        r = self.order(category="LIMIT", price=1100)              # marketable limit fills immediately at market
        self.assertEqual(r.json()["order"]["status"], "COMPLETED")
        self.assertEqual(r.json()["order"]["executed_price"], 985.0)

    def test_sl_and_sl_m(self):
        self.order(quantity=20)
        bad = self.order(order_type="SELL", category="SL", trigger_price=1010, price=1005)
        self.assertEqual(bad.status_code, 400)                    # sell trigger must be below market
        slm = self.order(order_type="SELL", quantity=10, category="SL", trigger_price=945, sl_market=True).json()["order"]["id"]
        sl = self.order(order_type="SELL", quantity=10, category="SL", trigger_price=960, price=955).json()["order"]["id"]
        self.tick("RELIANCE", 970)                                 # nothing triggers above the triggers
        self.assertEqual(self.status(sl), ("PENDING", None, "SL"))
        self.tick("RELIANCE", 950)                                 # SL triggers -> 955 limit, but 950 < 955 so it waits
        self.assertEqual(self.status(sl), ("PENDING", None, "LIMIT"))
        self.assertEqual(self.status(slm)[0], "PENDING")           # SL-M trigger 945 not reached yet
        self.tick("RELIANCE", 944)                                 # SL-M fills at market price
        self.assertEqual(self.status(slm)[:2], ("COMPLETED", 944.0))
        self.assertEqual(self.status(sl)[0], "PENDING")
        self.tick("RELIANCE", 956)                                 # price recovers above the 955 limit -> SL fills
        self.assertEqual(self.status(sl)[:2], ("COMPLETED", 956.0))

    def test_amo_when_closed_runs_at_open_price(self):
        CLOCK["open"] = False
        r = self.order(quantity=5)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["order"]["variety"], "AMO")
        self.assertIn("After-Market Order", r.json()["message"])
        oid = r.json()["order"]["id"]
        with Session(engine) as s:                                 # placed "yesterday" so today's open runs it
            o = s.get(Order, oid)
            o.timestamp = datetime.now(timezone.utc) - timedelta(days=1)
            s.add(o)
            s.commit()
        CLOCK["open"] = True
        with Session(engine, expire_on_commit=False) as s:
            ENG.run_amo_at_open(s, quote)
        self.assertEqual(self.status(oid)[:2], ("COMPLETED", 995.0))   # opening price = ltp - 5

    def test_modify_open_order(self):
        oid = self.order(category="LIMIT", price=900).json()["order"]["id"]
        r = self.c.patch(f"/api/orders/{oid}", headers=self.h, json={"price": 1005, "quantity": 7})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["order"]["status"], "COMPLETED")     # modified into a marketable limit
        self.assertEqual(r.json()["order"]["quantity"], 7)
        done = self.c.patch(f"/api/orders/{oid}", headers=self.h, json={"price": 1})
        self.assertEqual(done.status_code, 400)                         # can't modify a completed order

    def test_mis_cutoff_and_auto_square_off_fee(self):
        self.order(product_type="MIS", quantity=10)
        CLOCK["cutoff"] = True
        blocked = self.order(product_type="MIS", quantity=1)
        self.assertEqual(blocked.status_code, 400)
        self.assertIn("15:20", blocked.json()["detail"])
        PRICES["RELIANCE"] = 1010
        with Session(engine, expire_on_commit=False) as s:
            done = ENG.square_off_mis(s, quote)
        self.assertTrue(done)
        with Session(engine) as s:
            uid = s.get(Order, done[0].id).user_id
            t = s.exec(select(Trade).where(Trade.user_id == uid, Trade.order_type == "SELL")).one()
            self.assertGreaterEqual(t.total_charges, 59.0)               # includes the ₹50+GST square-off fee
            self.assertEqual(s.exec(select(Position).where(Position.user_id == uid, Position.quantity > 0)).all(), [])

    def test_day_orders_expire_gtt_survives_then_triggers(self):
        self.order(quantity=10)
        day = self.order(order_type="SELL", category="LIMIT", price=1200).json()["order"]["id"]
        gtt = self.order(order_type="SELL", variety="GTT", category="LIMIT", trigger_price=1100, price=1095, quantity=10)
        self.assertEqual(gtt.status_code, 200, gtt.text)
        gid = gtt.json()["order"]["id"]
        with Session(engine, expire_on_commit=False) as s:
            o = s.get(Order, day)                                  # placed during today's session, whatever the wall clock says
            o.timestamp = market_clock.session_bounds(market_clock.now_ist())[1].astimezone(timezone.utc) - timedelta(hours=1)
            s.add(o)
            s.commit()
            ENG.expire_day_orders(s)
        self.assertEqual(self.status(day)[0], "CANCELLED")
        self.assertEqual(self.status(gid)[0], "PENDING")
        self.tick("RELIANCE", 1101)                                # GTT triggers -> limit 1095 is marketable at 1101
        self.assertEqual(self.status(gid)[:2], ("COMPLETED", 1101.0))

    def test_holdings_t1_and_dp_charge(self):
        self.order(quantity=10)
        pf = self.c.get("/api/portfolio", headers=self.h).json()
        p = pf["positions"][0]
        self.assertEqual((p["t1_quantity"], p["settled_quantity"], p["is_holding"]), (10, 0, False))
        with Session(engine) as s:                                 # settle: move the buy to yesterday
            for t in s.exec(select(Trade).where(Trade.symbol == "RELIANCE")).all():
                t.timestamp = datetime.now(timezone.utc) - timedelta(days=2)
                s.add(t)
            s.commit()
        h = self.c.get("/api/holdings", headers=self.h).json()["holdings"][0]
        self.assertEqual((h["settled_quantity"], h["is_holding"]), (10, True))
        self.assertEqual(h["day_change"], 100.0)                   # (1000 - 990 prev close) x 10
        self.order(order_type="SELL", quantity=4)
        self.order(order_type="SELL", quantity=4)
        trades = self.c.get("/api/trades", headers=self.h).json()
        sells = [t for t in trades if t["order_type"] == "SELL"]
        with Session(engine) as s:
            dp = [s.get(Trade, t["id"]).dp_charges for t in sells]
        self.assertEqual(sorted(dp), [0.0, 15.34])                 # DP once per scrip per day

    def test_pending_buys_block_cash(self):
        r = self.order(category="LIMIT", price=900, quantity=1000)      # blocks ~₹9 lakh of ₹10 lakh
        self.assertEqual(r.status_code, 200, r.text)
        pf = self.c.get("/api/portfolio", headers=self.h).json()
        self.assertGreater(pf["blocked_margin"], 899000)
        r = self.order(category="LIMIT", price=900, quantity=200)
        self.assertEqual(r.status_code, 400)
        self.assertIn("blocked", r.json()["detail"])

    def test_pending_sells_reserve_shares(self):
        self.order(quantity=10)
        r = self.order(order_type="SELL", category="LIMIT", price=1200, quantity=10)
        self.assertEqual(r.status_code, 200, r.text)
        r = self.order(order_type="SELL", category="LIMIT", price=1300, quantity=1)
        self.assertEqual(r.status_code, 400)
        self.assertIn("pending sell", r.json()["detail"])

    def test_no_short_selling(self):
        r = self.order(order_type="SELL", category="LIMIT", price=1200)
        self.assertEqual(r.status_code, 400)


if __name__ == "__main__":
    unittest.main()
