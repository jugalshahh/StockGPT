"""Regression tests for production issues found in the server logs (offline; no network):

* live prices used yfinance's deprecated Ticker.fast_info, one request per symbol (8,000+ warnings in two days)
  -> batched quotes via yahoo_quotes.py, with a chart-history fallback and a real previous close
* TATAMOTORS.NS returned 404 after NSE renamed the scrip to TMPV -> central rename map
* a publisher's malformed RSS (bare '&') dropped the whole feed -> lenient feed parsing
* every news source logged every failed attempt during network blips -> one retry, throttled warnings
"""
import asyncio
import os
import time
import unittest
from unittest import mock

os.environ.setdefault("DISABLE_NEWS_REFRESH", "1")

import indices  # noqa: E402
import news_connectors as nc  # noqa: E402
import yahoo_quotes  # noqa: E402
from market_data import MarketDataProvider  # noqa: E402


class SymbolRenameTests(unittest.TestCase):
    def test_tatamotors_maps_to_tmpv_everywhere(self):
        self.assertEqual(indices.current_symbol("TATAMOTORS"), "TMPV")
        self.assertEqual(indices.current_symbol("tatamotors.ns"), "TMPV")
        self.assertEqual(indices.yahoo_ticker("TATAMOTORS"), "TMPV.NS")
        self.assertEqual(indices.yahoo_ticker("RELIANCE"), "RELIANCE.NS")
        self.assertEqual(indices.yahoo_ticker("NIFTY50"), indices.INDICES["NIFTY50"]["yahoo"])
        md = MarketDataProvider()
        self.assertEqual(md._normalize_symbol("TATAMOTORS"), "TMPV")
        self.assertEqual(md._normalize_symbol("infy.ns"), "INFY")


class FeedParsingTests(unittest.TestCase):
    def test_bare_ampersand_and_control_chars_are_repaired(self):
        bad = (b'<?xml version="1.0"?><rss><channel><item><title>M&M profit up & sales \x01rise</title>'
               b'<link>https://x.com/a?b=1&c=2</link></item></channel></rss>')
        root = nc.parse_feed_xml(bad)
        self.assertEqual(root.find(".//title").text, "M&M profit up & sales rise")
        self.assertEqual(root.find(".//link").text, "https://x.com/a?b=1&c=2")

    def test_valid_entities_untouched(self):
        root = nc.parse_feed_xml(b"<rss><item><title>A &amp; B &#38; C &lt;D&gt;</title></item></rss>")
        self.assertEqual(root.find(".//title").text, "A & B & C <D>")

    def test_retry_once_on_timeout_only(self):
        calls = []

        class S:
            def get(self, url, **kw):
                calls.append(url)
                if len(calls) == 1:
                    raise nc.requests.Timeout("slow")
                return "ok"
        with mock.patch.object(nc, "RETRY_PAUSE", 0):
            self.assertEqual(nc.get_with_retry(S(), "u", timeout=1), "ok")
        self.assertEqual(len(calls), 2)

    def test_warnings_are_throttled_per_source(self):
        nc._last_warned.clear()
        with mock.patch.object(nc.logger, "warning") as w:
            for _ in range(5):
                nc.warn_throttled("SRC_A", "down")
            nc.warn_throttled("SRC_B", "down")
        self.assertEqual(w.call_count, 2)


class _FakeYf:
    """Stands in for yfinance.data.YfData: records requests, answers from a dict."""
    def __init__(self, book, fail=None):
        self.book, self.fail, self.calls = book, fail, []

    def get_raw_json(self, url, params=None, timeout=None):
        syms = params["symbols"].split(",")
        self.calls.append(syms)
        if self.fail:
            raise self.fail
        return {"quoteResponse": {"result": [self.book[s] for s in syms if s in self.book]}}


def _q(sym, price, prev):
    return {"symbol": sym, "regularMarketPrice": price, "regularMarketPreviousClose": prev, "regularMarketOpen": prev,
            "regularMarketDayHigh": price + 1, "regularMarketDayLow": prev - 1, "regularMarketVolume": 1000,
            "regularMarketTime": int(time.time())}


class BatchedQuoteTests(unittest.TestCase):
    def setUp(self):
        yahoo_quotes._state["backoff_until"] = 0.0

    def _patch(self, fake):
        return mock.patch("yfinance.data.YfData", return_value=fake)

    def test_many_symbols_one_request_per_batch(self):
        book = {f"S{i}.NS": _q(f"S{i}.NS", 100 + i, 99) for i in range(320)}
        fake = _FakeYf(book)
        with self._patch(fake):
            res = yahoo_quotes.fetch(list(book))
        self.assertEqual(len(res), 320)
        self.assertEqual(len(fake.calls), 3)                       # 150 + 150 + 20
        self.assertTrue(all(len(c) <= yahoo_quotes.BATCH for c in fake.calls))

    def test_throttling_backs_off(self):
        fake = _FakeYf({}, fail=RuntimeError("429 Too Many Requests"))
        with self._patch(fake):
            with self.assertRaises(yahoo_quotes.QuotesUnavailable):
                yahoo_quotes.fetch(["A.NS"])
            with self.assertRaises(yahoo_quotes.QuotesUnavailable):
                yahoo_quotes.fetch(["A.NS"])                       # second call doesn't even hit Yahoo
        self.assertEqual(len(fake.calls), 1)

    def test_get_live_quotes_batches_and_caches(self):
        md = MarketDataProvider()
        book = {"RELIANCE.NS": _q("RELIANCE.NS", 1235.0, 1230.0), "TMPV.NS": _q("TMPV.NS", 410.0, 400.0)}
        fake = _FakeYf(book)
        with self._patch(fake), mock.patch.object(md, "_history_quote_fields", return_value={}) as hist:
            out = md.get_live_quotes(["RELIANCE", "TATAMOTORS", "UNKNOWNXYZ"])
            self.assertEqual(out["RELIANCE"]["ltp"], 1235.0)
            self.assertEqual(out["RELIANCE"]["change_percent"], round(5 / 1230 * 100, 2))
            self.assertEqual(out["TMPV"]["ltp"], 410.0)                 # old symbol served by the renamed ticker
            self.assertTrue(out["UNKNOWNXYZ"].get("price_unavailable"))  # never a made-up tradable price
            n = len(fake.calls)
            md.get_live_quotes(["RELIANCE", "TMPV"])                    # fresh cache: no new request
            self.assertEqual(len(fake.calls), n)
        self.assertEqual(fake.calls[0], ["RELIANCE.NS", "TMPV.NS", "UNKNOWNXYZ.NS"])
        hist.assert_called()                                            # fallback only for the missing symbol

    def test_history_fallback_uses_previous_session_close(self):
        import pandas as pd
        md = MarketDataProvider()
        df = pd.DataFrame({"Open": [98.0, 101.0], "High": [100.0, 103.0], "Low": [97.0, 100.0],
                           "Close": [99.0, 102.0], "Volume": [10, 20]})
        with mock.patch("yfinance.Ticker") as T:
            T.return_value.history.return_value = df
            f = md._history_quote_fields("INFY")
        self.assertEqual((f["ltp"], f["prev_close"], f["volume"]), (102.0, 99.0, 20))

    def test_streamer_batch_never_raises(self):
        import streamer
        with mock.patch.object(streamer.market_data, "get_live_quotes", side_effect=RuntimeError("boom")):
            self.assertEqual(asyncio.run(streamer._batch_quotes(["A", "B"])), {})


if __name__ == "__main__":
    unittest.main()
