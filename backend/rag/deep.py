"""
Deep Copilot tools: exact candle lookups, an AI trade summariser built on reconstructed round trips,
and backtests run straight from chat.
"""
import logging
import re
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlmodel import Session, select

from rag.periods import IST, parse_date
from rag.retriever import Doc

logger = logging.getLogger("stockgpt.rag.deep")

TF_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "1d": 86400}
_FIELDS = {"open": "open", "opening": "open", "opened": "open", "high": "high", "highest": "high", "top": "high",
           "low": "low", "lowest": "low", "bottom": "low", "close": "close", "closing": "close", "closed": "close",
           "volume": "volume", "vol": "volume"}

CANDLE_RX = re.compile(
    r"\b(candle|candlestick|bar)\b|\b(open(?:ing)?|high(?:est)?|low(?:est)?|clos(?:e|ing))\b.{0,40}\b(at|on|between|from)\s+"
    r"(\d{1,2}(?::\d{2})?\s*(?:am|pm)?|today|yesterday|\d{1,2}\s+[a-z]{3})", re.I)
TIME_RX = re.compile(r"\b(\d{1,2})(?::|\.)(\d{2})\s*(am|pm)?\b|\b(\d{1,2})\s*(am|pm)\b", re.I)


def _fmt(sym: str, v: Any) -> str:
    from indices import is_index
    return f"{float(v):,.2f}" if is_index(sym) else f"₹{float(v):,.2f}"


def _parse_tf(q: str, default: str) -> str:
    m = re.search(r"\b(1|5|15|30)\s*-?\s*(?:min(?:ute)?s?|m)\b", q, re.I)
    if m:
        return f"{m.group(1)}m"
    if re.search(r"\b(1\s*-?\s*h(?:ou)?r|hourly|1h)\b", q, re.I):
        return "1h"
    if re.search(r"\b(daily|day candle|1d|day's|days?)\b", q, re.I):
        return "1d"
    return default


def _parse_times(q: str) -> List[Tuple[int, int]]:
    out = []
    for m in TIME_RX.finditer(q):
        if m.group(1):
            h, mi, ap = int(m.group(1)), int(m.group(2)), (m.group(3) or "").lower()
        else:
            h, mi, ap = int(m.group(4)), 0, m.group(5).lower()
        if ap == "pm" and h < 12:
            h += 12
        elif ap == "am" and h == 12:
            h = 0
        elif not ap and 1 <= h <= 3:  # "2:34" in a market context means 14:34 (NSE trades 09:15-15:30)
            h += 12
        if 0 <= h < 24 and 0 <= mi < 60:
            out.append((h, mi))
    return out


def _parse_day(q: str) -> Optional[datetime]:
    now = datetime.now(IST)
    if re.search(r"\byesterday\b", q, re.I):
        d = now - timedelta(days=1)
        while d.weekday() >= 5:
            d -= timedelta(days=1)
        return d.replace(hour=0, minute=0, second=0, microsecond=0)
    if re.search(r"\btoday\b", q, re.I):
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    m = re.search(r"\bon\s+(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{1,2}(?:st|nd|rd|th)?\s+[a-z]{3,9}(?:\s+\d{4})?|[a-z]{3,9}\s+\d{1,2}(?:st|nd|rd|th)?)", q, re.I)
    if m:
        return parse_date(m.group(1))
    return None


