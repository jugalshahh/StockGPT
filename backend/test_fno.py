"""
F&O paper trading: chain, fills at bid/ask, charges, short margin, netting/realised P&L, expiry settlement,
strategy payoff. Run in its OWN process: python -m unittest test_fno
"""
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta

if "models" in sys.modules:
    raise unittest.SkipTest("Run test_fno in a separate process")

_TMP = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(_TMP, 'fno.db')}".replace("\\", "/")
os.environ["DISABLE_NEWS_REFRESH"] = os.environ["DISABLE_ALERTS"] = os.environ["DISABLE_BROKER"] = "1"
os.environ.setdefault("SECRET_KEY", "test-secret")

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session  # noqa: E402

import fno  # noqa: E402
import main  # noqa: E402
import market_clock  # noqa: E402
from market_data import market_data  # noqa: E402
from models import User, engine  # noqa: E402

SPOT = {"NIFTY50": 25000.0, "INDIAVIX": 14.0}
market_data.get_live_quote = lambda s, *a, **k: {"symbol": s, "ltp": SPOT.get(s, 1000.0), "change_percent": 0.0}
market_data.is_valid_nse_symbol = lambda s: True
market_clock.is_market_open = lambda *a, **k: True
fno._IV_CACHE.clear()


class FnoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = TestClient(main.app)
        cls.c.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.c.__exit__(None, None, None)

    def setUp(self):
        SPOT["NIFTY50"] = 25000.0
        fno._IV_CACHE.clear()
        name = self.username = f"f{self._testMethodName[-18:]}"
        self.h = {"Authorization": "Bearer " + self.c.post("/api/auth/signup", json={"username": name, "password": "secret123"}).json()["user"]["token"]}
        self.ch = self.c.get("/api/fno/chain?underlying=NIFTY").json()
        self.exp = self.ch["expiry"]

    def cash(self):
        return self.c.get("/api/portfolio", headers=self.h).json()

    def order(self, strike, typ, side, lots=1, exp=None):
        return self.c.post("/api/fno/orders", headers=self.h, json={"underlying": "NIFTY", "expiry": exp or self.exp,
                                                                     "strike": strike, "opt_type": typ, "side": side, "lots": lots})

    def test_chain_structure_and_parity(self):
        ch = self.ch
        self.assertEqual(ch["lot_size"], 65)
        self.assertEqual(ch["atm"], 25000)
        self.assertEqual(len(ch["rows"]), 31)
        self.assertIn(self.exp, ch["expiries"])
        self.assertEqual(date.fromisoformat(self.exp).weekday(), 1)           # NSE expiries are Tuesdays
        row = next(r for r in ch["rows"] if r["strike"] == 25000)
        self.assertLess(row["CE"]["bid"], row["CE"]["ask"])
        self.assertAlmostEqual(row["CE"]["delta"] - row["PE"]["delta"], 1.0, delta=0.02)   # put-call delta parity
        deep_itm = ch["rows"][0]["CE"]
        self.assertGreater(deep_itm["delta"], 0.9)

    def test_buy_then_sell_realises_pnl_with_charges(self):
        start = self.cash()["cash_balance"]
        r = self.order(25000, "CE", "BUY", 2)
        self.assertEqual(r.status_code, 200, r.text)
        paid = r.json()["price"] * 130 + r.json()["charges"]["total"]
        self.assertAlmostEqual(self.cash()["cash_balance"], start - paid, places=1)
        SPOT["NIFTY50"] = 25300.0                                              # underlying rallies
        r2 = self.order(25000, "CE", "SELL", 2)
        self.assertEqual(r2.status_code, 200, r2.text)
        self.assertGreater(r2.json()["price"], r.json()["price"])
        pos = self.c.get("/api/fno/positions", headers=self.h).json()["positions"][0]
        self.assertEqual(pos["quantity"], 0)
        self.assertGreater(pos["realized_pnl"], 0)
        self.assertGreater(r2.json()["charges"]["stt"], 0)                     # STT only on the sell side
        self.assertEqual(r.json()["charges"]["stt"], 0)

    def test_short_option_blocks_margin_and_limits_buying_power(self):
        r = self.order(25500, "CE", "SELL", 1)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertGreater(r.json()["margin"], 50000)                          # naked NIFTY short: lakhs, SPAN-style
        pf = self.cash()
        self.assertGreaterEqual(pf["blocked_margin"], r.json()["margin"])
        self.assertEqual(self.order(25500, "CE", "SELL", 400).status_code, 400)   # far beyond available funds

    def test_hedged_spread_needs_less_margin_than_naked(self):
        naked = self.order(25300, "CE", "SELL", 1).json()["margin"]
        hedge = self.order(25500, "CE", "BUY", 1)
        self.assertEqual(hedge.status_code, 200, hedge.text)
        pos = self.c.get("/api/fno/positions", headers=self.h).json()
        self.assertLess(pos["margin_blocked"], naked * 0.6)                 # the long call caps the risk -> hedge benefit
        self.assertLessEqual(pos["margin_blocked"], 200 * 65 + 0.02 * 25000 * 65 + 1)   # <= spread width + exposure

    def test_expiry_settlement_itm_and_otm(self):
        exp = (market_clock.now_ist().date() + timedelta(days=1)).isoformat()
        with Session(engine) as s:
            from models import FnoPosition
            uid = s.exec(__import__("sqlmodel").select(User).where(User.username == self.username)).first().id
            s.add(FnoPosition(user_id=uid, underlying="NIFTY", expiry=exp, strike=24800, opt_type="CE", lot_size=65, quantity=65, avg_price=100))
            s.add(FnoPosition(user_id=uid, underlying="NIFTY", expiry=exp, strike=25500, opt_type="CE", lot_size=65, quantity=-65, avg_price=40))
            s.commit()
            before = s.get(User, uid).balance
        orig = fno.years_to_expiry
        fno.years_to_expiry = lambda e, now=None: 0.0                           # pretend expiry has passed
        try:
            with Session(engine) as s:
                self.assertEqual(fno.settle_expired(s, uid), 2)
                after = s.get(User, uid).balance
        finally:
            fno.years_to_expiry = orig
        # long 24800 CE settles at intrinsic 200 x 65 minus 0.125% STT; short 25500 CE expires worthless (premium kept)
        self.assertAlmostEqual(after - before, 200 * 65 - round(200 * 65 * 0.00125, 2), places=1)

    def test_payoff_straddle_and_spread(self):
        legs = [{"underlying": "NIFTY", "expiry": self.exp, "strike": 25000, "type": t, "side": "BUY", "lots": 1} for t in ("CE", "PE")]
        p = self.c.post("/api/fno/payoff", json={"legs": legs}).json()
        self.assertEqual(len(p["breakevens"]), 2)
        lo, hi = p["breakevens"]
        self.assertAlmostEqual((lo + hi) / 2, 25000, delta=60)                  # symmetric around the strike
        self.assertIsNone(p["max_profit"])                                       # long straddle: unlimited upside
        self.assertLess(p["net_premium"], 0)
        spread = [{"underlying": "NIFTY", "expiry": self.exp, "strike": 25000, "type": "CE", "side": "BUY"},
                  {"underlying": "NIFTY", "expiry": self.exp, "strike": 25200, "type": "CE", "side": "SELL"}]
        s = self.c.post("/api/fno/payoff", json={"legs": spread}).json()
        self.assertIsNotNone(s["max_profit"])
        self.assertIsNotNone(s["max_loss"])
        self.assertAlmostEqual(s["max_profit"] - s["max_loss"], 200 * 65, delta=1)   # spread width x lot

    def test_outside_hours_rejected(self):
        market_clock.is_market_open = lambda *a, **k: False
        try:
            r = self.order(25000, "CE", "BUY")
            self.assertEqual(r.status_code, 400)
            self.assertIn("market hours", r.json()["detail"])
        finally:
            market_clock.is_market_open = lambda *a, **k: True


if __name__ == "__main__":
    unittest.main()
