"""Live screener: indicator formulas (checked against published reference values), table maths, filters, quotes."""
import contextlib
import math
import unittest

import numpy as np
import pandas as pd

import screener_indicators as si
import screener_live as sl


class approx:                                    # tiny stand-in for pytest.approx (CI runs plain unittest)
    def __init__(self, v, rel=1e-6, abs=1e-9):
        self.v, self.rel, self.abs = float(v), rel, abs

    def __eq__(self, other):
        return other is not None and math.isclose(float(other), self.v, rel_tol=self.rel, abs_tol=self.abs)

    def __repr__(self):
        return f"approx({self.v})"


@contextlib.contextmanager
def raises(exc):
    try:
        yield
    except exc:
        return
    raise AssertionError(f"{exc.__name__} not raised")


def col(values):
    return np.asarray(values, dtype=float).reshape(-1, 1)


# ------------------------------------------------------------------ indicators

def naive_rsi(closes, n=14):
    ch = np.diff(closes)
    g, l_ = np.maximum(ch, 0), np.maximum(-ch, 0)
    ag, al = g[:n].mean(), l_[:n].mean()
    out = [100 - 100 / (1 + ag / al)]
    for i in range(n, len(ch)):
        ag = (ag * (n - 1) + g[i]) / n
        al = (al * (n - 1) + l_[i]) / n
        out.append(100 - 100 / (1 + ag / al))
    return out


def test_rsi_matches_wilders_reference_values():
    # StockCharts' worked RSI(14) example (Wilder smoothing seeded with the simple average, as Pine's ta.rma).
    # Their table rounds the averages to 2 decimals, so it reads ~0.07 higher than the exact values.
    closes = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61, 46.28, 46.28,
              46.00, 46.03, 46.41, 46.22, 45.64]
    r = si.rsi(col(closes), 14)[:, 0]
    assert np.isnan(r[13])
    assert np.allclose(r[14:], naive_rsi(np.array(closes)), atol=1e-9)
    for got, published in zip(r[14:], (70.53, 66.32, 66.55, 69.41, 66.36, 57.97)):
        assert got == approx(published, abs=0.1)


def test_ema_is_seeded_with_sma_like_pine():
    x = col([1, 2, 3, 4, 5, 6, 7, 8])
    e = si.seeded_ema(x, 3)[:, 0]
    assert np.isnan(e[1]) and e[2] == approx(2.0)            # SMA of the first 3 values
    a = 2 / 4
    assert e[3] == approx(a * 4 + (1 - a) * 2.0)
    assert e[7] == approx(7.0)                                   # linear series: EMA lags by (n-1)/2


def test_ema_handles_late_listing_per_column():
    x = np.array([[1, np.nan], [2, np.nan], [3, 10], [4, 11], [5, 12]], dtype=float)
    e = si.seeded_ema(x, 2)
    assert e[1, 0] == approx(1.5) and np.isnan(e[2, 1]) and e[3, 1] == approx(10.5)


def test_macd_and_crossover_age():
    rng = np.random.default_rng(1)
    c = col(100 + np.cumsum(rng.normal(0, 1, 300)))
    line, sig, hist = si.macd(c)
    assert np.allclose(hist[-50:], (line - sig)[-50:])
    ema12, ema26 = si.seeded_ema(c, 12), si.seeded_ema(c, 26)
    assert line[-1, 0] == approx(ema12[-1, 0] - ema26[-1, 0])

    a = col([1, 1, 1, 3, 3, 3, 3])
    b = col([2, 2, 2, 2, 2, 2, 2])
    assert si.bars_since_cross(a, b, up=True)[0] == 3                 # crossed on bar 3, now bar 6
    assert np.isnan(si.bars_since_cross(a, b, up=False)[0])
    assert np.isnan(si.bars_since_cross(b, a, up=True)[0])            # b is below a now


def test_stochastic_bollinger_and_atr_basics():
    h = col(np.arange(1, 31) + 1.0)
    l_ = col(np.arange(1, 31) - 1.0)
    c = col(np.arange(1, 31) + 0.0)
    k, d = si.stochastic(h, l_, c)
    # 14-bar window: hh = c + 1, ll = c - 14 -> raw %K = 14/15 on every bar
    assert k[-1, 0] == approx(100 * 14 / 15)
    tr = si.true_range(h, l_, c)
    assert tr[0, 0] == approx(2.0) and tr[-1, 0] == approx(2.0)
    assert si.rma(tr, 14)[-1, 0] == approx(2.0)
    sd = si.stdev(c, 20)[-1, 0]
    assert sd == approx(np.std(np.arange(11, 31), ddof=0))


