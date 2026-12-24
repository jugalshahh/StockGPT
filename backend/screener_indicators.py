"""
Vectorised technical indicators for the live screener.

Every function takes 2-D float arrays shaped (bars, stocks): one column per stock, oldest bar first, NaN before a
stock's first bar. Formulas follow TradingView's Pine built-ins so the screener matches what a chart shows:

* ta.ema / ta.rma start from the simple average of the first `n` values (not from the first value), then recurse
  with alpha = 2/(n+1) (EMA) or 1/n (RMA, Wilder's smoothing used by RSI, ATR and ADX).
* ta.stdev is the population standard deviation (ddof=0), as used by Bollinger Bands.
* CCI uses the mean absolute deviation of the typical price (hlc3).

Pure numpy/pandas, no network: unit-tested in test_screener_live.py.
"""
from typing import Dict, Tuple

import numpy as np
import pandas as pd

LABELS = ((-1.01, -0.5, "Strong sell"), (-0.5, -0.1, "Sell"), (-0.1, 0.1, "Neutral"), (0.1, 0.5, "Buy"),
          (0.5, 1.01, "Strong buy"))


# NaN-aware column reductions that never warn. numpy's nanmax/nanmean emit RuntimeWarnings on all-NaN columns (new
# listings, suspended stocks), and warnings.catch_warnings() is not thread-safe, so suppressing them from a
# background thread doesn't work reliably; these return NaN for empty columns instead.
def nanmax0(a: np.ndarray) -> np.ndarray:
    ok = ~np.isnan(a)
    r = np.where(ok, a, -np.inf).max(axis=0)
    return np.where(ok.any(axis=0), r, np.nan)


def nanmin0(a: np.ndarray) -> np.ndarray:
    ok = ~np.isnan(a)
    r = np.where(ok, a, np.inf).min(axis=0)
    return np.where(ok.any(axis=0), r, np.nan)


def nanmean0(a: np.ndarray) -> np.ndarray:
    ok = ~np.isnan(a)
    n = ok.sum(axis=0)
    s = np.where(ok, a, 0.0).sum(axis=0)
    return np.where(n > 0, s / np.maximum(n, 1), np.nan)


def nanstd0(a: np.ndarray) -> np.ndarray:
    """Population standard deviation per column ignoring NaN; NaN when fewer than 2 values."""
    ok = ~np.isnan(a)
    n = ok.sum(axis=0)
    mean = nanmean0(a)
    dev = np.where(ok, a - mean, 0.0)
    var = (dev * dev).sum(axis=0) / np.maximum(n, 1)
    return np.where(n >= 2, np.sqrt(var), np.nan)


def seeded_ema(x: np.ndarray, n: int, alpha: float = None) -> np.ndarray:
    """Pine's ta.ema (alpha=2/(n+1)) or ta.rma (alpha=1/n): seeded with the SMA of the first n valid values."""
    x = np.asarray(x, dtype=float)
    alpha = 2.0 / (n + 1) if alpha is None else alpha
    T, N = x.shape
    out = np.full((T, N), np.nan)
    cnt = np.zeros(N)
    acc = np.zeros(N)
    cur = np.full(N, np.nan)
    for t in range(T):
        xt = x[t]
        v = ~np.isnan(xt)
        cnt[v] += 1
        seeding = v & (cnt <= n)
        acc[seeding] += xt[seeding]
        just = v & (cnt == n)
        cur[just] = acc[just] / n
        run = v & (cnt > n)
        cur[run] = alpha * xt[run] + (1 - alpha) * cur[run]
        out[t] = np.where(cnt >= n, cur, np.nan)
    return out


def rma(x: np.ndarray, n: int) -> np.ndarray:
    return seeded_ema(x, n, alpha=1.0 / n)


def sma(x: np.ndarray, n: int) -> np.ndarray:
    return pd.DataFrame(x).rolling(n, min_periods=n).mean().to_numpy()


def rolling_sum(x: np.ndarray, n: int) -> np.ndarray:
    return pd.DataFrame(x).rolling(n, min_periods=n).sum().to_numpy()


def stdev(x: np.ndarray, n: int) -> np.ndarray:
    return pd.DataFrame(x).rolling(n, min_periods=n).std(ddof=0).to_numpy()


def highest(x: np.ndarray, n: int) -> np.ndarray:
    return pd.DataFrame(x).rolling(n, min_periods=n).max().to_numpy()


def lowest(x: np.ndarray, n: int) -> np.ndarray:
    return pd.DataFrame(x).rolling(n, min_periods=n).min().to_numpy()


