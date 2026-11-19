"""Price alerts (conditions, one-shot vs repeat, feed integration) and Telegram linking.
Run in its OWN process: python -m unittest test_notifications"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

if "models" in sys.modules:
    raise unittest.SkipTest("Run test_notifications in a separate process")

_TMP = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(_TMP, 'nt.db')}".replace("\\", "/")
for k in ("DISABLE_NEWS_REFRESH", "DISABLE_ALERTS", "DISABLE_BROKER", "DISABLE_FUNDAMENTALS", "DISABLE_TELEGRAM"):
    os.environ[k] = "1"
os.environ["TELEGRAM_BOT_TOKEN"] = "123:test"
os.environ.setdefault("SECRET_KEY", "test-secret")

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

import main  # noqa: E402
import notify  # noqa: E402
import price_alerts  # noqa: E402
from market_data import market_data  # noqa: E402
from models import PriceAlert, TelegramLink, User, engine  # noqa: E402

SENT = []
notify.send_telegram = lambda chat, text: SENT.append((chat, text)) or True
notify._bot_username = "StockGptTestBot"
LTP = {"TCS": 3000.0}
market_data.get_live_quote = lambda s, *a, **k: {"symbol": s, "ltp": LTP.get(s, 100.0), "change_percent": 1.0}
market_data.is_valid_nse_symbol = lambda s: s != "BOGUS"


def q(ltp, chg=0.0):
    return {"TCS": {"ltp": ltp, "change_percent": chg}}


class ConditionTest(unittest.TestCase):
    def test_crossing_needs_previous_observation(self):
        self.assertFalse(price_alerts.check("crossing_up", 100, None, 101, None))
        self.assertTrue(price_alerts.check("crossing_up", 100, 99, 100, None))
        self.assertFalse(price_alerts.check("crossing_up", 100, 100, 101, None))    # already above: no crossing
        self.assertTrue(price_alerts.check("crossing_down", 100, 101, 99.5, None))
        self.assertTrue(price_alerts.check("above", 100, None, 100, None))
        self.assertTrue(price_alerts.check("change_down", 3, None, 1, -3.2))
        self.assertFalse(price_alerts.check("change_down", 3, None, 1, 3.2))


class FlowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = TestClient(main.app)
        cls.c.__enter__()
        r = cls.c.post("/api/auth/signup", json={"username": "ntuser", "password": "secret123"}).json()
        cls.h = {"Authorization": "Bearer " + r["user"]["token"]}
        with Session(engine) as s:
            cls.uid = s.exec(select(User).where(User.username == "ntuser")).first().id

    @classmethod
    def tearDownClass(cls):
        cls.c.__exit__(None, None, None)

    def _eval(self, quotes):
        with Session(engine) as s:
            return price_alerts.evaluate(s, quotes)

    def test_one_shot_crossing_reaches_feed_and_telegram(self):
        with Session(engine) as s:
            link = s.exec(select(TelegramLink).where(TelegramLink.user_id == self.uid)).first() or TelegramLink(user_id=self.uid)
            link.chat_id = "999"
            s.add(link)
            s.commit()
        r = self.c.post("/api/price-alerts", headers=self.h, json={"symbol": "tcs", "condition": "crossing_up", "value": 3050})
        self.assertEqual(r.status_code, 200, r.text)
        aid = r.json()["alert"]["id"]
        self.assertEqual(r.json()["alert"]["last_price"], 3000.0)        # armed from the live quote
        self.assertEqual(self._eval(q(3040)), [])
        SENT.clear()
        self.assertEqual(self._eval(q(3051, 1.7)), [aid])
        self.assertEqual(self._eval(q(3000)) + self._eval(q(3060)), [])  # one-shot: disarmed
        feed = self.c.get("/api/alert-events", headers=self.h).json()
        ev = next(e for e in feed["events"] if e["price_alert_id"] == aid)
        self.assertEqual(ev["action"], "CROSS_UP")
        self.assertIn("crosses above ₹3,050.00", ev["message"])
        import time; time.sleep(0.3)                                       # Telegram send runs in a pool
        self.assertTrue(any(chat == "999" and "3,051" in text for chat, text in SENT))
        self.assertFalse(next(a for a in self.c.get("/api/price-alerts", headers=self.h).json()["alerts"] if a["id"] == aid)["active"])

    def test_repeat_crossing_fires_each_time(self):
        aid = self.c.post("/api/price-alerts", headers=self.h, json={"symbol": "TCS", "condition": "crossing_down", "value": 2900,
                                                                       "repeat": True}).json()["alert"]["id"]
        fired = [self._eval(q(p)) for p in (2950, 2899, 2950, 2890)]
        self.assertEqual(sum(1 for f in fired if aid in f), 2)

    def test_validation(self):
        self.assertEqual(self.c.post("/api/price-alerts", headers=self.h, json={"symbol": "BOGUS", "value": 10}).status_code, 400)
        self.assertEqual(self.c.post("/api/price-alerts", headers=self.h, json={"symbol": "TCS", "condition": "nope", "value": 10}).status_code, 400)
        self.assertEqual(self.c.post("/api/price-alerts", headers=self.h, json={"symbol": "TCS", "value": -1}).status_code, 422)

    def test_telegram_link_flow(self):
        r = self.c.post("/api/notify/telegram/link", headers=self.h).json()
        code = r["url"].split("start=")[1]
        self.assertIn("t.me/StockGptTestBot", r["url"])
        reply = notify.handle_update({"message": {"text": f"/start {code}", "chat": {"id": 4242}, "from": {"username": "me"}}})
        self.assertIn("Connected", reply)
        st = self.c.get("/api/notify/telegram", headers=self.h).json()
        self.assertTrue(st["linked"])
        self.assertEqual(st["tg_username"], "me")
        self.assertIn("expired", notify.handle_update({"message": {"text": f"/start {code}", "chat": {"id": 1}}}))  # single use
        notify.handle_update({"message": {"text": "/stop", "chat": {"id": 4242}}})
        self.assertFalse(self.c.get("/api/notify/telegram", headers=self.h).json()["linked"])

    def test_expired_code_rejected(self):
        code = self.c.post("/api/notify/telegram/link", headers=self.h).json()["url"].split("start=")[1]
        with Session(engine) as s:
            link = s.exec(select(TelegramLink).where(TelegramLink.link_code == code)).first()
            link.code_created_at = datetime.now(timezone.utc) - timedelta(minutes=30)
            s.add(link)
            s.commit()
        self.assertIn("expired", notify.handle_update({"message": {"text": f"/start {code}", "chat": {"id": 7}}}))


if __name__ == "__main__":
    unittest.main()
