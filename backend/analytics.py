"""
Portfolio analytics for the current account cycle (since sign-up or the last reset).

  * XIRR - money-weighted annual return. Cash flows: starting capital and every paper-cash top-up go in, today's
    account value comes out.
  * Time-weighted return (TWR) per day, which removes the effect of top-ups, compared with NIFTY 50 over the same
    days; plus max drawdown, volatility, beta and the outperformance.
  * Sector split and concentration of what is held now.

Daily account value = cash + shares held x that day's close. Cash per day is rebuilt BACKWARDS from today's real
balance through every trade, top-up and option cash flow, so today's figure is exact. Open option positions are
marked to market today only (historical option prices are not available); before today they count at the premium
paid/received in cash.
"""
import math
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from sqlmodel import Session, select

import market_clock
from models import CashLedger, CompanyMetadata, FnoTrade, Fundamentals, OrderType, Position, Trade, User

BENCHMARK = "NIFTY50"


# ------------------------------------------------------------------ maths

def xirr(flows: List[Tuple[datetime, float]]) -> Optional[float]:
    """Annualised internal rate of return for dated cash flows (negative = money in). Returns a fraction."""
    flows = [(d, a) for d, a in flows if abs(a) > 1e-9]
    if len(flows) < 2 or not any(a > 0 for _, a in flows) or not any(a < 0 for _, a in flows):
        return None
    t0 = min(d for d, _ in flows)
    yrs = [((d - t0).total_seconds() / 86400.0) / 365.0 for d, _ in flows]
    amts = [a for _, a in flows]
    if max(yrs) < 1e-6:
        return None

    def npv(r):
        return sum(a / (1 + r) ** t for a, t in zip(amts, yrs))

    lo, hi = -0.9999, 1.0
    while npv(hi) > 0 and hi < 1e6:          # widen until the root is bracketed
        hi *= 2
    f_lo, f_hi = npv(lo), npv(hi)
    if f_lo * f_hi > 0:
        return None
    for _ in range(200):                      # bisection: slow but cannot diverge
        mid = (lo + hi) / 2
        f = npv(mid)
        if abs(f) < 1e-7:
            break
        if (f > 0) == (f_lo > 0):
            lo, f_lo = mid, f
        else:
            hi = mid
    return (lo + hi) / 2


def max_drawdown(index: List[float]) -> float:
    peak, mdd = -math.inf, 0.0
    for v in index:
        peak = max(peak, v)
        if peak > 0:
            mdd = min(mdd, v / peak - 1)
    return mdd