def test_wma_and_hma_shapes():
    x = col([1, 2, 3, 4, 5])
    w = si.wma(x, 3)[:, 0]
    assert np.isnan(w[1]) and w[2] == approx((1 * 1 + 2 * 2 + 3 * 3) / 6)


def test_ratings_label_bands():
    assert si.rating_label(0.6) == "Strong buy"
    assert si.rating_label(0.2) == "Buy"
    assert si.rating_label(0.0) == "Neutral"
    assert si.rating_label(-0.3) == "Sell"
    assert si.rating_label(-0.9) == "Strong sell"
    assert si.rating_label(float("nan")) == ""


# ------------------------------------------------------------------ table maths

def frames_for(closes_by_sym, start="2024-01-01", vol=1000.0):
    dates = pd.bdate_range(start, periods=len(next(iter(closes_by_sym.values()))))
    close = pd.DataFrame(closes_by_sym, index=dates, dtype=float)
    return {"open": close * 0.99, "high": close * 1.01, "low": close * 0.98, "close": close,
            "volume": pd.DataFrame(vol, index=dates, columns=close.columns)}


def test_compute_table_market_data_and_performance():
    n = 300
    closes = {"UP": list(np.linspace(100, 200, n)), "FLAT": [50.0] * n}
    fr = frames_for(closes)
    fr["volume"].iloc[-1, 0] = 3000.0                                 # 3x the usual volume today
    t = sl.compute_table(fr)
    up = t["UP"]
    assert up["price"] == approx(200.0)
    assert up["prev_close"] == approx(closes["UP"][-2], rel=1e-3)
    assert up["chg_pct"] == approx((200 / closes["UP"][-2] - 1) * 100, rel=1e-3)
    assert up["gap_pct"] == approx((200 * 0.99 / closes["UP"][-2] - 1) * 100, rel=1e-3)
    assert up["rel_vol"] == approx(3.0)
    assert up["turnover_cr"] == approx(200 * 3000 / 1e7, rel=1e-3)
    assert up["new_high_52w"] is True and t["FLAT"]["new_high_52w"] is False
    assert up["from_high_pct"] == approx((1 - 200 / (200 * 1.01)) * 100, rel=1e-3)
    dates = fr["close"].index
    ref = dates[dates.searchsorted(dates[-1] - pd.Timedelta(days=7), side="right") - 1]
    assert up["perf_1w"] == approx((200 / fr["close"].loc[ref, "UP"] - 1) * 100, rel=1e-3)
    assert t["FLAT"]["perf_1m"] == approx(0.0)
    assert up["rsi_14"] == approx(100.0)                       # only gains
    assert up["rating_ma"] > 0.9 and up["rating_ma_label"] == "Strong buy"
    assert up["sma_200"] < up["price"]
    assert up["_prev"]["price"] == approx(closes["UP"][-2], rel=1e-4)
    assert up["last_trade_date"] == dates[-1].date().isoformat()


def test_compute_table_stock_that_did_not_trade_today_keeps_its_last_day():
    fr = frames_for({"A": [10.0, 11.0, 12.0, 13.0], "B": [20.0, 21.0, 22.0, 23.0]})
    for k in fr:
        fr[k].iloc[-1, 1] = np.nan                                     # B has no bar today
    t = sl.compute_table(fr)
    assert t["B"]["price"] == 22.0 and t["B"]["prev_close"] == 21.0
    assert t["B"]["chg_pct"] == approx((22 / 21 - 1) * 100, rel=1e-3)
    assert t["B"]["last_trade_date"] != t["A"]["last_trade_date"]


# ------------------------------------------------------------------ quotes and merging

