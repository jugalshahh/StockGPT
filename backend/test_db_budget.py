"""Database budget: a serverless Postgres (Neon free plan, 100 CU-hours a month, sleeps after 5 idle minutes) must
be able to sleep whenever nothing is changing. Offline, own process: python -m unittest test_db_budget

Before these fixes the database was queried around the clock: every open tab polled notifications every 10 s,
the NSE filings collector checked the database every 2 minutes from 7 am to 11 pm, and the broker asked "any
pending orders?" every 3 s in market hours. The monthly allowance ran out in about three weeks.
"""
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

if "models" in sys.modules:
    raise unittest.SkipTest("Run test_db_budget in a separate process")

_TMP = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(_TMP, 'budget.db')}".replace("\\", "/")
for k in ("DISABLE_NEWS_REFRESH", "DISABLE_BROKER", "DISABLE_ALERTS", "DISABLE_TELEGRAM", "DISABLE_FUNDAMENTALS"):
    os.environ[k] = "1"
os.environ.pop("USE_TEMP_DB", None)
os.environ.setdefault("SECRET_KEY", "test-secret")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import event  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

import db_activity as dba  # noqa: E402
import main  # noqa: E402
from models import (AlertEvent, BacktestRun, Order, OrderStatus, OrderType, PriceAlert, StrategyAlert, User,  # noqa: E402
                    create_db_and_tables, engine)

create_db_and_tables()


def _wait_for_startup_threads():
    import threading
    for t in threading.enumerate():
        if t.name in ("startup-seed",):
            t.join(timeout=60)


class QueryCounter:
    """Counts statements sent to the database inside a with-block."""
    def __enter__(self):
        self.n = 0
        self.statements = []
        event.listen(engine, "before_cursor_execute", self._on)
        return self

    def _on(self, conn, cursor, statement, *a):
        self.n += 1
        self.statements.append(statement.split("\n")[0][:80])

    def __exit__(self, *exc):
        event.remove(engine, "before_cursor_execute", self._on)


class WriteTrackingTests(unittest.TestCase):
    def test_statement_parsing(self):
        self.assertEqual(dba.written_table('INSERT INTO "user" (username) VALUES (?)'), "user")
        self.assertEqual(dba.written_table('UPDATE "order" SET status=? WHERE id=?'), "order")
        self.assertEqual(dba.written_table("DELETE FROM alert_event WHERE user_id = ?"), "alert_event")
        self.assertEqual(dba.written_table("INSERT OR IGNORE INTO news_article VALUES (?)"), "news_article")
        self.assertIsNone(dba.written_table("SELECT * FROM user"))
        self.assertIsNone(dba.written_table("CREATE TABLE x (id INT)"))

    def test_cache_is_invalidated_by_committed_writes_only(self):
        calls = []

        def load():
            calls.append(1)
            with Session(engine) as s:
                return len(s.exec(select(PriceAlert.id)).all())

        key = ("t_cache", time.time())
        self.assertEqual(dba.cached(key, [PriceAlert], load), dba.cached(key, [PriceAlert], load))
        self.assertEqual(len(calls), 1)                          # second read from memory
        with Session(engine) as s:
            u = User(username=f"c{time.time()}")
            s.add(u)
            s.commit()
            uid = u.id
            s.add(PriceAlert(user_id=uid, symbol="INFY", value=1.0))
            s.flush()
            s.rollback()                                         # rolled back: nothing changed
        dba.cached(key, [PriceAlert], load)
        self.assertEqual(len(calls), 1)
        with Session(engine) as s:
            s.add(PriceAlert(user_id=uid, symbol="INFY", value=1.0))
            s.commit()
        dba.cached(key, [PriceAlert], load)
        self.assertEqual(len(calls), 2)                          # committed write: read again