def wma(x: np.ndarray, n: int) -> np.ndarray:
    """Linearly weighted moving average (weights 1..n, newest heaviest)."""
    x = np.asarray(x, dtype=float)
    T, N = x.shape
    out = np.full((T, N), np.nan)
    if T < n:
        return out
    w = np.arange(1, n + 1, dtype=float)
    win = np.lib.stride_tricks.sliding_window_view(x, n, axis=0)        # (T-n+1, N, n)
    out[n - 1:] = (win @ w) / w.sum()
    return out


def shift(x: np.ndarray, k: int = 1) -> np.ndarray:
    out = np.full_like(x, np.nan)
    if k < len(x):
        out[k:] = x[:-k]
    return out


def _div(a, b):
    with np.errstate(divide="ignore", invalid="ignore"):
        r = np.true_divide(a, b)
    return np.where(np.isfinite(r), r, np.nan)


def rsi(close: np.ndarray, n: int = 14) -> np.ndarray:
    ch = np.diff(close, axis=0, prepend=np.full((1, close.shape[1]), np.nan))
    up = rma(np.where(np.isnan(ch), np.nan, np.maximum(ch, 0)), n)
    dn = rma(np.where(np.isnan(ch), np.nan, np.maximum(-ch, 0)), n)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = 100 - 100 / (1 + up / dn)
    r = np.where(dn == 0, 100.0, r)
    r = np.where(up == 0, np.where(dn == 0, np.nan, 0.0), r)
    return np.where(np.isnan(up) | np.isnan(dn), np.nan, r)


def true_range(high, low, close) -> np.ndarray:
    pc = shift(close)
    tr = np.fmax(high - low, np.fmax(np.abs(high - pc), np.abs(low - pc)))
    return np.where(np.isnan(pc), high - low, tr)                     # first bar: high - low (Pine)


def macd(close, fast=12, slow=26, signal=9) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    line = seeded_ema(close, fast) - seeded_ema(close, slow)
    sig = seeded_ema(line, signal)
    return line, sig, line - sig


def dmi(high, low, close, n=14, adx_len=14):
    up = high - shift(high)
    down = shift(low) - low
    plus_dm = np.where(np.isnan(up), np.nan, np.where((up > down) & (up > 0), up, 0.0))
    minus_dm = np.where(np.isnan(down), np.nan, np.where((down > up) & (down > 0), down, 0.0))
    trur = rma(true_range(high, low, close), n)
    plus = 100 * _div(rma(plus_dm, n), trur)
    minus = 100 * _div(rma(minus_dm, n), trur)
    s = plus + minus
    dx = 100 * _div(np.abs(plus - minus), np.where(s == 0, 1, s))
    return plus, minus, rma(dx, adx_len)


def stochastic(high, low, close, n=14, smooth_k=3, smooth_d=3):
    hh, ll = highest(high, n), lowest(low, n)
    raw = 100 * _div(close - ll, hh - ll)
    k = sma(raw, smooth_k)
    return k, sma(k, smooth_d)


def stoch_rsi(close, rsi_len=14, stoch_len=14, smooth_k=3, smooth_d=3):
    r = rsi(close, rsi_len)
    hh, ll = highest(r, stoch_len), lowest(r, stoch_len)
    k = sma(100 * _div(r - ll, hh - ll), smooth_k)
    return k, sma(k, smooth_d)


def cci_last(high, low, close, n=20, last=2) -> np.ndarray:
    """CCI(20) on hlc3 for the last `last` bars only (mean deviation is costly to roll over the full history)."""
    tp = (high + low + close) / 3
    T, N = tp.shape
    out = np.full((last, N), np.nan)
    for j in range(last):
        end = T - (last - 1 - j)
        if end < n:
            continue
        win = tp[end - n:end]
        ma = win.mean(axis=0)
        md = np.abs(win - ma).mean(axis=0)
        out[j] = _div(tp[end - 1] - ma, 0.015 * md)
    return out


def aroon_last(high, low, n=25) -> Tuple[np.ndarray, np.ndarray]:
    """Aroon up/down for the latest bar: 100 * (n - bars since the n+1-bar extreme) / n."""
    T = high.shape[0]
    if T < n + 1:
        nan = np.full(high.shape[1], np.nan)
        return nan, nan
    hw, lw = high[-(n + 1):], low[-(n + 1):]
    bad = np.isnan(hw).any(axis=0) | np.isnan(lw).any(axis=0)
    # bars since the extreme, counted back from today (on ties the most recent extreme wins)
    since_h = np.argmax(np.where(np.isnan(hw), -np.inf, hw)[::-1], axis=0)
    since_l = np.argmax(np.where(np.isnan(lw), -np.inf, -lw)[::-1], axis=0)
    up = 100 * (n - since_h) / n
    dn = 100 * (n - since_l) / n
    return np.where(bad, np.nan, up), np.where(bad, np.nan, dn)