def tool_candle_lookup(query: str, symbol: str, default_tf: str) -> List[Doc]:
    """Exact OHLCV for a candle at a time (or a time range / a day) from stored + live candle history."""
    from market_data import market_data
    tf = _parse_tf(query, "1m" if _parse_times(query) else ("1d" if _parse_day(query) else default_tf))
    times = _parse_times(query)
    day = _parse_day(query)
    if tf != "1d" and not times:
        tf = "1d"
    period = {"1m": "7d", "5m": "60d", "15m": "60d", "30m": "60d", "1h": "730d", "1d": "5y"}[tf]
    candles = market_data.get_historical_candles(symbol, interval=tf, period=period)
    if not candles or getattr(market_data, "_last_candles_synthetic", False):
        return [Doc(kind="candle", title=f"Candle lookup: {symbol}", text=f"No {tf} candle data is available for {symbol} right now.",
                    symbols=(symbol,), meta={"source": "Candle history"})]
    ist = lambda c: datetime.fromtimestamp(c["time"], tz=IST)
    sessions = sorted({ist(c).date() for c in candles})
    target_day = day.date() if day else sessions[-1]
    if tf == "1d":
        c = next((c for c in reversed(candles) if ist(c).date() <= target_day), None)
        if not c:
            text = f"No daily candle for {symbol} on or before {target_day:%d %b %Y}."
        else:
            note = "" if ist(c).date() == target_day else f" (no session on {target_day:%d %b %Y}; showing the previous session)"
            idx = candles.index(c)
            prev = candles[idx - 1] if idx > 0 else None
            chg = f", change {c['close'] - prev['close']:+,.2f} ({100 * (c['close'] - prev['close']) / prev['close']:+.2f}%) vs previous close {_fmt(symbol, prev['close'])}" if prev else ""
            text = (f"{symbol} daily candle for {ist(c):%a %d %b %Y}{note}: open {_fmt(symbol, c['open'])}, high {_fmt(symbol, c['high'])}, "
                    f"low {_fmt(symbol, c['low'])}, close {_fmt(symbol, c['close'])}, volume {int(c.get('volume') or 0):,}{chg}.")
        return [Doc(kind="candle", title=f"{symbol} daily candle", text=text, symbols=(symbol,), meta={"source": "Daily candle history"})]

    if target_day not in sessions:
        oldest = sessions[0]
        text = (f"No {tf} candles for {symbol} on {target_day:%d %b %Y}. Stored {tf} history covers {oldest:%d %b %Y} to "
                f"{sessions[-1]:%d %b %Y} (Yahoo keeps only {'7 days' if tf == '1m' else '60 days'} of {tf} data; StockGPT stores "
                f"candles from the day a chart is first opened onwards).")
        return [Doc(kind="candle", title=f"Candle lookup: {symbol} {tf}", text=text, symbols=(symbol,), meta={"source": "Candle history"})]
    day_c = [c for c in candles if ist(c).date() == target_day]
    step = TF_SECONDS[tf]

    def at(h, mi):
        ts = datetime(target_day.year, target_day.month, target_day.day, h, mi, tzinfo=IST).timestamp()
        return next((c for c in day_c if c["time"] <= ts < c["time"] + step), None)

    lines = []
    if len(times) >= 2 and re.search(r"\b(between|from|to|till|until|-)\b", query, re.I):
        (h1, m1), (h2, m2) = times[0], times[1]
        a = datetime(target_day.year, target_day.month, target_day.day, h1, m1, tzinfo=IST).timestamp()
        b = datetime(target_day.year, target_day.month, target_day.day, h2, m2, tzinfo=IST).timestamp()
        rng = [c for c in day_c if min(a, b) <= c["time"] <= max(a, b)]
        if rng:
            hi = max(rng, key=lambda c: c["high"]); lo = min(rng, key=lambda c: c["low"])
            lines.append(f"{symbol} {tf} candles {h1:02d}:{m1:02d}-{h2:02d}:{m2:02d} IST on {target_day:%a %d %b %Y} ({len(rng)} candles): "
                         f"open {_fmt(symbol, rng[0]['open'])}, high {_fmt(symbol, hi['high'])} at {ist(hi):%H:%M}, "
                         f"low {_fmt(symbol, lo['low'])} at {ist(lo):%H:%M}, close {_fmt(symbol, rng[-1]['close'])}, "
                         f"volume {sum(int(c.get('volume') or 0) for c in rng):,}, move {rng[-1]['close'] - rng[0]['open']:+,.2f} "
                         f"({100 * (rng[-1]['close'] - rng[0]['open']) / rng[0]['open']:+.2f}%).")
    else:
        for h, mi in times[:4]:
            c = at(h, mi)
            if not c:
                lines.append(f"No {tf} candle for {symbol} at {h:02d}:{mi:02d} IST on {target_day:%d %b %Y} "
                             f"(session candles run {ist(day_c[0]):%H:%M}-{ist(day_c[-1]):%H:%M}).")
                continue
            i = day_c.index(c)
            prev = day_c[i - 1] if i else None
            body = "green (bullish)" if c["close"] > c["open"] else "red (bearish)" if c["close"] < c["open"] else "doji (flat)"
            lines.append(f"{symbol} {tf} candle starting {ist(c):%H:%M} IST on {target_day:%a %d %b %Y}: open {_fmt(symbol, c['open'])}, "
                         f"high {_fmt(symbol, c['high'])}, low {_fmt(symbol, c['low'])}, close {_fmt(symbol, c['close'])}, "
                         f"volume {int(c.get('volume') or 0):,}; {body}, range {c['high'] - c['low']:,.2f}"
                         + (f"; previous candle closed at {_fmt(symbol, prev['close'])}" if prev else "") + ".")
    sess = (f" Session {target_day:%d %b}: open {_fmt(symbol, day_c[0]['open'])}, high {_fmt(symbol, max(c['high'] for c in day_c))}, "
            f"low {_fmt(symbol, min(c['low'] for c in day_c))}, last {_fmt(symbol, day_c[-1]['close'])}.")
    return [Doc(kind="candle", title=f"Candle lookup: {symbol} {tf} on {target_day:%d %b %Y}", text=" ".join(lines) + sess,
                symbols=(symbol,), meta={"source": f"{tf} candle history (stored + live)"})]


