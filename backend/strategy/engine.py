"""
Event-driven backtest simulator for NSE equities.

Realism rules
- No look-ahead: a signal computed on bar t's close is filled at bar t+1's OPEN.
- Stops/targets are checked intrabar with the bar's high/low; if both are touched in the same bar the
  stop is assumed to fill first (conservative). Gaps through a stop fill at the open.
- Indian statutory charges (brokerage, STT, exchange, SEBI, stamp duty, GST) on every fill, plus slippage.
- Shorts are only realistic intraday in Indian cash equities, so they are charged as MIS.
"""
import math
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from taxes import calculate_indian_charges

INTRADAY_LIMITS = {"1m": "7d", "2m": "60d", "5m": "60d", "15m": "60d", "30m": "60d", "60m": "730d", "1h": "730d", "90m": "60d"}
PERIOD_DAYS = {"1d": 1, "5d": 5, "7d": 7, "1mo": 31, "3mo": 92, "6mo": 183, "60d": 60, "1y": 365, "2y": 730,
               "730d": 730, "5y": 1826, "10y": 3652, "max": 100000}
_CACHE: Dict[Tuple[str, str, str], Tuple[float, pd.DataFrame]] = {}
CACHE_TTL = 600


# ============================================================ data

def load_ohlcv(symbol: str, interval: str = "1d", period: str = "1y") -> Tuple[pd.DataFrame, Optional[str]]:
    """Fetches NSE OHLCV via yfinance with a 10 minute cache. Returns (df, note)."""
    import yfinance as yf

    from indices import resolve_index, yahoo_ticker
    sym = resolve_index(symbol) or symbol.upper().replace(".NS", "").strip()
    note = None
    limit = INTRADAY_LIMITS.get(interval)
    if limit and PERIOD_DAYS.get(period, 0) > PERIOD_DAYS[limit]:
        note = f"Yahoo only provides {limit} of {interval} data, so the test uses the last {limit}."
        period = limit

    key = (sym, interval, period)
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1].copy(), note

    raw = yf.Ticker(yahoo_ticker(sym)).history(period=period, interval=interval, auto_adjust=True)
    if raw is None or raw.empty:
        raise ValueError(f"No price data found for {sym} ({interval}, {period}). Check the symbol.")
    df = raw.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna(subset=["open", "high", "low", "close"])
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df[(df["high"] >= df["low"]) & (df["close"] > 0)]
    if len(df) < 30:
        raise ValueError(f"Only {len(df)} bars available for {sym} — pick a longer period or a larger interval.")
    _CACHE[key] = (time.time(), df)
    return df.copy(), note


# ============================================================ settings

@dataclass
class BacktestSettings:
    initial_capital: float = 100000.0
    position_size_pct: float = 95.0      # % of current equity per trade
    direction: str = "long"              # long | short | both
    stop_loss_pct: float = 0.0           # 0 = off
    take_profit_pct: float = 0.0
    trailing_stop_pct: float = 0.0
    slippage_bps: float = 5.0            # 0.05% per fill
    max_bars_in_trade: int = 0           # 0 = off
    intraday: bool = False               # square off at end of each session

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]) -> "BacktestSettings":
        d = d or {}
        s = cls()
        for k in s.__dataclass_fields__:
            if k in d and d[k] is not None:
                setattr(s, k, type(getattr(s, k))(d[k]))
        s.initial_capital = min(max(s.initial_capital, 1000.0), 1e10)
        s.position_size_pct = min(max(s.position_size_pct, 1.0), 100.0)
        for f in ("stop_loss_pct", "take_profit_pct", "trailing_stop_pct"):
            setattr(s, f, min(max(getattr(s, f), 0.0), 90.0))
        s.slippage_bps = min(max(s.slippage_bps, 0.0), 500.0)
        if s.direction not in ("long", "short", "both"):
            s.direction = "long"
        return s


# ============================================================ signals → bar-by-bar intents

