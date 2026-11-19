"""
Vectorised technical indicators shared by the rule language and Python strategies.
All functions take/return pandas Series aligned to the input index.
"""
import numpy as np
import pandas as pd


def _s(x) -> pd.Series:
    return x if isinstance(x, pd.Series) else pd.Series(x)


def sma(series, period=20):
    return _s(series).rolling(int(period), min_periods=int(period)).mean()


def ema(series, period=20):
    """EMA exactly as TradingView's ta.ema: seeded with the SMA of the first `period` values, then 2/(n+1) smoothing."""
    x = _s(series).to_numpy(dtype=float)
    p = int(period)
    out = np.full(len(x), np.nan)
    valid = np.where(~np.isnan(x))[0]
    if len(valid) >= p:
        start = valid[0]
        k = 2.0 / (p + 1)
        acc = float(np.mean(x[start:start + p]))
        out[start + p - 1] = acc
        for i in range(start + p, len(x)):
            if not np.isnan(x[i]):
                acc = x[i] * k + acc * (1 - k)
            out[i] = acc
    return pd.Series(out, index=_s(series).index)


def wma(series, period=20):
    p = int(period)
    w = np.arange(1, p + 1)
    return _s(series).rolling(p).apply(lambda x: np.dot(x, w) / w.sum(), raw=True)


def rsi(series, period=14):
    s = _s(series)
    delta = s.diff()
    # Wilder RSI as TradingView's ta.rsi: RMA of gains / losses seeded with their SMA
    gain = rma(delta.clip(lower=0), period)
    loss = rma(-delta.clip(upper=0), period)
    rs = gain / loss.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    return out.fillna(100.0).where(loss.notna())  # all gains → RSI 100


def macd(series, fast=12, slow=26):
    return ema(series, fast) - ema(series, slow)


def macd_signal(series, fast=12, slow=26, signal=9):
    return ema(macd(series, fast, slow), signal)


def macd_hist(series, fast=12, slow=26, signal=9):
    return macd(series, fast, slow) - macd_signal(series, fast, slow, signal)


def stdev(series, period=20):
    return _s(series).rolling(int(period), min_periods=int(period)).std(ddof=0)


def bb_mid(series, period=20, mult=2.0):
    return sma(series, period)


def bb_upper(series, period=20, mult=2.0):
    return sma(series, period) + float(mult) * stdev(series, period)


def bb_lower(series, period=20, mult=2.0):
    return sma(series, period) - float(mult) * stdev(series, period)


def true_range(high, low, close):
    prev = _s(close).shift(1)
    return pd.concat([_s(high) - _s(low), (_s(high) - prev).abs(), (_s(low) - prev).abs()], axis=1).max(axis=1)


def rma(series, period):
    """Wilder's moving average exactly as TradingView's ta.rma: seeded with the SMA of the first `period` values."""
    x = _s(series).to_numpy(dtype=float)
    p = int(period)
    out = np.full(len(x), np.nan)
    valid = np.where(~np.isnan(x))[0]
    if len(valid) < p:
        return pd.Series(out, index=_s(series).index)
    start = valid[0]
    acc = np.nanmean(x[start:start + p])
    out[start + p - 1] = acc
    for i in range(start + p, len(x)):
        acc = (acc * (p - 1) + (x[i] if not np.isnan(x[i]) else acc)) / p
        out[i] = acc
    return pd.Series(out, index=_s(series).index)


def atr(high, low, close, period=14):
    """Average True Range = RMA of true range (TradingView ta.atr)."""
    return rma(true_range(high, low, close), period)


def highest(series, period=20):
    return _s(series).rolling(int(period), min_periods=int(period)).max()


def lowest(series, period=20):
    return _s(series).rolling(int(period), min_periods=int(period)).min()


def prev(series, n=1):
    return _s(series).shift(int(n))


def change(series, n=1):
    return _s(series) - _s(series).shift(int(n))


def roc(series, n=10):
    s = _s(series)
    return (s / s.shift(int(n)) - 1) * 100


def crossover(a, b):
    a, b = _align(a, b)
    return (a > b) & (a.shift(1) <= b.shift(1))


def crossunder(a, b):
    a, b = _align(a, b)
    return (a < b) & (a.shift(1) >= b.shift(1))


