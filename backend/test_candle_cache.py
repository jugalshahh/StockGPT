"""Candle cache: cold fetch, TTL hits, incremental top-up, stale-while-revalidate, single-flight, synthetic data.
Run in its OWN process: python -m unittest test_candle_cache"""
import os
import sys
import tempfile
import threading
import time
import unittest

if "models" in sys.modules:
    raise unittest.SkipTest("Run test_candle_cache in a separate process")

_TMP = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(_TMP, 'cc.db')}".replace("\\", "/")

from market_data import market_data  # noqa: E402
from models import create_db_and_tables  # noqa: E402
import candle_store  # noqa: E402

create_db_and_tables()
CALLS = []
BASE = (int(time.time()) // 300 - 200) * 300          # recent bars (the store prunes anything older than its retention)


def bars(start, n, step=300, px=100.0):
    return [{"time": start + i * step, "open": px, "high": px, "low": px, "close": px + i, "volume": 1} for i in range(n)]


def fake_yahoo(sym, interval, period):
    CALLS.append((sym, interval, period))
    time.sleep(0.05)
    market_data._last_candles_synthetic = False
    if period in ("5d", "1d"):                       # incremental window: last 3 bars, newest one updated
        return bars(BASE + 97 * 300, 4, px=200.0)
    return bars(BASE, 100)


market_data._fetch_yahoo_candles = fake_yahoo


class CandleCacheTest(unittest.TestCase):
    def setUp(self):
        market_data._candle_cache = {}
        CALLS.clear()

    def test_cold_then_cached(self):
        a = market_data.get_historical_candles("TCS", "5m", "60d")
        self.assertEqual(len(a), 100)
        b = market_data.get_historical_candles("TCS", "5m", "60d")
        self.assertEqual(a, b)
        self.assertEqual(len(CALLS), 1)                # second call served from memory
        time.sleep(0.3)                                 # background DB write
        self.assertEqual(len(candle_store.load("TCS", "5m")), 100)

    def test_expired_cache_tops_up_with_short_window(self):
        market_data.get_historical_candles("INFY", "5m", "60d")
        key = ("INFY", "5m", "60d")
        market_data._candle_cache[key] = (0, market_data._candle_cache[key][1])   # expire it
        c = market_data.get_historical_candles("INFY", "5m", "60d")
        self.assertEqual(CALLS[-1][2], "5d")            # not a 60-day re-download
        self.assertEqual(len(c), 101)                   # 97 old bars + 4 fresh (one new)
        self.assertEqual(c[-1]["close"], 203.0)         # fresh values win
        self.assertEqual(len({x["time"] for x in c}), len(c))
        self.assertEqual([x["time"] for x in c], sorted(x["time"] for x in c))

    def test_allow_stale_returns_instantly_and_refreshes_in_background(self):
        market_data.get_historical_candles("SBIN", "1h", "730d")
        key = ("SBIN", "1h", "730d")
        old = market_data._candle_cache[key][1]
        market_data._candle_cache[key] = (0, old)
        t0 = time.time()
        c = market_data.get_historical_candles("SBIN", "1h", "730d", allow_stale=True)
        self.assertLess(time.time() - t0, 0.03)         # did not wait for Yahoo
        self.assertEqual(c, old)
        time.sleep(0.3)
        self.assertGreater(market_data._candle_cache[key][0], 0)       # refreshed behind the scenes
        self.assertEqual(market_data._candle_cache[key][1][-1]["close"], 203.0)

    def test_concurrent_cold_requests_share_one_download(self):
        out = []
        ts = [threading.Thread(target=lambda: out.append(market_data.get_historical_candles("ITC", "15m", "60d"))) for _ in range(5)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len([c for c in CALLS if c[0] == "ITC"]), 1)
        self.assertTrue(all(len(o) == 100 for o in out))

    def test_synthetic_candles_are_never_cached(self):
        def synthetic(sym, interval, period):
            CALLS.append((sym, interval, period))
            market_data._last_candles_synthetic = True
            return bars(5, 10)
        orig = market_data._fetch_yahoo_candles
        market_data._fetch_yahoo_candles = synthetic
        try:
            market_data.get_historical_candles("ZZZ", "1d", "5y")
            self.assertTrue(market_data._last_candles_synthetic)
            self.assertNotIn(("ZZZ", "1d", "5y"), market_data._candle_cache)
        finally:
            market_data._fetch_yahoo_candles = orig


if __name__ == "__main__":
    unittest.main()