def build_intents(df: pd.DataFrame, signals: Dict[str, Any], direction: str) -> np.ndarray:
    """
    Returns an int array `want` where want[t] is the desired position AFTER bar t closes
    (+1 long, -1 short, 0 flat, 2 = 'hold whatever you have'). Executed at bar t+1's open.
    """
    n = len(df)
    HOLD = 2

    def arr(key):
        v = signals.get(key)
        if v is None:
            return None
        a = np.asarray(v.fillna(False) if isinstance(v, pd.Series) else v).astype(bool)
        if len(a) != n:
            raise ValueError(f"Signal '{key}' length {len(a)} != {n} bars")
        return a

    if "position" in signals:
        pos = np.asarray(signals["position"], dtype=float)
        pos = np.nan_to_num(pos, nan=0.0)
        pos = np.sign(pos).astype(int)
        if direction == "long":
            pos = np.where(pos < 0, 0, pos)
        elif direction == "short":
            pos = np.where(pos > 0, 0, pos)
        return pos

    entry, exit_ = arr("entry"), arr("exit")
    s_entry, s_exit = arr("short_entry"), arr("short_exit")
    if direction == "short" and s_entry is None:
        s_entry, s_exit, entry, exit_ = entry, exit_, None, None
    if direction == "both" and s_entry is None:
        s_entry, s_exit = exit_, entry  # symmetric: exit long & go short on the exit rule

    want = np.full(n, HOLD, dtype=int)
    for t in range(n):
        go_long = entry is not None and entry[t] and direction in ("long", "both")
        go_short = s_entry is not None and s_entry[t] and direction in ("short", "both")
        if go_long and not go_short:
            want[t] = 1
        elif go_short and not go_long:
            want[t] = -1
        else:
            flat_long = exit_ is not None and exit_[t]
            flat_short = s_exit is not None and s_exit[t]
            if flat_long and flat_short:
                want[t] = 0
            elif flat_long:
                want[t] = -3   # close long only
            elif flat_short:
                want[t] = 3    # close short only
    return want


# ============================================================ simulation