# ------------------------------------------------------------------ trade summariser

def round_trips(trades) -> List[Dict[str, Any]]:
    """FIFO-matches fills per symbol into round trips (supports partial exits and shorts)."""
    lots: Dict[str, deque] = defaultdict(deque)   # symbol -> deque of [qty(+long/-short), price, ts, charges_per_share]
    trips: List[Dict[str, Any]] = []
    side = lambda t: getattr(t.order_type, "value", t.order_type)
    for t in sorted(trades, key=lambda t: t.timestamp):
        qty = t.quantity if side(t) == "BUY" else -t.quantity
        cps = (t.total_charges or 0) / max(1, t.quantity)
        book = lots[t.symbol]
        remaining = qty
        while remaining and book and (book[0][0] > 0) != (remaining > 0):
            lot = book[0]
            take = min(abs(lot[0]), abs(remaining))
            direction = "LONG" if lot[0] > 0 else "SHORT"
            gross = (t.price - lot[1]) * take if direction == "LONG" else (lot[1] - t.price) * take
            trips.append({"symbol": t.symbol, "direction": direction, "qty": take, "entry_price": lot[1], "exit_price": t.price,
                          "entry_time": lot[2], "exit_time": t.timestamp, "gross": gross,
                          "charges": (lot[3] + cps) * take, "product": getattr(t.product_type, "value", t.product_type),
                          "entry_trade_id": lot[4], "exit_trade_id": t.id})
            lot[0] = lot[0] - take if lot[0] > 0 else lot[0] + take
            remaining = remaining + take if remaining < 0 else remaining - take
            if lot[0] == 0:
                book.popleft()
        if remaining:
            book.append([remaining, t.price, t.timestamp, cps, t.id])
    # merge partial fills of the same entry->exit pair
    merged: Dict[Tuple, Dict[str, Any]] = {}
    for tr in trips:
        k = (tr["symbol"], tr["exit_trade_id"])
        if k in merged:
            m = merged[k]
            m["entry_price"] = (m["entry_price"] * m["qty"] + tr["entry_price"] * tr["qty"]) / (m["qty"] + tr["qty"])
            m["qty"] += tr["qty"]; m["gross"] += tr["gross"]; m["charges"] += tr["charges"]
            m["entry_time"] = min(m["entry_time"], tr["entry_time"])
        else:
            merged[k] = dict(tr)
    out = sorted(merged.values(), key=lambda x: x["exit_time"])
    open_pos = [{"symbol": s, "qty": sum(l[0] for l in b), "entry_price": sum(l[1] * abs(l[0]) for l in b) / max(1, sum(abs(l[0]) for l in b)),
                 "entry_time": b[0][2]} for s, b in lots.items() if b]
    return out + [{"open": True, **p} for p in open_pos]


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _context_at(symbol: str, when: datetime) -> Optional[str]:
    """Technical state of the chart just before a timestamp (what the trader saw)."""
    from ai_context import build_quantitative_market_snapshot
    from market_data import market_data
    ts = _aware(when).timestamp()
    for tf, period in (("5m", "60d"), ("15m", "60d"), ("1d", "2y")):
        c = [x for x in market_data.get_historical_candles(symbol, interval=tf, period=period) if x["time"] <= ts]
        if len(c) >= 30 and ts - c[-1]["time"] < 3 * TF_SECONDS[tf] + (3 * 86400 if tf == "1d" else 0):
            snap = build_quantitative_market_snapshot(symbol=symbol, timeframe=tf, candles=c[-300:], macro_candles=None)
            if not snap.get("error"):
                t, m = snap.get("trend", {}), snap.get("momentum", {})
                return f"{tf} chart: {t.get('bias')} ({t.get('status')}), RSI {m.get('rsi_14')}, price vs VWAP {snap.get('volume_and_vwap', {}).get('price_vs_vwap')}"
    return None


