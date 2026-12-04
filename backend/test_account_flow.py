"""
End-to-end tests for auth, lifetime trades, reset and journal.
Run in its OWN process (it points the DB engine at a throwaway SQLite file):
    python -m unittest test_account_flow
"""
import hashlib
import os
import sys
import tempfile
import unittest

if "models" in sys.modules:  # engine already bound to the real DB by another test module
    raise unittest.SkipTest("Run test_account_flow in a separate process")

_TMP = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(_TMP, 'test.db')}".replace("\\", "/")
os.environ["DISABLE_NEWS_REFRESH"] = "1"
os.environ["DISABLE_BROKER"] = "1"
os.environ["DISABLE_ALERTS"] = "1"
os.environ.setdefault("SECRET_KEY", "test-secret")

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session  # noqa: E402

import main  # noqa: E402
import market_clock  # noqa: E402
market_clock.is_market_open = lambda *a, **k: True      # tests trade "during market hours"
market_clock.after_mis_cutoff = lambda *a, **k: False
from market_data import market_data  # noqa: E402
from models import User, engine  # noqa: E402

# Deterministic prices, no network
market_data.get_live_quote = lambda sym, *a, **k: {
    "symbol": sym, "ltp": 100.0, "change": 0, "change_percent": 0, "high": 101, "low": 99,
    "open": 100, "volume": 1000,
}
market_data.is_valid_nse_symbol = lambda sym: True


class AccountFlowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(main.app)
        cls.client.__enter__()  # run startup (creates tables)

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)

    def _auth(self, token):
        return {"Authorization": f"Bearer {token}"}

    def test_signup_login_case_insensitive_and_token_required(self):
        r = self.client.post("/api/auth/signup", json={"username": "Jugal_T", "password": "secret123"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn("token", r.json()["user"])

        r = self.client.post("/api/auth/signup", json={"username": "jugal_t", "password": "other123"})
        self.assertEqual(r.status_code, 400)  # same name, different case

        r = self.client.post("/api/auth/login", json={"username": "JUGAL_t", "password": "secret123"})
        self.assertEqual(r.status_code, 200, r.text)
        token = r.json()["user"]["token"]

        self.assertEqual(self.client.post("/api/auth/login", json={"username": "jugal_t", "password": "wrong"}).status_code, 401)
        self.assertEqual(self.client.get("/api/portfolio").status_code, 401)
        self.assertEqual(self.client.get("/api/portfolio", headers=self._auth("v1.bad.token")).status_code, 401)
        self.assertEqual(self.client.get("/api/auth/me", headers=self._auth(token)).json()["user"]["username"], "Jugal_T")

    def test_legacy_sha256_password_still_logs_in_and_is_upgraded(self):
        salt = "abcd1234"
        with Session(engine) as s:
            s.add(User(username="oldtimer", salt=salt,
                       password_hash=hashlib.sha256((salt + "legacypw").encode()).hexdigest()))
            s.commit()
        r = self.client.post("/api/auth/login", json={"username": "oldtimer", "password": "legacypw"})
        self.assertEqual(r.status_code, 200, r.text)
        with Session(engine) as s:
            u = s.exec(__import__("sqlmodel").select(User).where(User.username == "oldtimer")).first()
            self.assertTrue(u.password_hash.startswith("pbkdf2_sha256$"))
        self.assertEqual(self.client.post("/api/auth/login", json={"username": "oldtimer", "password": "legacypw"}).status_code, 200)

    def test_trades_survive_reset_and_journal_roundtrip(self):
        token = self.client.post("/api/auth/signup", json={"username": "trader_two", "password": "secret123"}).json()["user"]["token"]
        h = self._auth(token)
        for side in ("BUY", "SELL"):
            r = self.client.post("/api/orders", headers=h, json={"symbol": "RELIANCE", "quantity": 5, "order_type": side, "product_type": "CNC"})
            self.assertEqual(r.status_code, 200, r.text)
        trades = self.client.get("/api/trades", headers=h).json()
        self.assertEqual(len(trades), 2)

        tid = trades[0]["id"]
        r = self.client.put(f"/api/journal/{tid}", headers=h, json={"setup": "Breakout", "emotion": "Calm", "rating": 9, "lessons": "Wait for close"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["journal"]["rating"], 5)  # clamped

        self.assertEqual(self.client.post("/api/portfolio/reset", headers=h).status_code, 200)
        after = self.client.get("/api/trades", headers=h).json()
        self.assertEqual(len(after), 2, "trades must be kept after reset")
        self.assertTrue(any(t["has_journal"] for t in after))
        self.assertEqual(len(self.client.get("/api/trades?scope=current", headers=h).json()), 0)
        self.assertIn("by_setup", self.client.get("/api/journal-stats", headers=h).json())

        # Another user can't read or write this journal
        other = self.client.post("/api/auth/signup", json={"username": "snooper", "password": "secret123"}).json()["user"]["token"]
        self.assertEqual(self.client.get(f"/api/journal/{tid}", headers=self._auth(other)).status_code, 404)

    def test_indices_are_view_only(self):
        token = self.client.post("/api/auth/signup", json={"username": "index_fan", "password": "secret123"}).json()["user"]["token"]
        h = self._auth(token)
        for sym in ("NIFTY50", "nifty 50", "BANKNIFTY", "SENSEX"):
            r = self.client.post("/api/orders", headers=h, json={"symbol": sym, "quantity": 1, "order_type": "BUY"})
            self.assertEqual(r.status_code, 400, sym)
            self.assertIn("index", r.json()["detail"].lower())
        self.assertEqual(len(self.client.get("/api/trades", headers=h).json()), 0)
        # ...but they can be watched
        r = self.client.post("/api/watchlist", headers=h, json={"symbol": "nifty 50"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["item"]["symbol"], "NIFTY50")
        self.assertTrue(self.client.get("/api/market/search?q=nifty").json()[0]["symbol"] == "NIFTY50")

    def test_add_paper_cash_keeps_trades(self):
        token = self.client.post("/api/auth/signup", json={"username": "topup_user", "password": "secret123"}).json()["user"]["token"]
        h = self._auth(token)
        self.client.post("/api/orders", headers=h, json={"symbol": "RELIANCE", "quantity": 2, "order_type": "BUY"})
        before = self.client.get("/api/portfolio", headers=h).json()
        r = self.client.post("/api/portfolio/add-funds", headers=h, json={"amount": 250000})
        self.assertEqual(r.status_code, 200, r.text)
        after = self.client.get("/api/portfolio", headers=h).json()
        self.assertAlmostEqual(after["cash_balance"], before["cash_balance"] + 250000, places=2)
        self.assertAlmostEqual(after["capital"], before["capital"] + 250000, places=2)
        self.assertEqual(len(after["positions"]), len(before["positions"]))   # positions untouched
        self.assertEqual(len(self.client.get("/api/trades", headers=h).json()), 1)
        self.assertEqual(self.client.post("/api/portfolio/add-funds", headers=h, json={"amount": 10}).status_code, 400)
        self.assertEqual(self.client.post("/api/portfolio/add-funds", headers=h, json={"amount": 5e7}).status_code, 400)
        ledger = self.client.get("/api/portfolio/ledger", headers=h).json()
        self.assertEqual(ledger["total_deposits"], 250000)

    def test_guest_converts_and_keeps_trades(self):
        g = self.client.post("/api/auth/guest", json={}).json()["user"]
        h = self._auth(g["token"])
        self.client.post("/api/orders", headers=h, json={"symbol": "TCS", "quantity": 1, "order_type": "BUY"})
        r = self.client.post("/api/auth/signup", json={"username": "was_guest", "password": "secret123", "guest_token": g["token"]})
        self.assertEqual(r.status_code, 200, r.text)
        new_h = self._auth(r.json()["user"]["token"])
        self.assertEqual(len(self.client.get("/api/trades", headers=new_h).json()), 1)
        self.assertEqual(self.client.get("/api/portfolio", headers=h).status_code, 401)  # old guest token revoked
        self.assertEqual(self.client.post("/api/auth/login", json={"username": "was_guest", "password": "secret123"}).status_code, 200)

    def test_loopholes_closed(self):
        g = self.client.post("/api/auth/guest", json={"initial_balance": 100000}).json()["user"]
        h = self._auth(g["token"])
        # NaN / Infinity in JSON used to turn the cash balance into NaN (every funds check then passed)
        for raw in ('{"amount": NaN}', '{"amount": Infinity}', '{"amount": 1e999}'):
            r = self.client.post("/api/portfolio/add-funds", headers={**h, "Content-Type": "application/json"}, content=raw)
            self.assertEqual(r.status_code, 422, raw)
        self.assertEqual(self.client.post("/api/auth/guest", headers={"Content-Type": "application/json"},
                                          content='{"initial_balance": NaN}').status_code, 422)
        self.assertEqual(self.client.get("/api/portfolio", headers=h).json()["cash_balance"], 100000)
        # A client-supplied parent_order_id must not skip the funds check
        r = self.client.post("/api/orders", headers=h, json={"symbol": "TCS", "quantity": 5000, "order_type": "BUY",
                                                             "parent_order_id": 1})
        self.assertEqual(r.status_code, 400, r.text)
        # ...nor the holdings check (no short selling)
        r = self.client.post("/api/orders", headers=h, json={"symbol": "INFY", "quantity": 10, "order_type": "SELL",
                                                             "parent_order_id": 1})
        self.assertEqual(r.status_code, 400, r.text)
        # Enlarging a pending buy beyond free cash is refused
        r = self.client.post("/api/orders", headers=h, json={"symbol": "TCS", "quantity": 10, "order_type": "BUY",
                                                             "category": "LIMIT", "price": 90})
        self.assertEqual(r.status_code, 200, r.text)
        oid = r.json()["order"]["id"]
        self.assertEqual(self.client.patch(f"/api/orders/{oid}", headers=h, json={"quantity": 5000}).status_code, 400)
        self.assertEqual(self.client.patch(f"/api/orders/{oid}", headers=h, json={"quantity": 20}).status_code, 200)


if __name__ == "__main__":
    unittest.main()