def simulate(df: pd.DataFrame, want: np.ndarray, settings: BacktestSettings, symbol: str, interval: str) -> Dict[str, Any]:
    o, h, l, c = (df[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    idx = df.index
    n = len(df)
    slip = settings.slippage_bps / 10000.0
    is_intraday_bars = len(idx) > 1 and (idx[1] - idx[0]) < pd.Timedelta(days=1)
    dates = idx.normalize() if isinstance(idx, pd.DatetimeIndex) else None

    cash = settings.initial_capital
    qty = 0                 # signed: >0 long, <0 short
    entry_px = 0.0
    entry_t = None
    entry_i = 0
    entry_charges = 0.0
    peak = trough = 0.0
    trades: List[Dict[str, Any]] = []
    equity = np.empty(n)
    in_market = 0

    def fmt(ts):
        return ts.strftime("%Y-%m-%d %H:%M") if is_intraday_bars else ts.strftime("%Y-%m-%d")

    def product(side_qty):
        return "MIS" if (settings.intraday or is_intraday_bars or side_qty < 0) else "CNC"

    def open_pos(i, side):
        nonlocal cash, qty, entry_px, entry_t, entry_i, entry_charges, peak, trough
        px = o[i] * (1 + slip) if side > 0 else o[i] * (1 - slip)
        equity_now = cash + qty * o[i]
        budget = equity_now * settings.position_size_pct / 100.0
        q = int(budget // px)
        if q <= 0:
            return
        ch = calculate_indian_charges("BUY" if side > 0 else "SELL", q, px, product_type=product(side))
        cash += -ch.net_amount if side > 0 else ch.net_amount
        qty = q * side
        entry_px, entry_t, entry_i, entry_charges = px, idx[i], i, ch.total_charges
        peak = trough = px

    def close_pos(i, raw_px, reason):
        nonlocal cash, qty
        side = 1 if qty > 0 else -1
        px = raw_px * (1 - slip) if side > 0 else raw_px * (1 + slip)
        q = abs(qty)
        ch = calculate_indian_charges("SELL" if side > 0 else "BUY", q, px, product_type=product(qty))
        cash += ch.net_amount if side > 0 else -ch.net_amount
        gross = (px - entry_px) * q * side
        charges = entry_charges + ch.total_charges
        net = gross - charges
        trades.append({
            "side": "LONG" if side > 0 else "SHORT",
            "entry_time": fmt(entry_t), "exit_time": fmt(idx[i]),
            "quantity": q, "entry_price": round(entry_px, 2), "exit_price": round(px, 2),
            "gross_pnl": round(gross, 2), "charges": round(charges, 2), "net_pnl": round(net, 2),
            "pnl_percentage": round((px / entry_px - 1) * 100 * side, 2),
            "bars_held": i - entry_i + (0 if reason == "end" else 1), "exit_reason": reason,
            "result": "WIN" if net > 0 else "LOSS",
        })
        qty = 0

    for i in range(n):
        # 1) act on yesterday's decision at today's open
        if i > 0:
            w = int(want[i - 1])
            if w in (1, -1):
                if qty != 0 and np.sign(qty) != w:
                    close_pos(i, o[i], "signal")
                if qty == 0:
                    open_pos(i, w)
            elif w == 0 and qty != 0:
                close_pos(i, o[i], "signal")
            elif w == -3 and qty > 0:
                close_pos(i, o[i], "signal")
            elif w == 3 and qty < 0:
                close_pos(i, o[i], "signal")

        # 2) protective exits inside this bar
        if qty != 0:
            long = qty > 0
            fixed = trail = None
            if settings.stop_loss_pct:
                fixed = entry_px * (1 - settings.stop_loss_pct / 100) if long else entry_px * (1 + settings.stop_loss_pct / 100)
            if settings.trailing_stop_pct:
                trail = peak * (1 - settings.trailing_stop_pct / 100) if long else trough * (1 + settings.trailing_stop_pct / 100)
            candidates = [x for x in (fixed, trail) if x is not None]
            stop = (max(candidates) if long else min(candidates)) if candidates else None
            target = None
            if settings.take_profit_pct:
                target = entry_px * (1 + settings.take_profit_pct / 100) if long else entry_px * (1 - settings.take_profit_pct / 100)

            if stop is not None and ((long and l[i] <= stop) or (not long and h[i] >= stop)):
                fill = min(o[i], stop) if long else max(o[i], stop)
                close_pos(i, fill, "trailing_stop" if (trail is not None and stop == trail and stop != fixed) else "stop_loss")
            elif target is not None and ((long and h[i] >= target) or (not long and l[i] <= target)):
                fill = max(o[i], target) if long else min(o[i], target)
                close_pos(i, fill, "take_profit")
            if qty != 0:
                peak, trough = max(peak, h[i]), min(trough, l[i])

        # 3) time stop / intraday square-off at this bar's close
        if qty != 0 and settings.max_bars_in_trade and (i - entry_i + 1) >= settings.max_bars_in_trade:
            close_pos(i, c[i], "time_exit")
        if qty != 0 and (settings.intraday and is_intraday_bars) and dates is not None and (i == n - 1 or dates[i + 1] != dates[i]):
            close_pos(i, c[i], "session_end")

        if qty != 0:
            in_market += 1
        equity[i] = cash + qty * c[i]

    if qty != 0:
        close_pos(n - 1, c[n - 1], "end")
        equity[n - 1] = cash

    return _to_builtin(_metrics(df, equity, trades, settings, symbol, interval, in_market))


def signal_events(df: pd.DataFrame, want: np.ndarray, settings: BacktestSettings) -> Tuple[List[Dict[str, Any]], int]:
    """
    Replays exactly the position logic of `simulate` (same decisions, stops, targets, trailing stops, time exits
    and intraday square-off) but records ALERT events instead of fills:

      * strategy signals are stamped on the bar whose CLOSE produced them (that's when an alert fires;
        the backtest fills them at the next bar's open)
      * protective exits (stop / target / trailing / time / session) are stamped on the bar where they hit

    Returns (events, position_after_last_bar). The decision of the LAST closed bar is included as an event,
    which is what a live alert fires on. Only closed bars must be passed in (no repainting).
    """
    o, h, l, c = (df[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    idx = df.index
    n = len(df)
    is_intraday_bars = len(idx) > 1 and (idx[1] - idx[0]) < pd.Timedelta(days=1)
    dates = idx.normalize() if isinstance(idx, pd.DatetimeIndex) else None
    events: List[Dict[str, Any]] = []
    pos = 0
    entry_px = peak = trough = 0.0
    entry_i = 0

    def ev(i, action, price, reason):
        events.append({"bar_time": idx[i], "action": action, "price": round(float(price), 2), "reason": reason, "bar_index": i})

    def decide(i, w):
        """Signal on the close of bar i -> event at bar i; returns the position it leads to."""
        nonlocal pos
        new = pos
        if w in (1, -1):
            new = w
        elif w == 0:
            new = 0
        elif w == -3 and pos > 0:
            new = 0
        elif w == 3 and pos < 0:
            new = 0
        if new == pos:
            return
        if pos > 0:
            ev(i, "SELL", c[i], "exit long (signal)")
        elif pos < 0:
            ev(i, "BUY_TO_COVER", c[i], "exit short (signal)")
        if new > 0:
            ev(i, "BUY", c[i], "long entry (signal)")
        elif new < 0:
            ev(i, "SELL_SHORT", c[i], "short entry (signal)")

    for i in range(n):
        if i > 0:
            w = int(want[i - 1])
            before = pos
            decide(i - 1, w)
            # apply at this bar's open, same as simulate()
            if w in (1, -1):
                pos = w
            elif w == 0 or (w == -3 and pos > 0) or (w == 3 and pos < 0):
                pos = 0
            if pos != 0 and pos != before:
                slip = settings.slippage_bps / 10000.0  # same slipped entry price simulate() uses for stops/targets
                entry_px = o[i] * (1 + slip) if pos > 0 else o[i] * (1 - slip)
                entry_i = i
                peak = trough = entry_px
        if pos != 0:
            long = pos > 0
            fixed = trail = None
            if settings.stop_loss_pct:
                fixed = entry_px * (1 - settings.stop_loss_pct / 100) if long else entry_px * (1 + settings.stop_loss_pct / 100)
            if settings.trailing_stop_pct:
                trail = peak * (1 - settings.trailing_stop_pct / 100) if long else trough * (1 + settings.trailing_stop_pct / 100)
            cands = [x for x in (fixed, trail) if x is not None]
            stop = (max(cands) if long else min(cands)) if cands else None
            target = None
            if settings.take_profit_pct:
                target = entry_px * (1 + settings.take_profit_pct / 100) if long else entry_px * (1 - settings.take_profit_pct / 100)
            if stop is not None and ((long and l[i] <= stop) or (not long and h[i] >= stop)):
                ev(i, "SELL" if long else "BUY_TO_COVER", min(o[i], stop) if long else max(o[i], stop),
                   "trailing stop hit" if (trail is not None and stop == trail and stop != fixed) else "stop-loss hit")
                pos = 0
            elif target is not None and ((long and h[i] >= target) or (not long and l[i] <= target)):
                ev(i, "SELL" if long else "BUY_TO_COVER", max(o[i], target) if long else min(o[i], target), "target hit")
                pos = 0
            if pos != 0:
                peak, trough = max(peak, h[i]), min(trough, l[i])
        if pos != 0 and settings.max_bars_in_trade and (i - entry_i + 1) >= settings.max_bars_in_trade:
            ev(i, "SELL" if pos > 0 else "BUY_TO_COVER", c[i], "time exit")
            pos = 0
        if pos != 0 and settings.intraday and is_intraday_bars and dates is not None and i < n - 1 and dates[i + 1] != dates[i]:
            ev(i, "SELL" if pos > 0 else "BUY_TO_COVER", c[i], "intraday square-off")
            pos = 0
    if n:
        decide(n - 1, int(want[n - 1]))  # the live decision on the latest closed bar
        w = int(want[n - 1])
        if w in (1, -1):
            pos = w
        elif w == 0 or (w == -3 and pos > 0) or (w == 3 and pos < 0):
            pos = 0
    return events, pos


def _to_builtin(obj):
    """Recursively converts numpy scalars/NaN to JSON-safe Python values."""
    if isinstance(obj, dict):
        return {k: _to_builtin(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_to_builtin(v) for v in obj]
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        v = float(obj)
        return None if (math.isnan(v) or math.isinf(v)) else v
    if isinstance(obj, np.bool_):
        return bool(obj)
    return obj


# ============================================================ metrics

def _bars_per_year(idx: pd.DatetimeIndex) -> float:
    if len(idx) < 3:
        return 252.0
    step = pd.Series(idx[1:] - idx[:-1]).median()
    minutes = step.total_seconds() / 60
    if minutes >= 60 * 24 * 5:
        return 52.0
    if minutes >= 60 * 20:
        return 252.0
    return 252.0 * (375.0 / max(minutes, 1.0))  # NSE session = 375 minutes


def _metrics(df, equity, trades, s: BacktestSettings, symbol, interval, in_market) -> Dict[str, Any]:
    idx = df.index
    eq = pd.Series(equity, index=idx)
    initial = s.initial_capital
    final = float(eq.iloc[-1])
    rets = eq.pct_change().fillna(0.0)
    bpy = _bars_per_year(idx)

    running_max = eq.cummax()
    dd = (eq / running_max - 1) * 100
    max_dd = float(-dd.min())

    days = max((idx[-1] - idx[0]).total_seconds() / 86400.0, 1.0)
    cagr = ((final / initial) ** (365.25 / days) - 1) * 100 if final > 0 else -100.0
    std = rets.std(ddof=0)
    downside = rets[rets < 0].std(ddof=0)
    sharpe = float(rets.mean() / std * math.sqrt(bpy)) if std > 0 else 0.0
    sortino = float(rets.mean() / downside * math.sqrt(bpy)) if downside and downside > 0 else 0.0

    wins = [t["net_pnl"] for t in trades if t["net_pnl"] > 0]
    losses = [t["net_pnl"] for t in trades if t["net_pnl"] <= 0]
    gross_win, gross_loss = sum(wins), abs(sum(losses))
    buy_hold = (float(df["close"].iloc[-1]) / float(df["open"].iloc[0]) - 1) * 100

    # Longest consecutive losing streak
    streak = worst = 0
    for t in trades:
        streak = streak + 1 if t["net_pnl"] <= 0 else 0
        worst = max(worst, streak)

    # Monthly returns table
    monthly = []
    try:
        m = eq.resample("ME").last()
        prev = initial
        for ts, v in m.items():
            monthly.append({"month": ts.strftime("%Y-%m"), "return_pct": round((v / prev - 1) * 100, 2)})
            prev = v
    except Exception:
        pass

    step = max(1, len(eq) // 600)
    curve = [{"time": ts.strftime("%Y-%m-%d %H:%M"), "equity": round(float(v), 2),
              "drawdown": round(float(d), 2)} for ts, v, d in zip(eq.index[::step], eq.values[::step], dd.values[::step])]
    if curve and curve[-1]["equity"] != round(final, 2):
        curve.append({"time": eq.index[-1].strftime("%Y-%m-%d %H:%M"), "equity": round(final, 2), "drawdown": round(float(dd.iloc[-1]), 2)})

    return {
        "symbol": symbol.upper(),
        "interval": interval,
        "bars": int(len(df)),
        "start": idx[0].strftime("%Y-%m-%d"),
        "end": idx[-1].strftime("%Y-%m-%d"),
        "initial_capital": round(initial, 2),
        "final_capital": round(final, 2),
        "total_net_profit": round(final - initial, 2),
        "total_return_pct": round((final / initial - 1) * 100, 2),
        "cagr_pct": round(cagr, 2),
        "buy_hold_return_pct": round(buy_hold, 2),
        "max_drawdown_pct": round(max_dd, 2),
        "sharpe_ratio": round(sharpe, 2),
        "sortino_ratio": round(sortino, 2),
        "total_trades": len(trades),
        "winning_trades": len(wins),
        "losing_trades": len(losses),
        "win_rate": round(100 * len(wins) / len(trades), 2) if trades else 0.0,
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss > 0 else (None if not wins else 999.0),
        "expectancy": round((gross_win - gross_loss) / len(trades), 2) if trades else 0.0,
        "avg_win": round(gross_win / len(wins), 2) if wins else 0.0,
        "avg_loss": round(-gross_loss / len(losses), 2) if losses else 0.0,
        "largest_win": round(max(wins), 2) if wins else 0.0,
        "largest_loss": round(min(losses), 2) if losses else 0.0,
        "max_consecutive_losses": worst,
        "avg_bars_held": round(sum(t["bars_held"] for t in trades) / len(trades), 1) if trades else 0.0,
        "exposure_pct": round(100 * in_market / len(df), 1),
        "total_charges": round(sum(t["charges"] for t in trades), 2),
        "equity_curve": curve,
        "monthly_returns": monthly,
        "trades": trades,
        "settings": s.__dict__,
    }