def _excursion(symbol: str, trip: Dict[str, Any]) -> Optional[str]:
    """Max favourable / adverse excursion while the trade was open (how far it went for and against you)."""
    from market_data import market_data
    a, b = _aware(trip["entry_time"]).timestamp(), _aware(trip["exit_time"]).timestamp()
    for tf, period in (("1m", "7d"), ("5m", "60d"), ("1d", "2y")):
        c = [x for x in market_data.get_historical_candles(symbol, interval=tf, period=period) if a - TF_SECONDS[tf] < x["time"] <= b]
        if c:
            hi, lo = max(x["high"] for x in c), min(x["low"] for x in c)
            e = trip["entry_price"]
            if trip["direction"] == "LONG":
                mfe, mae = (hi - e) / e * 100, (lo - e) / e * 100
            else:
                mfe, mae = (e - lo) / e * 100, (e - hi) / e * 100
            got = (trip["exit_price"] - e) / e * 100 * (1 if trip["direction"] == "LONG" else -1)
            return (f"While open ({tf} candles): best point {mfe:+.2f}% in your favour, worst {mae:+.2f}% against you; "
                    f"you captured {got:+.2f}%" + (f" ({100 * got / mfe:.0f}% of the available move)" if mfe > 0.05 else "") + ".")
    return None