def ultimate_osc(high, low, close, a=7, b=14, c=28):
    pc = shift(close)
    lo = np.fmin(low, pc)
    hi = np.fmax(high, pc)
    bp = close - np.where(np.isnan(pc), low, lo)
    tr = np.where(np.isnan(pc), high - low, hi - lo)
    avg = lambda n: _div(rolling_sum(bp, n), rolling_sum(tr, n))   # noqa: E731
    return 100 * (4 * avg(a) + 2 * avg(b) + avg(c)) / 7


def mfi(high, low, close, volume, n=14):
    tp = (high + low + close) / 3
    ch = tp - shift(tp)
    flow = tp * volume
    pos = rolling_sum(np.where(np.isnan(ch), np.nan, np.where(ch > 0, flow, 0.0)), n)
    neg = rolling_sum(np.where(np.isnan(ch), np.nan, np.where(ch < 0, flow, 0.0)), n)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = 100 - 100 / (1 + pos / neg)
    return np.where(neg == 0, 100.0, r)


def bars_since_cross(a: np.ndarray, b, up: bool = True, lookback: int = 60) -> np.ndarray:
    """Bars since `a` last crossed above (up) / below `b`, if it is still on that side now; NaN otherwise."""
    diff = a - b
    T, N = diff.shape
    L = min(lookback, T - 1)
    if L <= 0:
        return np.full(N, np.nan)
    d = diff[-(L + 1):]
    prev, cur = d[:-1], d[1:]
    crossed = (prev <= 0) & (cur > 0) if up else (prev >= 0) & (cur < 0)
    rev = crossed[::-1]
    any_ = rev.any(axis=0)
    ago = np.argmax(rev, axis=0).astype(float)
    still = diff[-1] > 0 if up else diff[-1] < 0
    return np.where(any_ & still, ago, np.nan)


def candle_patterns(o, h, l, c, trend_ref) -> list:
    """Today's candlestick patterns per stock (simple textbook rules). trend_ref: close 5 bars ago (prior trend)."""
    o1, h1, l1, c1 = o[-1], h[-1], l[-1], c[-1]
    o0, c0 = o[-2], c[-2]
    rng = h1 - l1
    body = np.abs(c1 - o1)
    upper = h1 - np.fmax(o1, c1)
    lower = np.fmin(o1, c1) - l1
    down = c1 < trend_ref
    upt = c1 > trend_ref
    green, red = c1 > o1, c1 < o1
    prev_green, prev_red = c0 > o0, c0 < o0
    body0 = np.abs(c0 - o0)
    with np.errstate(invalid="ignore"):
        pats = [
            ("Bullish engulfing", prev_red & green & (o1 <= c0) & (c1 >= o0) & (body > body0)),
            ("Bearish engulfing", prev_green & red & (o1 >= c0) & (c1 <= o0) & (body > body0)),
            ("Hammer", (lower >= 2 * body) & (upper <= 0.3 * np.fmax(body, rng * 0.05)) & (body > 0) & down),
            ("Hanging man", (lower >= 2 * body) & (upper <= 0.3 * np.fmax(body, rng * 0.05)) & (body > 0) & upt),
            ("Inverted hammer", (upper >= 2 * body) & (lower <= 0.3 * np.fmax(body, rng * 0.05)) & (body > 0) & down),
            ("Shooting star", (upper >= 2 * body) & (lower <= 0.3 * np.fmax(body, rng * 0.05)) & (body > 0) & upt),
            ("Bullish marubozu", green & (body >= 0.95 * rng)),
            ("Bearish marubozu", red & (body >= 0.95 * rng)),
            ("Doji", (body <= 0.1 * rng)),
        ]
    out = []
    for i in range(len(c1)):
        if not (rng[i] > 0) or np.isnan(c0[i]):
            out.append([])
            continue
        out.append([name for name, m in pats if bool(m[i])])
    return out


def rating_label(v) -> str:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return ""
    for lo, hi, name in LABELS:
        if lo < v <= hi:
            return name
    return "Neutral"