class AwakeBudgetTests(unittest.TestCase):
    def setUp(self):
        self.saved = dict(dba._state)

    def tearDown(self):
        dba._state.clear()
        dba._state.update(self.saved)

    def test_awake_time_counts_the_five_minute_tail_once_per_wake(self):
        t0 = datetime(2027, 1, 10, tzinfo=timezone.utc).timestamp()
        dba._state.update(last=0.0, wake_start=0.0, closed_s=0.0, wakes=0, month="", base_s=0.0)
        for s in (0, 30, 60, 240):            # one burst: awake from 0 to 240 + 300
            dba.note_activity(t0 + s)
        dba.note_activity(t0 + 3600)          # a second wake an hour later
        self.assertEqual(dba._state["wakes"], 2)
        self.assertAlmostEqual(dba.awake_seconds(t0 + 7200), (240 + 300) + 300, delta=1)

    def test_background_jobs_slow_down_when_usage_runs_ahead(self):
        now = datetime(2027, 1, 16, tzinfo=timezone.utc).timestamp()     # about half the month gone
        dba._state.update(month="2027-01", closed_s=0.0, last=0.0, base_s=0.0)
        self.assertEqual(dba.background_interval(1800, now), 1800)      # on budget: unchanged
        dba._state["base_s"] = dba.MONTH_HOURS_BUDGET * 3600 * 0.9      # 90 % used by mid-month
        self.assertGreater(dba.background_interval(1800, now), 1800 * 1.5)
        dba._state["base_s"] = dba.MONTH_HOURS_BUDGET * 3600            # all used: almost stop
        self.assertEqual(dba.background_interval(1800, now), 1800 * 8)

    def test_news_schedule(self):
        import market_clock
        from unified_news_pipeline import news_refresh_interval
        ist = market_clock.IST
        dba._state.update(month="2027-01", closed_s=0.0, last=0.0, base_s=0.0)
        with mock.patch.object(dba, "pace", return_value=0.5):
            with mock.patch.object(market_clock, "is_market_open", return_value=True):
                self.assertEqual(news_refresh_interval(600), 600)
            with mock.patch.object(market_clock, "is_market_open", return_value=False):
                self.assertEqual(news_refresh_interval(600, datetime(2027, 1, 5, 19, 0, tzinfo=ist)), 1800)   # Tue evening
                self.assertEqual(news_refresh_interval(600, datetime(2027, 1, 5, 2, 0, tzinfo=ist)), 3600)    # night
                self.assertEqual(news_refresh_interval(600, datetime(2027, 1, 9, 12, 0, tzinfo=ist)), 3600)   # Saturday


class PolledEndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(main.app)
        cls.client.__enter__()
        _wait_for_startup_threads()
        r = cls.client.post("/api/auth/guest", json={})
        cls.token = r.json()["user"]["token"] if "user" in r.json() else r.json()["token"]
        cls.h = {"Authorization": f"Bearer {cls.token}"}

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)

    def _uid(self):
        with Session(engine) as s:
            return s.exec(select(User).where(User.is_guest == True).order_by(User.id.desc())).first().id  # noqa: E712

    def test_notification_polling_doesnt_touch_the_database_until_an_event(self):
        r = self.client.get("/api/alert-events?after_id=0&limit=100", headers=self.h)
        self.assertEqual(r.status_code, 200, r.text)
        with QueryCounter() as qc:
            for _ in range(5):
                self.assertEqual(self.client.get("/api/alert-events?after_id=0&limit=100", headers=self.h).status_code, 200)
        self.assertEqual(qc.n, 0, qc.statements[:5])
        with Session(engine) as s:
            s.add(AlertEvent(user_id=self._uid(), symbol="INFY", interval="5m", action="BUY", price=1500.0))
            s.commit()
        body = self.client.get("/api/alert-events?after_id=0&limit=100", headers=self.h).json()
        self.assertEqual(len(body["events"]), 1)                 # new event is seen immediately
        self.assertEqual(body["unread"], 1)

    def test_revoked_tokens_still_fail_immediately(self):
        r = self.client.post("/api/auth/guest", json={})
        tok = r.json()["user"]["token"] if "user" in r.json() else r.json()["token"]
        h = {"Authorization": f"Bearer {tok}"}
        self.assertEqual(self.client.get("/api/alert-events", headers=h).status_code, 200)
        from auth import decode_token
        uid = int(decode_token(tok)["uid"])
        with Session(engine) as s:
            u = s.get(User, uid)
            u.token_version = (u.token_version or 0) + 1     # "log out everywhere"
            s.add(u)
            s.commit()
        self.assertEqual(self.client.get("/api/alert-events", headers=h).status_code, 401)

    def test_news_reads_are_served_from_memory(self):
        from unified_news_pipeline import unified_news_pipeline
        with mock.patch.object(unified_news_pipeline, "get_market_intelligence", return_value=[{"id": "a", "priority": "P0"}]) as gm:
            for _ in range(4):
                self.assertEqual(self.client.get("/api/news/critical").status_code, 200)
        self.assertEqual(gm.call_count, 1)