def tool_trade_summary(session: Session, user, query: str) -> List[Doc]:
    """'Summarise my last trade' / 'last 3 trades' / 'trade #12' / 'my last TCS trade'."""
    from market_data import market_data
    from models import Trade, TradeJournal
    trades = session.exec(select(Trade).where(Trade.user_id == user.id).order_by(Trade.timestamp)).all()
    if not trades:
        return [Doc(kind="trade_summary", title="Trade summariser", text="You haven't taken any trades yet.", meta={"source": "Your trade book"})]
    trips = round_trips(trades)
    closed = [t for t in trips if not t.get("open")]
    opened = [t for t in trips if t.get("open")]
    m = re.search(r"#\s?(\d+)", query)
    want_n = 1
    mm = re.search(r"\blast\s+(\d{1,2})\s+trades?\b", query, re.I)
    if mm:
        want_n = min(5, int(mm.group(1)))
    sym = next((s for s in {t["symbol"] for t in trips} if re.search(r"\b" + re.escape(s) + r"\b", query, re.I)), None)
    pool = closed
    if m:
        tid = int(m.group(1))
        pool = [t for t in closed if tid in (t.get("entry_trade_id"), t.get("exit_trade_id"))]
    elif sym:
        pool = [t for t in closed if t["symbol"] == sym]
    picked = pool[-want_n:]
    journals = {j.trade_id: j for j in session.exec(select(TradeJournal).where(TradeJournal.user_id == user.id)).all()}
    docs = []
    for tr in reversed(picked):
        e_t, x_t = _aware(tr["entry_time"]).astimezone(IST), _aware(tr["exit_time"]).astimezone(IST)
        held = x_t - e_t
        held_s = (f"{held.days}d {held.seconds // 3600}h" if held.days else f"{held.seconds // 3600}h {(held.seconds % 3600) // 60}m"
                  if held.seconds >= 3600 else f"{held.seconds // 60}m {held.seconds % 60}s")
        net = tr["gross"] - tr["charges"]
        ret = (tr["exit_price"] - tr["entry_price"]) / tr["entry_price"] * 100 * (1 if tr["direction"] == "LONG" else -1)
        lines = [f"{tr['direction']} {tr['qty']} {tr['symbol']} ({tr['product']}): entry {_fmt(tr['symbol'], tr['entry_price'])} on {e_t:%d %b %Y %H:%M}, "
                 f"exit {_fmt(tr['symbol'], tr['exit_price'])} on {x_t:%d %b %Y %H:%M} IST, held {held_s}.",
                 f"Result: {ret:+.2f}% price move, gross P&L ₹{tr['gross']:,.2f}, charges ₹{tr['charges']:,.2f}, net P&L ₹{net:,.2f} "
                 f"({'WIN' if net > 0 else 'LOSS' if net < 0 else 'FLAT'})."]
        if tr["gross"] > 0 and tr["charges"] > tr["gross"] * 0.5:
            lines.append(f"Charges ate {100 * tr['charges'] / tr['gross']:.0f}% of the gross profit - size or move too small for the costs.")
        try:
            ex = _excursion(tr["symbol"], tr)
            if ex:
                lines.append(ex)
            ctx_in = _context_at(tr["symbol"], tr["entry_time"])
            if ctx_in:
                lines.append(f"At entry the {ctx_in}.")
            q = market_data.get_live_quote(tr["symbol"])
            if not q.get("price_unavailable"):
                since = (q["ltp"] - tr["exit_price"]) / tr["exit_price"] * 100
                lines.append(f"Since you exited, {tr['symbol']} moved {since:+.2f}% (now {_fmt(tr['symbol'], q['ltp'])}).")
        except Exception as e:
            logger.warning("trade summary context failed: %s", e)
        j = journals.get(tr.get("exit_trade_id")) or journals.get(tr.get("entry_trade_id"))
        if j:
            bits = [f"setup {j.setup}" if j.setup else "", f"thesis '{j.thesis}'" if j.thesis else "", f"emotion {j.emotion}" if j.emotion else "",
                    f"rating {j.rating}/5" if j.rating else "", ("followed plan" if j.followed_plan else "broke plan") if j.followed_plan is not None else "",
                    f"mistakes '{j.mistakes}'" if j.mistakes else "", f"lessons '{j.lessons}'" if j.lessons else ""]
            lines.append("Journal: " + "; ".join(b for b in bits if b) + ".")
        else:
            lines.append("Not journaled - add a journal entry (setup, emotion, plan) so future reviews can spot patterns.")
        docs.append(Doc(kind="trade_summary", title=f"Trade summary: {tr['direction']} {tr['symbol']} closed {x_t:%d %b %H:%M}",
                        text=" ".join(lines), date=x_t, symbols=(tr["symbol"],), meta={"source": "Your trade book"}))
    if not picked:
        docs.append(Doc(kind="trade_summary", title="Trade summariser",
                        text="No closed trade matches that request." + (f" Open positions: " + ", ".join(
                            f"{p['symbol']} {p['qty']} @ {_fmt(p['symbol'], p['entry_price'])}" for p in opened) if opened else ""),
                        meta={"source": "Your trade book"}))
    elif opened and not m and not sym:
        docs.append(Doc(kind="trade_summary", title="Still open",
                        text="Open (not yet closed): " + ", ".join(f"{'LONG' if p['qty'] > 0 else 'SHORT'} {abs(p['qty'])} {p['symbol']} @ "
                                                                  f"{_fmt(p['symbol'], p['entry_price'])}" for p in opened) + ".",
                        meta={"source": "Your trade book"}))
    return docs


# ------------------------------------------------------------------ strategy alerts