def test_parse_quotes_and_merge_into_history():
    ts = int(pd.Timestamp("2026-12-22 10:00", tz="Asia/Kolkata").timestamp())
    res = [{"symbol": "RELIANCE.NS", "regularMarketPrice": 1500.5, "regularMarketOpen": 1490, "regularMarketDayHigh": 1510,
            "regularMarketDayLow": 1485, "regularMarketVolume": 123456, "regularMarketPreviousClose": 1480,
            "regularMarketTime": ts, "marketCap": 2.03e13, "sharesOutstanding": 1.35e10, "averageAnalystRating": "1.9 - Buy"},
           {"symbol": "UNKNOWN.NS", "regularMarketPrice": 1.0, "regularMarketTime": ts},
           {"symbol": "TCS.NS", "regularMarketPrice": None, "regularMarketTime": ts}]
    bars, extra = sl.parse_quotes(res, {"RELIANCE.NS": "RELIANCE", "TCS.NS": "TCS"})
    assert set(bars) == {"RELIANCE"}
    b = bars["RELIANCE"]
    assert b["date"] == "2026-12-22" and b["close"] == 1500.5 and b["volume"] == 123456
    assert extra["RELIANCE"]["q_analyst"] == "Buy" and extra["RELIANCE"]["q_market_cap_cr"] == approx(2.03e6)
    fresh = sl.bars_to_frames(bars)
    hist = frames_for({"RELIANCE": [1400.0, 1450.0, 1480.0]}, start="2026-12-17")
    merged = sl.merge_frames(hist, fresh)
    assert merged["close"].index[-1] == pd.Timestamp("2026-12-22")
    assert merged["close"]["RELIANCE"].iloc[-1] == 1500.5 and merged["close"]["RELIANCE"].iloc[-2] == 1480.0


def test_merge_frames_keeps_history_where_fresh_is_missing():
    base = frames_for({"A": [1.0, 2.0, 3.0], "B": [5.0, 6.0, 7.0]})
    fresh = {k: v.iloc[-1:].copy() for k, v in base.items()}
    fresh["close"].iloc[0, 0] = 3.5
    fresh["close"].iloc[0, 1] = np.nan
    m = sl.merge_frames(base, fresh)
    assert m["close"]["A"].iloc[-1] == 3.5 and m["close"]["B"].iloc[-1] == 7.0


# ------------------------------------------------------------------ market cap buckets, sectors, fundamentals

def test_cap_ranks_and_buckets():
    caps = {f"S{i}": float(1000 - i) for i in range(600)}
    caps["NOCAP"] = None
    r = sl.cap_ranks(caps)
    assert r["S0"] == 1 and r["S99"] == 100 and "NOCAP" not in r
    assert sl.bucket_for_rank(r["S99"]) == "Large cap"
    assert sl.bucket_for_rank(r["S100"]) == "Mid cap"
    assert sl.bucket_for_rank(r["S250"]) == "Small cap"
    assert sl.bucket_for_rank(r["S500"]) == "Micro cap"
    assert sl.bucket_for_rank(None) == ""


def test_nse_sector_mapping():
    assert sl.nse_sector("Banks - Regional", "Financial Services") == "Financial Services"
    assert sl.nse_sector("Auto Parts", "Consumer Cyclical") == "Automobile and Auto Components"
    assert sl.nse_sector("Information Technology Services", "Technology") == "Information Technology"
    assert sl.nse_sector("Building Materials", "Basic Materials") == "Construction Materials"
    assert sl.nse_sector("", "Technology") == "Information Technology"
    assert sl.nse_sector("", "Capital Goods") == "Capital Goods"


def test_merge_fundamentals_rebases_on_live_price():
    row = {"symbol": "X", "price": 200.0}
    f = {"eps": 10.0, "book_value": 50.0, "pe": 18.0, "market_cap_cr": 1800.0, "price": 180.0, "revenue_cr": 900.0,
         "roe": 21.5, "industry": "Auto Parts", "_extra": {"dividend_rate": 4.0, "total_debt_cr": 100.0,
                                                             "total_cash_cr": 40.0, "target_price": 250.0}}
    sl.merge_fundamentals(row, f)
    assert row["pe"] == approx(20.0) and row["pb"] == approx(4.0)
    assert row["dividend_yield"] == approx(2.0) and row["earnings_yield"] == approx(5.0)
    assert row["market_cap_cr"] == approx(2000.0)              # shares implied from snapshot x live price
    assert row["ps"] == approx(2000 / 900, rel=1e-3)
    assert row["net_debt_cr"] == 60.0 and row["enterprise_value_cr"] == approx(2060.0)
    assert row["target_upside_pct"] == approx(25.0)
    assert row["roe"] == 21.5