class BackgroundJobTests(unittest.TestCase):
    def test_broker_clock_is_silent_with_nothing_to_match(self):
        import broker
        import market_clock
        with mock.patch.object(market_clock, "is_market_open", return_value=True), \
                mock.patch.object(market_clock, "after_mis_cutoff", return_value=False):
            br = broker.BrokerRunner()
            br.cycle()                                        # first pass may look (and does the once-a-day work)
            with QueryCounter() as qc:
                for _ in range(5):
                    br.cycle()
            self.assertEqual(qc.n, 0, qc.statements[:5])
            with Session(engine) as s:                        # a new pending order is picked up on the next tick
                u = User(username=f"b{time.time()}")
                s.add(u)
                s.commit()
                s.refresh(u)
                s.add(Order(user_id=u.id, symbol="INFY", quantity=1, price=1.0, order_type=OrderType.BUY, status=OrderStatus.PENDING))
                s.commit()
            self.assertTrue(broker._has_pending_orders())

    def test_alert_runner_skips_the_database_without_active_alerts(self):
        import alerts
        alerts._any_active_alert()
        with QueryCounter() as qc:
            self.assertFalse(alerts._any_active_alert())
        self.assertEqual(qc.n, 0)

    def test_filings_collector_only_writes_new_items_and_batches_them_off_hours(self):
        import exchange_feed as xf
        feed = [{"uid": "u1", "category": "announcement", "published_at": None, "link": "", "company": "X"}]
        col = xf.Collector()
        with mock.patch.object(xf, "http_get", return_value=b""), \
                mock.patch.object(xf, "parse_feed", side_effect=lambda raw, cat: list(feed) if cat == "announcement" else []), \
                mock.patch.object(xf, "store_filings", side_effect=lambda items: len(items)) as store, \
                mock.patch.object(col, "_enrich"):
            self.assertEqual(col.run_once()["announcement"], 1)           # first sight: stored
            with QueryCounter() as qc:
                self.assertEqual(sum(col.run_once(flush=None).values()), 0)   # nothing new: no query at all
            self.assertEqual(qc.n, 0)
            feed.append({"uid": "u2", "category": "announcement", "published_at": None, "link": "", "company": "Y"})
            with mock.patch.object(xf.market_clock, "is_market_open", return_value=False), \
                    mock.patch.object(dba, "db_awake", return_value=False):
                self.assertEqual(sum(col.run_once(flush=None).values()), 0)   # off hours, asleep: held in memory
                self.assertIn("u2", col._pending)
            with mock.patch.object(dba, "db_awake", return_value=True):
                self.assertEqual(col.run_once(flush=None)["announcement"], 1)  # written once it's awake anyway
            self.assertEqual(store.call_count, 2)


class GuestCleanupTests(unittest.TestCase):
    def test_guest_with_backtests_alerts_and_orders_is_removed(self):
        from routers.account import cleanup_stale_guests
        old = datetime.now(timezone.utc) - timedelta(days=5)
        with Session(engine) as s:
            g = User(username=f"guest_{int(time.time())}", is_guest=True, created_at=old, last_login_at=old)
            s.add(g)
            s.commit()
            gid = g.id
            a = StrategyAlert(user_id=gid, symbol="INFY")
            s.add(a)
            s.commit()
            parent = Order(user_id=gid, symbol="INFY", quantity=1, price=1.0, order_type=OrderType.BUY)
            s.add(parent)
            s.commit()
            s.add_all([AlertEvent(user_id=gid, alert_id=a.id, symbol="INFY", interval="5m", action="BUY", price=1.0),
                       BacktestRun(run_id=f"r{gid}", user_id=gid),
                       Order(user_id=gid, symbol="INFY", quantity=1, price=1.0, order_type=OrderType.BUY, parent_order_id=parent.id),
                       PriceAlert(user_id=gid, symbol="INFY", value=1.0)])
            s.commit()
        self.assertGreaterEqual(cleanup_stale_guests(), 1)
        with Session(engine) as s:
            self.assertIsNone(s.get(User, gid))
            self.assertEqual(s.exec(select(BacktestRun).where(BacktestRun.user_id == gid)).all(), [])


class FeedSalvageTests(unittest.TestCase):
    def test_broken_rss_is_rebuilt_from_items(self):
        import news_connectors as nc
        bad = (b'<?xml version="1.0"?><rss version="2.0"><channel><title>RBI</title><bad attr=no-quotes>'
               b'<item><title><![CDATA[RBI keeps repo rate at 6.5%]]></title><link>https://rbi.org.in/p?id=1&amp;x=2</link>'
               b'<pubDate>Fri, 01 Jan 2027 17:00:00 GMT</pubDate><description>Policy &lt;b&gt;statement&lt;/b&gt;</description></item>'
               b'</channel></rss>')
        root = nc.parse_feed_xml(bad)
        items = root.findall(".//item")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].findtext("title"), "RBI keeps repo rate at 6.5%")
        self.assertEqual(items[0].findtext("link"), "https://rbi.org.in/p?id=1&x=2")

    def test_web_page_instead_of_feed_gives_a_clear_error(self):
        import xml.etree.ElementTree as ET
        import news_connectors as nc
        with self.assertRaisesRegex(ET.ParseError, "web page"):
            nc.parse_feed_xml(b"<!DOCTYPE html><html><body><p>Access denied<br></body></html>")


if __name__ == "__main__":
    unittest.main()