def vwap(high, low, close, volume):
    """Session VWAP that resets each calendar day (falls back to cumulative for daily bars)."""
    tp = (_s(high) + _s(low) + _s(close)) / 3
    v = _s(volume).fillna(0)
    idx = tp.index
    if isinstance(idx, pd.DatetimeIndex) and len(idx) > 1 and (idx[1] - idx[0]) < pd.Timedelta(days=1):
        day = idx.normalize()
        return (tp * v).groupby(day).cumsum() / v.groupby(day).cumsum().replace(0, np.nan)
    return (tp * v).cumsum() / v.cumsum().replace(0, np.nan)


def supertrend(high, low, close, period=10, mult=3.0):
    """Returns +1 while in an up-trend and -1 in a down-trend."""
    h, l, c = _s(high), _s(low), _s(close)
    a = atr(h, l, c, period)
    hl2 = (h + l) / 2
    upper = (hl2 + float(mult) * a).to_numpy()
    lower = (hl2 - float(mult) * a).to_numpy()
    cl = c.to_numpy()
    direction = np.ones(len(c))
    fu, fl = upper.copy(), lower.copy()
    for i in range(1, len(c)):
        if np.isnan(upper[i]) or np.isnan(fu[i - 1]):
            continue
        fu[i] = upper[i] if (upper[i] < fu[i - 1] or cl[i - 1] > fu[i - 1]) else fu[i - 1]
        fl[i] = lower[i] if (lower[i] > fl[i - 1] or cl[i - 1] < fl[i - 1]) else fl[i - 1]
        # flips are judged against the PREVIOUS bar's bands, exactly like TradingView's built-in Supertrend
        if direction[i - 1] == 1 and cl[i] < fl[i - 1]:
            direction[i] = -1
        elif direction[i - 1] == -1 and cl[i] > fu[i - 1]:
            direction[i] = 1
        else:
            direction[i] = direction[i - 1]
    return pd.Series(direction, index=c.index)


def adx(high, low, close, period=14):
    h, l, c = _s(high), _s(low), _s(close)
    up, down = h.diff(), -l.diff()
    plus_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=h.index)
    minus_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=h.index)
    tr = true_range(h, l, c).ewm(alpha=1 / int(period), adjust=False).mean()
    plus_di = 100 * plus_dm.ewm(alpha=1 / int(period), adjust=False).mean() / tr
    minus_di = 100 * minus_dm.ewm(alpha=1 / int(period), adjust=False).mean() / tr
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return dx.ewm(alpha=1 / int(period), adjust=False, min_periods=int(period)).mean()


def stoch_k(high, low, close, period=14):
    lo, hi = lowest(low, period), highest(high, period)
    return 100 * (_s(close) - lo) / (hi - lo).replace(0, np.nan)


def _align(a, b):
    if not isinstance(a, pd.Series) and isinstance(b, pd.Series):
        a = pd.Series(float(a), index=b.index)
    if not isinstance(b, pd.Series) and isinstance(a, pd.Series):
        b = pd.Series(float(b), index=a.index)
    return a, b


# Public catalogue (name → (function, signature help)) used by the rule language and the UI
CATALOGUE = {
    "sma": (sma, "sma(series, period)"),
    "ema": (ema, "ema(series, period)"),
    "wma": (wma, "wma(series, period)"),
    "rsi": (rsi, "rsi(series, period=14)"),
    "macd": (macd, "macd(series, fast=12, slow=26)"),
    "macd_signal": (macd_signal, "macd_signal(series, fast=12, slow=26, signal=9)"),
    "macd_hist": (macd_hist, "macd_hist(series, fast=12, slow=26, signal=9)"),
    "bb_upper": (bb_upper, "bb_upper(series, period=20, mult=2)"),
    "bb_lower": (bb_lower, "bb_lower(series, period=20, mult=2)"),
    "bb_mid": (bb_mid, "bb_mid(series, period=20)"),
    "stdev": (stdev, "stdev(series, period)"),
    "atr": (atr, "atr(high, low, close, period=14)"),
    "vwap": (vwap, "vwap(high, low, close, volume)"),
    "supertrend": (supertrend, "supertrend(high, low, close, period=10, mult=3) → +1 up / -1 down"),
    "adx": (adx, "adx(high, low, close, period=14)"),
    "stoch_k": (stoch_k, "stoch_k(high, low, close, period=14)"),
    "highest": (highest, "highest(series, period)"),
    "lowest": (lowest, "lowest(series, period)"),
    "prev": (prev, "prev(series, n=1) → value n bars ago"),
    "change": (change, "change(series, n=1)"),
    "roc": (roc, "roc(series, n=10) → % change"),
    "crossover": (crossover, "crossover(a, b) → a crosses above b"),
    "crossunder": (crossunder, "crossunder(a, b) → a crosses below b"),
}