def ratings(ind: Dict[str, np.ndarray], prev: Dict[str, np.ndarray], prev2: Dict[str, np.ndarray],
            price: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """TradingView-style Technical Ratings (moving averages, oscillators, summary) in [-1, 1].

    Each component votes +1 (buy), -1 (sell) or 0 and the rating is the average vote, as TradingView documents it.
    """
    def ma_vote(m):
        return np.where(np.isnan(m), np.nan, np.sign(price - m))

    votes = [ma_vote(ind[k]) for k in ("sma_10", "sma_20", "sma_30", "sma_50", "sma_100", "sma_200",
                                       "ema_10", "ema_20", "ema_30", "ema_50", "ema_100", "ema_200",
                                       "vwma_20", "hma_9")]
    lead_a, lead_b, conv, base = ind["ichi_lead_a"], ind["ichi_lead_b"], ind["ichi_conv"], ind["ichi_base"]
    ichi_buy = (price > np.fmax(lead_a, lead_b)) & (conv > base)
    ichi_sell = (price < np.fmin(lead_a, lead_b)) & (conv < base)
    votes.append(np.where(np.isnan(lead_b) | np.isnan(conv), np.nan, np.where(ichi_buy, 1, np.where(ichi_sell, -1, 0))))
    ma_stack = np.vstack(votes)

    def v(buy, sell, *needed):
        miss = np.zeros_like(price, dtype=bool)
        for x in needed:
            miss |= np.isnan(x)
        return np.where(miss, np.nan, np.where(buy, 1.0, np.where(sell, -1.0, 0.0)))

    r, rp = ind["rsi_14"], prev["rsi_14"]
    k, d, kp, dp = ind["stoch_k"], ind["stoch_d"], prev["stoch_k"], prev["stoch_d"]
    cci, ccip = ind["cci_20"], prev["cci_20"]
    adx, pdi, mdi, pdip, mdip = ind["adx_14"], ind["plus_di"], ind["minus_di"], prev["plus_di"], prev["minus_di"]
    ao, aop, aop2 = ind["ao"], prev["ao"], prev2["ao"]
    mom, momp = ind["mom_10"], prev["mom_10"]
    m, s = ind["macd"], ind["macd_signal"]
    sk, sd, skp, sdp = ind["stochrsi_k"], ind["stochrsi_d"], prev["stochrsi_k"], prev["stochrsi_d"]
    w, wp = ind["willr_14"], prev["willr_14"]
    bbp, bbpp = ind["bbp"], prev["bbp"]
    uo = ind["uo"]
    ema50 = ind["ema_50"]
    with np.errstate(invalid="ignore"):
        osc = [
            v((r < 30) & (r > rp), (r > 70) & (r < rp), r, rp),
            v((k < 20) & (d < 20) & (k > d) & (kp <= dp), (k > 80) & (d > 80) & (k < d) & (kp >= dp), k, d, kp, dp),
            v((cci < -100) & (cci > ccip), (cci > 100) & (cci < ccip), cci, ccip),
            v((adx > 20) & (pdi > mdi) & (pdip <= mdip), (adx > 20) & (pdi < mdi) & (pdip >= mdip), adx, pdi, mdi, pdip, mdip),
            v(((ao > 0) & (aop <= 0)) | ((ao > 0) & (aop < aop2) & (ao > aop)),
              ((ao < 0) & (aop >= 0)) | ((ao < 0) & (aop > aop2) & (ao < aop)), ao, aop, aop2),
            v(mom > momp, mom < momp, mom, momp),
            v(m > s, m < s, m, s),
            v((price < ema50) & (sk < 20) & (sd < 20) & (sk > sd) & (skp <= sdp),
              (price > ema50) & (sk > 80) & (sd > 80) & (sk < sd) & (skp >= sdp), sk, sd, skp, sdp, ema50),
            v((w < -80) & (w > wp), (w > -20) & (w < wp), w, wp),
            v((price > ema50) & (bbp < 0) & (bbp > bbpp), (price < ema50) & (bbp > 0) & (bbp < bbpp), bbp, bbpp, ema50),
            v(uo > 70, uo < 30, uo),
        ]
    ma = nanmean0(ma_stack)
    os_ = nanmean0(np.vstack(osc))
    summary = nanmean0(np.vstack([ma, os_]))
    return ma, os_, summary


def compute_all(o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray, vol: np.ndarray) -> Dict[str, np.ndarray]:
    """All indicator values for the latest bar (and a few for the bar before, for crossovers). Inputs (T, N)."""
    out: Dict[str, np.ndarray] = {}
    prev: Dict[str, np.ndarray] = {}
    prev2: Dict[str, np.ndarray] = {}

    def keep(name, series, also_prev=True, also_prev2=False):
        out[name] = series[-1]
        if also_prev:
            prev[name] = series[-2] if len(series) > 1 else np.full(series.shape[1], np.nan)
        if also_prev2:
            prev2[name] = series[-3] if len(series) > 2 else np.full(series.shape[1], np.nan)

    keep("price", c)
    for n in (10, 20, 30, 50, 100, 200):
        keep(f"sma_{n}", sma(c, n))
        keep(f"ema_{n}", seeded_ema(c, n))
    sma50, sma200 = sma(c, 50), sma(c, 200)
    ema20, ema50 = seeded_ema(c, 20), seeded_ema(c, 50)
    keep("rsi_14", rsi(c, 14))
    keep("rsi_7", rsi(c, 7))
    line, sig, hist = macd(c)
    keep("macd", line)
    keep("macd_signal", sig)
    keep("macd_hist", hist)
    tr = true_range(h, l, c)
    atr = rma(tr, 14)
    keep("atr_14", atr)
    pdi, mdi, adx = dmi(h, l, c)
    keep("plus_di", pdi)
    keep("minus_di", mdi)
    keep("adx_14", adx)
    k, d = stochastic(h, l, c)
    keep("stoch_k", k)
    keep("stoch_d", d)
    sk, sd = stoch_rsi(c)
    keep("stochrsi_k", sk)
    keep("stochrsi_d", sd)
    cc = cci_last(h, l, c, 20, last=2)
    out["cci_20"], prev["cci_20"] = cc[-1], cc[-2]
    hh14, ll14 = highest(h, 14), lowest(l, 14)
    keep("willr_14", -100 * _div(hh14 - c, hh14 - ll14))
    keep("mom_10", c - shift(c, 10))
    keep("roc_9", 100 * _div(c - shift(c, 9), shift(c, 9)))
    hl2 = (h + l) / 2
    keep("ao", sma(hl2, 5) - sma(hl2, 34), also_prev2=True)
    keep("uo", ultimate_osc(h, l, c))
    keep("mfi_14", mfi(h, l, c, vol))
    basis, sd20 = sma(c, 20), stdev(c, 20)
    up_, lo_ = basis + 2 * sd20, basis - 2 * sd20
    keep("bb_upper", up_)
    keep("bb_lower", lo_)
    keep("bb_basis", basis)
    keep("bb_pctb", _div(c - lo_, up_ - lo_))
    keep("bb_width", 100 * _div(up_ - lo_, basis))
    keep("donchian_high_20", highest(h, 20))
    keep("donchian_low_20", lowest(l, 20))
    keep("vwma_20", _div(rolling_sum(c * vol, 20), rolling_sum(vol, 20)))
    hma_raw = 2 * wma(c, 4) - wma(c, 9)
    keep("hma_9", wma(hma_raw, 3))
    ema13 = seeded_ema(c, 13)
    keep("bbp", (h - ema13) + (l - ema13))
    conv = (highest(h, 9) + lowest(l, 9)) / 2
    base = (highest(h, 26) + lowest(l, 26)) / 2
    lead_a = shift((conv + base) / 2, 25)                    # plotted 26 bars ahead: today's cloud was set 25 bars ago
    lead_b = shift((highest(h, 52) + lowest(l, 52)) / 2, 25)
    keep("ichi_conv", conv)
    keep("ichi_base", base)
    keep("ichi_lead_a", lead_a)
    keep("ichi_lead_b", lead_b)
    out["aroon_up"], out["aroon_down"] = aroon_last(h, l, 25)

    ret = 100 * _div(c - shift(c), shift(c))
    out["volatility_1w"] = nanstd0(ret[-5:]) if len(ret) >= 6 else np.full(c.shape[1], np.nan)
    out["volatility_1m"] = nanstd0(ret[-21:]) if len(ret) >= 22 else np.full(c.shape[1], np.nan)

    out["golden_cross_days"] = bars_since_cross(sma50, sma200, up=True)
    out["death_cross_days"] = bars_since_cross(sma50, sma200, up=False)
    out["ema_20_50_bull_days"] = bars_since_cross(ema20, ema50, up=True)
    out["ema_20_50_bear_days"] = bars_since_cross(ema20, ema50, up=False)
    out["macd_bull_days"] = bars_since_cross(line, sig, up=True)
    out["macd_bear_days"] = bars_since_cross(line, sig, up=False)
    out["above_sma200_days"] = bars_since_cross(c, sma200, up=True, lookback=120)
    out["below_sma200_days"] = bars_since_cross(c, sma200, up=False, lookback=120)

    ma_r, osc_r, all_r = ratings(out, prev, prev2, c[-1])
    out["rating_ma"], out["rating_osc"], out["rating_all"] = ma_r, osc_r, all_r
    out["_prev"] = prev
    out["_patterns"] = candle_patterns(o, h, l, c, shift(c, 5)[-1]) if len(c) > 6 else [[] for _ in range(c.shape[1])]
    return out
