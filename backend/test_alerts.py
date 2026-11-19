"""
Strategy alerts: backtest parity, closed-bar evaluation, arming, firing, paper trades and stale-signal safety.
Run in its OWN process (throwaway SQLite DB, synthetic market data, no network):
    python -m unittest test_alerts
"""
import math
import os
import random
import sys
import tempfile
import time
import unittest

if "models" in sys.modules:
    raise unittest.SkipTest("Run test_alerts in a separate process")

_TMP = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(_TMP, 'alerts.db')}".replace("\\", "/")
os.environ["DISABLE_NEWS_REFRESH"] = "1"
os.environ["DISABLE_BROKER"] = "1"
os.environ["DISABLE_ALERTS"] = "1"
os.environ["DISABLE_ALERTS"] = "1"
os.environ.setdefault("SECRET_KEY", "test-secret")

import pandas as pd  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

import main  # noqa: E402
import market_clock  # noqa: E402
market_clock.is_market_open = lambda *a, **k: True      # tests trade "during market hours"
market_clock.after_mis_cutoff = lambda *a, **k: False
from market_data import market_data  # noqa: E402
from models import AlertEvent, StrategyAlert, engine  # noqa: E402

STEP = 900
_BASE = int(time.time()) // STEP * STEP - 700 * STEP


def synthetic_candles(n=700, seed=7, start=_BASE):
    """Trending + oscillating random walk on a 15m grid (24x7 so 'closed' logic is easy to reason about)."""
    rnd = random.Random(seed)
    px, out = 1000.0, []
    for i in range(n):
        drift = 0.6 * math.sin(i / 25.0)
        o = px
        c = max(1.0, o + drift + rnd.uniform(-2.5, 2.5))
        out.append({"time": start + i * STEP, "open": round(o, 2), "high": round(max(o, c) + rnd.uniform(0, 1.5), 2),
                    "low": round(min(o, c) - rnd.uniform(0, 1.5), 2), "close": round(c, 2), "volume": 1000 + i})
        px = c
    return out


CANDLES = {"data": synthetic_candles()}
market_data.get_historical_candles = lambda sym, interval="15m", period="60d": list(CANDLES["data"])
market_data._last_candles_synthetic = False
market_data.get_live_quote = lambda sym, *a, **k: {"symbol": sym, "ltp": CANDLES["data"][-1]["close"], "change": 0,
                                                   "change_percent": 0, "high": 0, "low": 0, "open": 0, "volume": 0}
market_data.is_valid_nse_symbol = lambda sym: True

import alerts as alerts_mod  # noqa: E402
alerts_mod._session_close = lambda ts: ts + 10 ** 9   # synthetic data trades around the clock


class ParityTest(unittest.TestCase):
    def test_signal_events_match_simulate_trade_for_trade(self):
        from strategy.engine import BacktestSettings, build_intents, signal_events, simulate
        from strategy.service import compute_signals
        df = pd.DataFrame(CANDLES["data"])
        df.index = pd.to_datetime(df["time"], unit="s")
        df = df[["open", "high", "low", "close", "volume"]].astype(float)
        fmt = lambda ts: ts.strftime("%Y-%m-%d %H:%M")
        for preset in ("EMA_CROSS", "RSI", "SUPERTREND", "MACD", "BREAKOUT", "BOLLINGER"):
            for st in ({}, {"stop_loss_pct": 0.5, "take_profit_pct": 1}, {"trailing_stop_pct": 0.7, "direction": "both"},
                       {"max_bars_in_trade": 6, "direction": "short"}):
                cfg = BacktestSettings.from_dict(st)
                sig, *_ = compute_signals(df, "preset", preset, "", "", "", "", "", cfg)
                want = build_intents(df, sig, cfg.direction)
                bt = [(t["side"], t["entry_time"]) for t in simulate(df, want, cfg, "X", "15m")["trades"]]
                evs, _ = signal_events(df, want, cfg)
                al = [("LONG" if e["action"] == "BUY" else "SHORT", fmt(df.index[e["bar_index"] + 1]))
                      for e in evs if e["action"] in ("BUY", "SELL_SHORT") and e["bar_index"] + 1 < len(df)]
                self.assertEqual(bt, al, f"{preset} {st}")


class AlertFlowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(main.app)
        cls.client.__enter__()
        tok = cls.client.post("/api/auth/signup", json={"username": "alert_user", "password": "secret123"}).json()["user"]["token"]
        cls.h = {"Authorization": f"Bearer {tok}"}

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)

    def test_closed_frame_drops_forming_candle(self):
        last = CANDLES["data"][-1]["time"]
        df = alerts_mod.closed_frame("TCS", "15m", now=last + 60)   # last candle still forming
        self.assertEqual(int(df.index[-1].timestamp()), last - STEP)
        df = alerts_mod.closed_frame("TCS", "15m", now=last + STEP + 5)
        self.assertEqual(int(df.index[-1].timestamp()), last)

    def test_validation(self):
        base = {"symbol": "TCS", "interval": "15m", "mode": "preset", "preset": "EMA_CROSS"}
        self.assertEqual(self.client.post("/api/alerts", headers=self.h, json={**base, "interval": "7m"}).status_code, 400)
        self.assertEqual(self.client.post("/api/alerts", headers=self.h, json={**base, "symbol": "NIFTY50", "action": "paper"}).status_code, 400)
        r = self.client.post("/api/alerts", headers=self.h, json={**base, "mode": "python", "code": "import os"})
        self.assertEqual(r.status_code, 400)
        r = self.client.post("/api/alerts", headers=self.h, json={**base, "webhook_url": "http://localhost:8000/x"})
        self.assertEqual(r.status_code, 400)

    def test_arm_fire_paper_trade_and_stale_safety(self):
        full = synthetic_candles()
        # Find a BUY decision so we can replay the market up to that bar
        prev = self.client.post("/api/alerts/preview", headers=self.h, json={
            "symbol": "TCS", "interval": "15m", "mode": "preset", "preset": "EMA_CROSS"}).json()
        buys = [s for s in prev["signals"] if s["action"] == "BUY"]
        self.assertTrue(buys)
        buy_t = buys[-1]["time"]
        cut = next(i for i, c in enumerate(full) if c["time"] == buy_t)

        # Market "now" = one bar before the BUY bar closes -> creating the alert arms it, fires nothing
        CANDLES["data"] = full[:cut + 1]
        real_time = time.time
        alerts_mod.time.time = lambda: buy_t + 5            # BUY bar still forming
        try:
            r = self.client.post("/api/alerts", headers=self.h, json={
                "symbol": "TCS", "interval": "15m", "mode": "preset", "preset": "EMA_CROSS", "action": "paper",
                "quantity": 3, "settings": {"stop_loss_pct": 1, "take_profit_pct": 2}})
            self.assertEqual(r.status_code, 200, r.text)
            aid = r.json()["alert"]["id"]
            self.assertTrue(r.json()["alert"]["armed"])
            self.assertEqual(len(self.client.get("/api/alert-events", headers=self.h).json()["events"]), 0)

            # The BUY bar closes -> the alert fires once and places the paper order with bracket legs
            with Session(engine) as s:
                a = s.get(StrategyAlert, aid)
                fired = alerts_mod.run_alert(s, a, now=buy_t + STEP + 5)
                self.assertEqual(fired, 1)
                ev = s.exec(select(AlertEvent).where(AlertEvent.alert_id == aid)).one()
                self.assertEqual(ev.action, "BUY")
                self.assertTrue(ev.order_status.startswith("placed"), ev.order_status)
                # Running again on the same closed bar never fires twice
                self.assertEqual(alerts_mod.run_alert(s, a, now=buy_t + STEP + 30), 0)
            orders = self.client.get("/api/orders", headers=self.h).json()
            self.assertEqual(sorted(o["category"] for o in orders), ["LIMIT", "MARKET", "SL"])

            # Server "asleep" for a long time, then wakes: old signals are logged as missed, never traded
            CANDLES["data"] = full
            with Session(engine) as s:
                a = s.get(StrategyAlert, aid)
                n_orders = len(self.client.get("/api/orders", headers=self.h).json())
                alerts_mod.run_alert(s, a, now=full[-1]["time"] + STEP + 5)
                stale = s.exec(select(AlertEvent).where(AlertEvent.alert_id == aid,
                                                        AlertEvent.order_status.like("skipped: signal is old%"))).all()
            self.assertTrue(stale, "catch-up signals should be marked as missed")
            new_orders = len(self.client.get("/api/orders", headers=self.h).json())
            fresh = [e for e in self.client.get("/api/alert-events", headers=self.h).json()["events"]
                     if e["order_status"].startswith("placed") and e["id"] != ev.id]
            self.assertEqual(new_orders - n_orders, sum(2 if "SL" in e["order_status"] else 0 for e in fresh) + len(fresh))
        finally:
            alerts_mod.time.time = real_time
            CANDLES["data"] = full

        feed = self.client.get("/api/alert-events", headers=self.h).json()
        self.assertGreaterEqual(len(feed["events"]), 1)
        self.client.post("/api/alert-events/read", headers=self.h)
        self.assertEqual(self.client.get("/api/alert-events", headers=self.h).json()["unread"], 0)
        self.assertEqual(self.client.delete(f"/api/alerts/{aid}", headers=self.h).status_code, 200)


if __name__ == "__main__":
    unittest.main()