def test_merge_fundamentals_falls_back_to_quote_fields_and_loss_makers_have_no_pe():
    row = {"symbol": "Y", "price": 50.0}
    sl.merge_fundamentals(row, None, {"q_shares": 2e7, "q_eps": -3.0, "q_book": 25.0, "q_analyst": "Buy"})
    assert row["market_cap_cr"] == approx(100.0) and row["pe"] is None and row["pb"] == approx(2.0)
    assert row["analyst_rating"] == "Buy"


# ------------------------------------------------------------------ filtering

ROWS = [
    {"symbol": "AAA", "name": "Alpha", "sector": "IT", "indices": ["Nifty 50"], "cap_bucket": "Large cap", "chg_pct": 5.2,
     "price": 110.0, "sma_50": 100.0, "rsi_14": 72.0, "pe": 30.0, "patterns": ["Doji"], "new_high_52w": True,
     "_prev": {"price": 98.0, "sma_50": 99.0, "rsi_14": 68.0}},
    {"symbol": "BBB", "name": "Beta", "sector": "Banks", "indices": ["Nifty Midcap 150"], "cap_bucket": "Mid cap",
     "chg_pct": -3.1, "price": 90.0, "sma_50": 95.0, "rsi_14": 28.0, "pe": None, "patterns": [], "new_high_52w": False,
     "_prev": {"price": 96.0, "sma_50": 95.5, "rsi_14": 33.0}},
    {"symbol": "CCC", "name": "Gamma", "sector": "IT", "indices": [], "cap_bucket": "Micro cap", "chg_pct": 0.4,
     "price": 20.0, "sma_50": None, "rsi_14": 50.0, "pe": 12.0, "patterns": ["Hammer", "Doji"], "new_high_52w": False,
     "_prev": {"price": 19.9, "rsi_14": 49.0}},
]


def syms(res):
    return [r["symbol"] for r in res]


def test_sort_by_todays_change_both_ways():
    assert syms(sl.apply_screen(ROWS, [], sort="chg_pct", order="desc")) == ["AAA", "CCC", "BBB"]
    assert syms(sl.apply_screen(ROWS, [], sort="chg_pct", order="asc")) == ["BBB", "CCC", "AAA"]
    assert syms(sl.apply_screen(ROWS, [], sort="pe", order="asc"))[-1] == "BBB"      # missing value last


def test_numeric_filters_exclude_missing_values():
    assert set(syms(sl.apply_screen(ROWS, [{"field": "chg_pct", "op": "gt", "value": 0}]))) == {"AAA", "CCC"}
    assert syms(sl.apply_screen(ROWS, [{"field": "pe", "op": "between", "value": 25, "value2": 10}])) == ["CCC"]
    assert syms(sl.apply_screen(ROWS, [{"field": "pe", "op": "lt", "value": 100}], sort="symbol", order="asc")) == ["AAA", "CCC"]


def test_field_comparisons_and_crossings():
    above = sl.apply_screen(ROWS, [{"field": "price", "op": "above", "ref": "sma_50"}])
    assert syms(above) == ["AAA"]
    above5 = sl.apply_screen(ROWS, [{"field": "price", "op": "above", "ref": "sma_50", "value": 15}])
    assert syms(above5) == []                                          # 110 is not 15% above 100
    cross_up = sl.apply_screen(ROWS, [{"field": "price", "op": "crosses_above", "ref": "sma_50"}])
    assert syms(cross_up) == ["AAA"]
    cross_dn = sl.apply_screen(ROWS, [{"field": "price", "op": "crosses_below", "ref": "sma_50"}])
    assert syms(cross_dn) == ["BBB"]
    rsi_up70 = sl.apply_screen(ROWS, [{"field": "rsi_14", "op": "crosses_above", "value": 70}])
    assert syms(rsi_up70) == ["AAA"]
    rsi_dn30 = sl.apply_screen(ROWS, [{"field": "rsi_14", "op": "crosses_below", "value": 30}])
    assert syms(rsi_dn30) == ["BBB"]