def _stdev(xs: List[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def beta(port: List[float], bench: List[float]) -> Optional[float]:
    n = min(len(port), len(bench))
    if n < 5:
        return None
    p, b = port[-n:], bench[-n:]
    mp, mb = sum(p) / n, sum(b) / n
    var = sum((x - mb) ** 2 for x in b)
    return None if var == 0 else sum((x - mp) * (y - mb) for x, y in zip(p, b)) / var


# ------------------------------------------------------------------ data

def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _ist_date(dt: datetime) -> date:
    return _aware(dt).astimezone(market_clock.IST).date()


def cycle_start(session: Session, user: User) -> Tuple[datetime, float]:
    """(start time, capital at start) of the current account cycle."""
    deposits = session.exec(select(CashLedger).where(CashLedger.user_id == user.id).order_by(CashLedger.created_at)).all()
    last_reset = None
    for row in deposits:
        if row.kind == "RESET":
            last_reset = row
    if last_reset:
        return _aware(last_reset.created_at), float(last_reset.balance_after)
    later = sum(r.amount for r in deposits if r.kind == "DEPOSIT")
    return _aware(user.created_at), float(user.starting_balance) - later


def _fno_cash(t: FnoTrade) -> float:
    gross = t.price * t.quantity
    if t.side == "BUY":
        return -gross - t.charges
    if t.side == "SELL":
        return gross - t.charges
    # SETTLE: longs receive intrinsic minus exercise STT (charges > 0), shorts pay intrinsic (no STT)
    if t.price <= 0:
        return 0.0
    return gross - t.charges if t.charges > 0 else -gross


def _daily_closes(symbol: str, period: str) -> Dict[date, float]:
    from market_data import market_data
    out = {}
    candles = market_data.get_historical_candles(symbol, interval="1d", period=period) or []
    cache = getattr(market_data, "_candle_cache", None)
    if cache is not None and (market_data._normalize_symbol(symbol), "1d", period) not in cache:
        return {}                     # Yahoo failed and simulated candles came back: never value a portfolio on them
    for c in candles:
        ts = c.get("time") or c.get("timestamp")
        if ts is None or c.get("close") is None:
            continue
        d = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(market_clock.IST).date() if isinstance(ts, (int, float)) \
            else datetime.fromisoformat(str(ts)[:19]).date()
        out[d] = float(c["close"])
    return out


def _period_for(days: int) -> str:
    for p, n in (("1mo", 28), ("3mo", 88), ("6mo", 180), ("1y", 360), ("2y", 725), ("5y", 1820)):
        if days + 5 <= n:
            return p
    return "10y"


def _close_on(series: Dict[date, float], d: date, fallback: float) -> float:
    """Close on day d, else the most recent earlier close (holidays / missing bars)."""
    if d in series:
        return series[d]
    earlier = [k for k in series if k <= d]
    return series[max(earlier)] if earlier else fallback


# ------------------------------------------------------------------ main

def portfolio_analytics(session: Session, user: User, summary: Dict, fno_positions: Optional[Dict] = None) -> Dict:
    """summary: engine.get_portfolio_summary output (live prices); fno_positions: fno.positions output."""
    now = datetime.now(timezone.utc)
    start, capital0 = cycle_start(session, user)
    cycle = user.account_cycle or 1

    trades = session.exec(select(Trade).where(Trade.user_id == user.id, Trade.account_cycle == cycle)
                          .order_by(Trade.timestamp)).all()
    ftrades = session.exec(select(FnoTrade).where(FnoTrade.user_id == user.id, FnoTrade.timestamp >= start)
                           .order_by(FnoTrade.timestamp)).all()
    deposits = session.exec(select(CashLedger).where(CashLedger.user_id == user.id, CashLedger.kind == "DEPOSIT",
                                                     CashLedger.created_at >= start)).all()

    # Today's value: cash + shares at live prices + open options marked to market
    fno_value = 0.0
    for p in (fno_positions or {}).get("positions", []):
        if p.get("quantity") and p.get("ltp") is not None:
            fno_value += p["ltp"] * p["quantity"]
    value_now = round(summary["cash_balance"] + summary["current_value"] + fno_value, 2)
    contributed = capital0 + sum(d.amount for d in deposits)

    # ---- XIRR (money-weighted)
    flows = [(start, -capital0)] + [(_aware(d.created_at), -d.amount) for d in deposits] + [(now, value_now)]
    xr = xirr(flows)
    days_live = max((now - start).total_seconds() / 86400.0, 0.0)

    # ---- daily reconstruction
    events = []                                         # (time, cash delta, symbol, qty delta, external flow)
    for t in trades:
        buy = t.order_type == OrderType.BUY or str(t.order_type).endswith("BUY")
        cash = -(t.turnover + t.total_charges) if buy else (t.turnover - t.total_charges)
        events.append((_aware(t.timestamp), cash, t.symbol, t.quantity if buy else -t.quantity, 0.0))
    for t in ftrades:
        events.append((_aware(t.timestamp), _fno_cash(t), None, 0, 0.0))
    for d in deposits:
        events.append((_aware(d.created_at), d.amount, None, 0, d.amount))
    events.sort(key=lambda e: e[0])

    start_d, today = _ist_date(start), market_clock.now_ist().date()
    period = _period_for((today - start_d).days)
    bench = _daily_closes(BENCHMARK, period)
    days = sorted(d for d in bench if start_d <= d <= today)
    if not days or days[-1] != today:
        days.append(today)
    before = [d for d in bench if d < start_d]
    if before:                                          # baseline: the close before the cycle began (= capital)
        days.insert(0, max(before))
    elif days[0] != start_d:
        days.insert(0, start_d)

    symbols = sorted({e[2] for e in events if e[2]} | {p["symbol"] for p in summary.get("positions", [])})
    closes = {s: _daily_closes(s, period) for s in symbols}
    live = {p["symbol"]: p["ltp"] for p in summary.get("positions", []) if p.get("ltp")}

    # Quantities and cash at the end of each day, walking backwards from today's actual state
    qty_now: Dict[str, int] = defaultdict(int)
    for p in session.exec(select(Position).where(Position.user_id == user.id, Position.quantity > 0)).all():
        qty_now[p.symbol] += p.quantity
    cash, qty = float(summary["cash_balance"]), dict(qty_now)
    ev_by_day: Dict[date, List] = defaultdict(list)
    for e in events:
        ev_by_day[_ist_date(e[0])].append(e)
    states: Dict[date, Tuple[float, Dict[str, int]]] = {}
    pending = sorted({d for d in ev_by_day if d > today}, reverse=True)
    for d in pending:                                   # (clock skew safety) undo anything dated after today
        for e in ev_by_day[d]:
            cash -= e[1]
            if e[2]:
                qty[e[2]] = qty.get(e[2], 0) - e[3]
    cursor_days = sorted(set(days) | set(ev_by_day), reverse=True)
    for d in cursor_days:
        if d > today:
            continue
        states[d] = (cash, dict(qty))                   # end-of-day state
        for e in ev_by_day.get(d, []):                  # undo this day's events -> state at the previous close
            cash -= e[1]
            if e[2]:
                qty[e[2]] = qty.get(e[2], 0) - e[3]
    opening_cash = cash                                  # rebuilt cash at the cycle start (for a drift check)

    series, flow_by_day = [], defaultdict(float)
    for e in events:
        if e[4]:
            flow_by_day[_ist_date(e[0])] += e[4]
    for d in days:
        st = states.get(d)
        if st is None:
            prior = [k for k in states if k <= d]
            st = states[max(prior)] if prior else (opening_cash, {})
        c, q = st
        equity = 0.0
        for s, n in q.items():
            if n <= 0:
                continue
            px = live.get(s) if d == today and s in live else _close_on(closes.get(s, {}), d, live.get(s, 0.0))
            equity += n * px
        val = c + equity + (fno_value if d == today else 0.0)
        series.append({"date": d.isoformat(), "value": round(val, 2), "flow": round(flow_by_day.get(d, 0.0), 2),
                       "nifty": _close_on(bench, d, 0.0) or None})
    if series:
        series[0]["value"] = round(max(series[0]["value"], 0.0), 2)
        series[-1]["value"] = value_now

    # ---- time-weighted return index vs NIFTY (both = 100 at the start)
    idx, nidx, rets, nrets = [100.0], [100.0], [], []
    base_n = series[0]["nifty"] if series and series[0]["nifty"] else None
    for i in range(1, len(series)):
        prev, cur = series[i - 1], series[i]
        r = (cur["value"] - cur["flow"]) / prev["value"] - 1 if prev["value"] > 0 else 0.0
        rets.append(r)
        idx.append(idx[-1] * (1 + r))
        if base_n and cur["nifty"] and prev["nifty"]:
            nr = cur["nifty"] / prev["nifty"] - 1
            nrets.append(nr)
            nidx.append(nidx[-1] * (1 + nr))
        else:
            nidx.append(nidx[-1])
    for i, row in enumerate(series):
        row["portfolio_index"] = round(idx[i], 3)
        row["nifty_index"] = round(nidx[i], 3)
    twr = idx[-1] / 100 - 1
    ntwr = nidx[-1] / 100 - 1

    # ---- sector split of current holdings
    positions = summary.get("positions", [])
    syms = [p["symbol"] for p in positions]
    meta = {c.symbol: c.sector for c in session.exec(select(CompanyMetadata).where(CompanyMetadata.symbol.in_(syms))).all()} if syms else {}
    fund = {f.symbol: f for f in session.exec(select(Fundamentals).where(Fundamentals.symbol.in_(syms))).all()} if syms else {}
    by_sector: Dict[str, float] = defaultdict(float)
    holdings_value = sum(p["current_value"] for p in positions) or 0.0
    w_beta = w_pe = w_pe_den = 0.0
    top = []
    for p in positions:
        sector = meta.get(p["symbol"]) or (fund[p["symbol"]].sector if p["symbol"] in fund else "") or "Other"
        if sector == "Diversified":
            sector = (fund[p["symbol"]].sector if p["symbol"] in fund and fund[p["symbol"]].sector else "Other")
        by_sector[sector] += p["current_value"]
        w = p["current_value"] / holdings_value if holdings_value else 0
        f = fund.get(p["symbol"])
        if f and f.beta is not None:
            w_beta += w * f.beta
        if f and f.pe:
            w_pe += w * f.pe
            w_pe_den += w
        top.append({"symbol": p["symbol"], "value": round(p["current_value"], 2), "weight": round(w * 100, 2), "sector": sector})
    top.sort(key=lambda r: -r["value"])
    sectors = [{"sector": k, "value": round(v, 2), "weight": round(v / holdings_value * 100, 2) if holdings_value else 0}
               for k, v in sorted(by_sector.items(), key=lambda kv: -kv[1])]
    hhi = sum((s["weight"] / 100) ** 2 for s in top)

    ann = lambda r, n: (1 + r) ** (252 / n) - 1 if n >= 20 and r > -1 else None  # noqa: E731
    return {
        "cycle_start": start.isoformat(),
        "days": round(days_live, 1),
        "capital_contributed": round(contributed, 2),
        "value_now": value_now,
        "options_value": round(fno_value, 2),
        "absolute_return": round(value_now - contributed, 2),
        "absolute_return_pct": round((value_now / contributed - 1) * 100, 2) if contributed else None,
        "xirr_pct": None if xr is None else round(xr * 100, 2),
        "xirr_note": "Annualised. Under 30 days of history it swings wildly, so read the plain return instead."
                     if days_live < 30 else "Annualised money-weighted return including every top-up.",
        "twr_pct": round(twr * 100, 2),
        "twr_annualised_pct": None if ann(twr, len(rets)) is None else round(ann(twr, len(rets)) * 100, 2),
        "nifty_return_pct": round(ntwr * 100, 2) if base_n else None,
        "outperformance_pct": round((twr - ntwr) * 100, 2) if base_n else None,
        "max_drawdown_pct": round(max_drawdown(idx) * 100, 2),
        "nifty_max_drawdown_pct": round(max_drawdown(nidx) * 100, 2) if base_n else None,
        "volatility_pct": round(_stdev(rets) * math.sqrt(252) * 100, 2) if len(rets) >= 5 else None,
        "beta_vs_nifty": None if beta(rets, nrets) is None else round(beta(rets, nrets), 2),
        "holdings_beta": round(w_beta, 2) if positions and w_beta else None,
        "holdings_pe": round(w_pe / w_pe_den, 1) if w_pe_den else None,
        "series": series,
        "sectors": sectors,
        "holdings": top,
        "concentration_hhi": round(hhi, 3),
        "cash_weight_pct": round(summary["cash_balance"] / value_now * 100, 2) if value_now else None,
        "reconstruction_drift": round(opening_cash - capital0, 2),
        "notes": ["Daily values use NSE closing prices; today uses live prices.",
                  "Open option positions are marked to market for today only."],
    }