def tool_alerts(session: Session, user) -> List[Doc]:
    """The user's strategy alerts and what they fired recently."""
    from models import AlertEvent, StrategyAlert
    alerts = session.exec(select(StrategyAlert).where(StrategyAlert.user_id == user.id)).all()
    if not alerts:
        return [Doc(kind="alerts", title="Your strategy alerts", text="You have no strategy alerts yet. Create one from "
                    "Strategy Lab with the Create alert button.", meta={"source": "Strategy alerts"})]
    lines = []
    for a in alerts:
        rule = f"preset {a.preset}" if a.mode == "preset" else ("Python script" if a.mode == "python" else f"entry '{a.entry_rule}', exit '{a.exit_rule}'")
        state = "LONG" if a.position > 0 else "SHORT" if a.position < 0 else "FLAT"
        lines.append(f"- {a.name}: {a.symbol} {a.interval}, {rule}, {'ACTIVE' if a.active else 'PAUSED'}, "
                     f"{'paper-trades ' + str(a.quantity) + ' ' + a.product_type if a.action == 'paper' else 'notify only'}, "
                     f"strategy currently {state}, fired {a.trigger_count} times"
                     + (f", last error: {a.last_error}" if a.last_error else "") + ".")
    events = session.exec(select(AlertEvent).where(AlertEvent.user_id == user.id).order_by(AlertEvent.id.desc()).limit(10)).all()
    if events:
        lines.append("Recent alert events (newest first): " + "; ".join(
            f"{e.created_at.astimezone(IST):%d %b %H:%M} {e.action} {e.symbol} @ {e.price}"
            + (f" ({e.order_status})" if e.order_status else "") for e in events) + ".")
    else:
        lines.append("No alert has fired yet.")
    return [Doc(kind="alerts", title="Your strategy alerts", text="\n".join(lines), symbols=tuple({a.symbol for a in alerts}),
                meta={"source": "Strategy alerts"})]


# ------------------------------------------------------------------ backtest from chat

_PRESET_WORDS = [(r"golden cross|sma ?50.{0,10}200|200 ?sma", "GOLDEN_CROSS"), (r"\brsi\b", "RSI"),
                 (r"breakout|donchian", "BREAKOUT"), (r"\bmacd\b", "MACD"), (r"bollinger", "BOLLINGER"),
                 (r"supertrend", "SUPERTREND"), (r"pullback", "TREND_PULLBACK"), (r"ema|moving average|crossover", "EMA_CROSS")]


def tool_backtest(query: str, symbol: str) -> List[Doc]:
    from strategy import service
    preset = next((p for pat, p in _PRESET_WORDS if re.search(pat, query, re.I)), "EMA_CROSS")
    period = next((p for p in ("10y", "5y", "2y", "1y", "6mo", "3mo", "1mo")
                   if re.search(r"\b" + {"10y": "10 ?y(?:ears?)?", "5y": "5 ?y(?:ears?)?", "2y": "2 ?y(?:ears?)?",
                                         "1y": "(?:1 ?y(?:ear)?|one year|a year|last year)", "6mo": "6 ?m(?:onths?)?",
                                         "3mo": "3 ?m(?:onths?)?", "1mo": "1 ?m(?:onth)?"}[p] + r"\b", query, re.I)), "1y")
    interval = "1h" if re.search(r"\b(hourly|1h|1 hour)\b", query, re.I) else "15m" if re.search(r"\b15 ?m", query, re.I) else "1d"
    try:
        r = service.run(symbol=symbol, interval=interval, period=period, mode="preset", preset=preset)
    except Exception as e:
        return [Doc(kind="backtest", title=f"Backtest: {symbol}", text=f"Backtest could not run: {e}", symbols=(symbol,),
                    meta={"source": "Strategy Lab engine"})]
    pf = r.get("profit_factor")
    text = (f"Strategy Lab backtest - {r.get('strategy')} on {symbol} ({interval}, {r.get('start')} to {r.get('end')}), next-bar-open fills "
            f"with Indian charges and slippage: total return {r['total_return_pct']:+.2f}% vs buy & hold {r['buy_hold_return_pct']:+.2f}%; "
            f"CAGR {r['cagr_pct']:+.2f}%; max drawdown {r['max_drawdown_pct']:.2f}%; Sharpe {r['sharpe_ratio']}; {r['total_trades']} trades, "
            f"win rate {r['win_rate']:.1f}%, profit factor {pf if pf is not None else 'n/a'}, expectancy ₹{r['expectancy']:,.2f}/trade, "
            f"largest loss ₹{r['largest_loss']:,.2f}, max consecutive losses {r['max_consecutive_losses']}, time in market {r['exposure_pct']}%."
            + (" Notes: " + " ".join(r.get("notes") or []) if r.get("notes") else "")
            + " Open Strategy Lab to tweak rules, stops and targets.")
    return [Doc(kind="backtest", title=f"Backtest: {r.get('strategy')} on {symbol}", text=text, symbols=(symbol,),
                meta={"source": "Strategy Lab engine"})]