def test_lists_booleans_and_groups():
    assert syms(sl.apply_screen(ROWS, [{"field": "patterns", "op": "in", "values": ["Hammer"]}])) == ["CCC"]
    assert set(syms(sl.apply_screen(ROWS, [{"field": "patterns", "op": "in", "values": ["Doji"]}]))) == {"AAA", "CCC"}
    assert syms(sl.apply_screen(ROWS, [{"field": "new_high_52w", "op": "is_true"}])) == ["AAA"]
    assert syms(sl.apply_screen(ROWS, [], indices=["Nifty 50", "Nifty Midcap 150"], sort="symbol", order="asc")) == ["AAA", "BBB"]
    assert syms(sl.apply_screen(ROWS, [], buckets=["Micro cap"])) == ["CCC"]
    assert set(syms(sl.apply_screen(ROWS, [], sectors=["IT"]))) == {"AAA", "CCC"}
    assert syms(sl.apply_screen(ROWS, [], symbols=["bbb"])) == ["BBB"]
    assert syms(sl.apply_screen(ROWS, [], q="gam")) == ["CCC"]


def test_bad_filters_are_rejected():
    with raises(sl.ScreenerError):
        sl.apply_screen(ROWS, [{"field": "nope", "op": "gt", "value": 1}])
    with raises(sl.ScreenerError):
        sl.apply_screen(ROWS, [{"field": "pe", "op": "between", "value": 1}])
    with raises(sl.ScreenerError):
        sl.apply_screen(ROWS, [{"field": "pe", "op": "crosses_above", "ref": "price"}])
    with raises(sl.ScreenerError):
        sl.apply_screen(ROWS, [], sort="nope")


def test_field_catalogue_is_consistent():
    for k, (label, unit, group, kind) in sl.F.items():
        assert label and group and kind in {"num", "pct", "cr", "vol", "int", "text", "bool", "list", "date"}, k
    assert sl.SERIES_FIELDS <= set(sl.F)
    assert not math.isnan(sl._clean(1.23456)) and sl._clean(float("nan")) is None


def test_nan_reductions_never_warn_and_skip_empty_columns():
    import warnings
    a = np.array([[1.0, np.nan, np.nan], [3.0, np.nan, 2.0], [2.0, np.nan, np.nan]])
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        mx, mn, me, sd = si.nanmax0(a), si.nanmin0(a), si.nanmean0(a), si.nanstd0(a)
    assert mx[0] == 3.0 and np.isnan(mx[1]) and mx[2] == 2.0
    assert mn[0] == 1.0 and np.isnan(mn[1])
    assert me[0] == approx(2.0) and np.isnan(me[1]) and me[2] == approx(2.0)
    assert sd[0] == approx(np.std([1.0, 3.0, 2.0])) and np.isnan(sd[1]) and np.isnan(sd[2])   # < 2 values -> NaN


def test_fundamentals_reread_only_after_a_write():
    import sys
    import types
    fake = types.ModuleType("fundamentals")
    fake.LAST_WRITE = {"ts": 100.0}
    saved = sys.modules.get("fundamentals")
    sys.modules["fundamentals"] = fake
    try:
        assert sl.fundamentals_changed_since(50.0) is True
        assert sl.fundamentals_changed_since(150.0) is False
    finally:
        if saved is not None:
            sys.modules["fundamentals"] = saved
        else:
            del sys.modules["fundamentals"]


def test_history_download_stops_when_yahoo_throttles():
    """A throttled history download must stop (so live quotes keep working) instead of hammering Yahoo."""
    import sys
    import types
    calls = []

    def fake_download(tickers, **kw):
        calls.append(len(tickers))
        return pd.DataFrame()                   # throttled: every ticker comes back empty

    saved = sys.modules.get("yfinance")
    sys.modules["yfinance"] = types.SimpleNamespace(download=fake_download)
    sl.LAST_THROTTLE["at"] = 0.0
    try:
        syms = [f"S{i}" for i in range(50)]
        assert sl.download(syms, period="5d", batch=10, pause=0, stop_on_throttle=True) == {}
        assert calls == [10]                    # stopped after the first empty batch
        assert sl.yahoo_busy()
        calls.clear()
        sl.download(syms, period="5d", batch=10, pause=0)
        assert calls == [10] * 5                # without the flag it still goes through every batch
    finally:
        sl.LAST_THROTTLE["at"] = 0.0
        if saved is not None:
            sys.modules["yfinance"] = saved
        else:
            del sys.modules["yfinance"]


class ScreenerLiveTests(unittest.TestCase):
    pass


for _name, _fn in list(globals().items()):
    if _name.startswith("test_") and callable(_fn):
        setattr(ScreenerLiveTests, _name, staticmethod(_fn))

if __name__ == "__main__":
    unittest.main()
