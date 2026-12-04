"""
F&O (options) paper trading with NSE contract specifications.

Data honesty: NSE's live option chain cannot be fetched from a server (bot-blocked) and Yahoo has no Indian
option data, so premiums are THEORETICAL: Black-Scholes on the live underlying, with implied volatility from
India VIX (indices) or realised volatility (stocks) plus a skew/smile, and a bid/ask spread on every fill.
Real NSE premiums differ, especially around events and in illiquid strikes.

Contract rules
  * Index options: NIFTY weekly (Tuesday) + monthly; BANKNIFTY / FINNIFTY monthly (last Tuesday of the month).
  * Stock options: monthly (last Tuesday); lot size from NSE's ₹15 lakh minimum contract value.
  * Cash settled at expiry against the closing spot; STT 0.15% on the intrinsic value of exercised long options.
  * Charges (Zerodha options, rates from 1 Apr 2026): ₹20/order, STT 0.15% of premium on sell, NSE 0.03553%, SEBI ₹10/cr,
    stamp 0.003% on buy, GST 18% on brokerage + exchange + SEBI.
  * Short options block margin (simplified SPAN + exposure); premium received is credited.
"""
import calendar
import math
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlmodel import Session, select

import market_clock
from options_math import bs_price, greeks, smile_iv

RISK_FREE = 0.065
INDEX_SPECS = {
    # underlying: (spot symbol, lot size, strike step, weekly expiries?, dividend yield, IV multiple of India VIX)
    "NIFTY": ("NIFTY50", 65, 50, True, 0.012, 1.00),
    "BANKNIFTY": ("BANKNIFTY", 30, 100, False, 0.008, 1.18),
    "FINNIFTY": ("FINNIFTY", 60, 50, False, 0.009, 1.10),
}
# Liquid F&O stocks offered in the chain picker (any NSE F&O stock symbol also works)
FNO_STOCKS = ["RELIANCE", "HDFCBANK", "ICICIBANK", "INFY", "TCS", "SBIN", "BHARTIARTL", "ITC", "LT", "AXISBANK",
              "KOTAKBANK", "TATASTEEL", "MARUTI", "HINDUNILVR", "BAJFINANCE", "SUNPHARMA", "M&M", "TITAN"]
MIN_CONTRACT_VALUE = 1_500_000      # NSE minimum contract value for stock derivatives (Nov 2024 rule)


class FnoError(ValueError):
    pass


# ------------------------------------------------------------------ contract specs

def _last_tuesday(y: int, m: int) -> date:
    d = date(y, m, calendar.monthrange(y, m)[1])
    while d.weekday() != 1:
        d -= timedelta(days=1)
    return d


def _on_trading_day(d: date) -> date:
    """An expiry that falls on an exchange holiday moves to the previous trading day (NSE rule)."""
    while not market_clock.is_trading_day(d):
        d -= timedelta(days=1)
    return d


def expiries(underlying: str, today: Optional[date] = None) -> List[str]:
    today = today or market_clock.now_ist().date()
    monthly, y, m = [], today.year, today.month
    while len(monthly) < 3:
        lt = _on_trading_day(_last_tuesday(y, m))
        if lt >= today:
            monthly.append(lt)
        m += 1
        if m == 13:
            y, m = y + 1, 1
    out = set(monthly)
    spec = INDEX_SPECS.get(underlying)
    if spec and spec[3]:  # weekly Tuesday expiries
        d = today
        while d.weekday() != 1:
            d += timedelta(days=1)
        for i in range(4):
            w = _on_trading_day(d + timedelta(days=7 * i))
            if w >= today:
                out.add(w)
    return [d.isoformat() for d in sorted(out)]


def spot_symbol(underlying: str) -> str:
    return INDEX_SPECS[underlying][0] if underlying in INDEX_SPECS else underlying


def strike_step(underlying: str, spot: float) -> float:
    if underlying in INDEX_SPECS:
        return INDEX_SPECS[underlying][2]
    for limit, step in ((250, 2.5), (500, 5), (1000, 10), (2500, 20), (5000, 50), (10000, 100)):
        if spot < limit:
            return step
    return 250


def lot_size(underlying: str, spot: float) -> int:
    if underlying in INDEX_SPECS:
        return INDEX_SPECS[underlying][1]
    raw = MIN_CONTRACT_VALUE / max(spot, 1)
    unit = 25 if raw > 100 else 5 if raw > 20 else 1
    return int(math.ceil(raw / unit) * unit)


def years_to_expiry(expiry: str, now: Optional[datetime] = None) -> float:
    # Priced as of the last close when the market is shut, so premiums don't keep decaying overnight / on weekends
    now = now or market_clock.pricing_time()
    exp_dt = datetime.combine(date.fromisoformat(expiry), datetime.min.time(), tzinfo=market_clock.IST).replace(hour=15, minute=30)
    secs = (exp_dt - now).total_seconds()
    return max(secs, 0.0) / (365.0 * 86400)


# ------------------------------------------------------------------ market inputs

_IV_CACHE: Dict[str, Tuple[float, float]] = {}


def underlying_inputs(underlying: str) -> Dict[str, Any]:
    """Live spot, ATM implied volatility and dividend yield for an underlying."""
    from market_data import market_data
    underlying = underlying.upper()
    sym = spot_symbol(underlying)
    q = market_data.get_live_quote(sym)
    if q.get("price_unavailable") or q.get("stale"):
        raise FnoError(f"Live price for {underlying} is unavailable right now.")
    spot = float(q["ltp"])
    hit = _IV_CACHE.get(underlying)
    if hit and time.time() - hit[0] < 300:
        iv = hit[1]
    else:
        if underlying in INDEX_SPECS:
            vix = market_data.get_live_quote("INDIAVIX")
            base = float(vix["ltp"]) / 100 if not vix.get("price_unavailable") else 0.14
            iv = base * INDEX_SPECS[underlying][5]
        else:
            c = market_data.get_historical_candles(sym, interval="1d", period="3mo")
            closes = [x["close"] for x in c][-31:]
            rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes)) if closes[i - 1] > 0]
            if len(rets) > 5:
                mu = sum(rets) / len(rets)
                hv = math.sqrt(sum((r - mu) ** 2 for r in rets) / (len(rets) - 1)) * math.sqrt(252)
            else:
                hv = 0.25
            iv = max(0.15, hv * 1.1)   # options usually price a small premium over realised volatility
        _IV_CACHE[underlying] = (time.time(), iv)
    div = INDEX_SPECS[underlying][4] if underlying in INDEX_SPECS else 0.0
    return {"underlying": underlying, "spot": spot, "atm_iv": iv, "q": div, "spot_change_pct": q.get("change_percent", 0),
            "lot_size": lot_size(underlying, spot), "step": strike_step(underlying, spot)}


def _round_tick(x: float) -> float:
    return max(0.05, round(round(x / 0.05) * 0.05, 2))


def price_option(inp: Dict[str, Any], expiry: str, strike: float, opt: str) -> Dict[str, Any]:
    T = years_to_expiry(expiry)
    iv = smile_iv(inp["atm_iv"], inp["spot"], strike, max(T, 1 / 365 / 24))
    mid = bs_price(inp["spot"], strike, T, RISK_FREE, iv, opt, inp["q"])
    g = greeks(inp["spot"], strike, T, RISK_FREE, iv, opt, inp["q"])
    spread_pct = 0.004 if inp["underlying"] in INDEX_SPECS else 0.01
    half = max(0.05, mid * spread_pct / 2)
    return {"strike": strike, "type": opt, "ltp": _round_tick(mid), "bid": _round_tick(max(0.05, mid - half)),
            "ask": _round_tick(mid + half), "iv": round(iv * 100, 2), "delta": round(g["delta"], 4),
            "gamma": round(g["gamma"], 6), "theta": round(g["theta"], 2), "vega": round(g["vega"], 2), "T": T}


def chain(underlying: str, expiry: Optional[str] = None, width: int = 15) -> Dict[str, Any]:
    underlying = underlying.upper()
    exps = expiries(underlying)
    expiry = expiry if expiry in exps else exps[0]
    inp = underlying_inputs(underlying)
    step = inp["step"]
    atm = round(inp["spot"] / step) * step
    T = years_to_expiry(expiry)
    fwd = inp["spot"] * math.exp((RISK_FREE - inp["q"]) * T)
    rows = []
    for i in range(-width, width + 1):
        k = round(atm + i * step, 2)
        if k <= 0:
            continue
        rows.append({"strike": k, "CE": price_option(inp, expiry, k, "CE"), "PE": price_option(inp, expiry, k, "PE")})
    return {"underlying": underlying, "expiry": expiry, "expiries": exps, "spot": inp["spot"],
            "spot_change_pct": inp["spot_change_pct"], "future": round(fwd, 2), "atm": atm, "atm_iv": round(inp["atm_iv"] * 100, 2),
            "lot_size": inp["lot_size"], "step": step, "days_to_expiry": round(T * 365, 2), "rows": rows,
            "pricing_note": "Theoretical premiums: Black-Scholes on the live underlying, IV from India VIX / realised volatility "
                            "with a volatility smile. Real NSE premiums can differ."}


# ------------------------------------------------------------------ charges & margin

def option_charges(side: str, premium: float, units: int) -> Dict[str, float]:
    turnover = premium * units
    brokerage = 20.0
    stt = round(turnover * 0.0015, 2) if side == "SELL" else 0.0     # 0.15% of premium (Budget 2026-27)
    exch = round(turnover * 0.0003553, 2)                              # NSE 0.03553% of premium
    sebi = round(turnover * 0.000001, 2)
    stamp = round(turnover * 0.00003, 2) if side == "BUY" else 0.0
    gst = round((brokerage + exch + sebi) * 0.18, 2)
    return {"brokerage": brokerage, "stt": stt, "exchange": exch, "sebi": sebi, "stamp": stamp, "gst": gst,
            "total": round(brokerage + stt + exch + sebi + stamp + gst, 2)}


def short_margin(underlying: str, spot: float, strike: float, opt: str, premium: float, units: int) -> float:
    """Simplified SPAN + exposure margin for a naked short option (hedges are not netted)."""
    a, floor = (0.10, 0.05) if underlying in INDEX_SPECS else (0.15, 0.075)
    otm = max(0.0, strike - spot) if opt == "CE" else max(0.0, spot - strike)
    per_unit = max(premium + a * spot - otm, floor * spot)
    return round(per_unit * units, 2)


def scenario_margin(underlying: str, spot: float, legs: List[Tuple[float, str, int, float]]) -> float:
    """SPAN-style margin = worst settlement obligation across price scenarios + exposure margin on unhedged shorts.

    * Scenarios: spot moved across NSE-like price scan ranges (±8% indices, ±15% stocks).
    * Obligation = the most cash the book could have to PAY at expiry (sum of intrinsic values x signed qty).
      Long options never create an obligation (their premium is already paid), so debit spreads need ~no margin,
      credit spreads / condors need about the spread width, naked shorts need the full scenario loss.
    * Exposure margin (2% index / 3.5% stock notional) only on short quantity not covered by longs of the same type.
    legs = [(strike, 'CE'/'PE', signed_units, current_price)]."""
    shorts = sum(-q for _, _, q, _ in legs if q < 0)
    if shorts <= 0:
        return 0.0
    psr = 0.08 if underlying in INDEX_SPECS else 0.15
    worst = 0.0
    for i in range(81):
        S = spot * (1 - psr + 2 * psr * i / 80)
        cash = 0.0
        for k, opt, q, _ in legs:
            cash += (max(0.0, S - k) if opt == "CE" else max(0.0, k - S)) * q
        worst = min(worst, cash)
    net_short = 0
    for opt in ("CE", "PE"):
        s_units = sum(-q for _, o, q, _ in legs if o == opt and q < 0)
        l_units = sum(q for _, o, q, _ in legs if o == opt and q > 0)
        net_short += max(0, s_units - l_units)
    exposure = (0.02 if underlying in INDEX_SPECS else 0.035) * spot * net_short
    return round(-worst + exposure, 2)


def recompute_group_margin(sess: Session, user_id: int, underlying: str, expiry: str, inp: Dict[str, Any]) -> float:
    """Re-margins every open leg of one underlying+expiry together and spreads it over the short legs."""
    from models import FnoPosition
    rows = sess.exec(select(FnoPosition).where(FnoPosition.user_id == user_id, FnoPosition.underlying == underlying,
                                               FnoPosition.expiry == expiry, FnoPosition.quantity != 0)).all()
    legs = [(p.strike, p.opt_type, p.quantity, price_option(inp, expiry, p.strike, p.opt_type)["ltp"]) for p in rows]
    total = scenario_margin(underlying, inp["spot"], legs)
    short_rows = [p for p in rows if p.quantity < 0]
    weight = sum(-p.quantity for p in short_rows) or 1
    for p in rows:
        p.margin = round(total * (-p.quantity) / weight, 2) if p.quantity < 0 else 0.0
        sess.add(p)
    return total


def total_fno_margin(sess: Session, user_id: int) -> float:
    from models import FnoPosition
    return round(sum(p.margin or 0 for p in sess.exec(select(FnoPosition).where(FnoPosition.user_id == user_id,
                                                                                FnoPosition.quantity != 0)).all()), 2)


# ------------------------------------------------------------------ orders

def place(sess: Session, user, underlying: str, expiry: str, strike: float, opt: str, side: str, lots: int,
          product: str = "NRML", force_open: bool = False) -> Dict[str, Any]:
    from engine import PaperTradingEngine
    from models import FnoPosition, FnoTrade, lock_user
    user = lock_user(sess, user.id) or user   # row lock so concurrent cash updates can't clash
    underlying, opt, side = underlying.upper(), opt.upper(), side.upper()
    if opt not in ("CE", "PE") or side not in ("BUY", "SELL"):
        raise FnoError("Option type must be CE/PE and side BUY/SELL.")
    if lots <= 0 or lots > 500:
        raise FnoError("Lots must be between 1 and 500.")
    if not (force_open or market_clock.is_market_open()):
        raise FnoError("F&O orders are accepted during market hours (09:15-15:30 IST, Mon-Fri).")
    if expiry not in expiries(underlying):
        raise FnoError("That expiry isn't available - pick one from the chain.")
    inp = underlying_inputs(underlying)
    strike = float(strike)
    # NaN slipped past the multiple-of-step check below and priced the option as NaN (a NaN cash balance)
    if not math.isfinite(strike) or strike <= 0:
        raise FnoError("Strike must be a positive number - pick one from the option chain.")
    if abs(strike - round(strike / inp["step"]) * inp["step"]) > 1e-6:
        raise FnoError(f"Strike must be a multiple of {inp['step']}.")
    quote = price_option(inp, expiry, strike, opt)
    price = quote["ask"] if side == "BUY" else quote["bid"]   # you buy at the ask and sell at the bid
    units = lots * inp["lot_size"]
    ch = option_charges(side, price, units)
    pos = sess.exec(select(FnoPosition).where(FnoPosition.user_id == user.id, FnoPosition.underlying == underlying,
                                              FnoPosition.expiry == expiry, FnoPosition.strike == strike,
                                              FnoPosition.opt_type == opt, FnoPosition.product == product)).first()
    if not pos:
        pos = FnoPosition(user_id=user.id, underlying=underlying, expiry=expiry, strike=strike, opt_type=opt,
                          lot_size=inp["lot_size"], quantity=0, avg_price=0.0, product=product)
    signed = units if side == "BUY" else -units
    old_q = pos.quantity
    new_q = old_q + signed
    realized = 0.0
    # closing part (opposite sign) realises P&L at the average price
    if old_q != 0 and (old_q > 0) != (signed > 0):
        closing = min(abs(old_q), abs(signed))
        realized = (price - pos.avg_price) * closing * (1 if old_q > 0 else -1)
    # cash: buyer pays premium, seller receives it
    cash_delta = (-price * units if side == "BUY" else price * units) - ch["total"]
    eng = PaperTradingEngine()
    free_before = user.balance - eng.blocked_margin(sess, user.id)
    # average price for the open part
    if new_q == 0:
        pos.avg_price = 0.0
    elif old_q == 0 or (old_q > 0) == (signed > 0):
        pos.avg_price = round((abs(old_q) * pos.avg_price + units * price) / abs(new_q), 2)
    elif abs(signed) > abs(old_q):          # flipped from long to short or vice versa
        pos.avg_price = price
    pos.quantity = new_q
    pos.realized_pnl = round((pos.realized_pnl or 0) + realized - ch["total"], 2)
    pos.updated_at = datetime.now(timezone.utc)
    user.balance = round(user.balance + cash_delta, 2)
    user.realized_pnl = round(user.realized_pnl + realized - ch["total"], 2)
    user.total_charges_paid = round(user.total_charges_paid + ch["total"], 2)
    sess.add(pos)
    sess.add(user)
    sess.flush()
    # SPAN-style margin for the whole underlying+expiry book (hedges reduce it), then a funds check
    recompute_group_margin(sess, user.id, underlying, expiry, inp)
    sess.flush()
    free_after = user.balance - eng.blocked_margin(sess, user.id)
    if free_after < 0 and free_after < free_before:
        need = -free_after
        sess.rollback()
        raise FnoError(f"Insufficient funds: this order needs about ₹{need:,.0f} more than your available cash "
                       f"(margin for short options is blocked).")
    new_margin = pos.margin
    t = FnoTrade(user_id=user.id, underlying=underlying, expiry=expiry, strike=strike, opt_type=opt, side=side,
                 quantity=units, lots=lots, price=price, spot=inp["spot"], iv=quote["iv"], charges=ch["total"],
                 realized_pnl=round(realized - ch["total"], 2))
    sess.add(t)
    sess.commit()
    sess.refresh(pos)
    return {"trade": t, "position": pos, "price": price, "charges": ch, "margin": new_margin, "quote": quote}


def contract_name(underlying: str, expiry: str, strike: float, opt: str) -> str:
    d = date.fromisoformat(expiry)
    k = int(strike) if float(strike).is_integer() else strike
    return f"{underlying} {d.day} {d.strftime('%b').upper()} {k} {opt}"


def positions(sess: Session, user_id: int) -> Dict[str, Any]:
    from models import FnoPosition
    rows = sess.exec(select(FnoPosition).where(FnoPosition.user_id == user_id)).all()
    out, inputs = [], {}
    tot_mtm = tot_unreal = tot_margin = 0.0
    net = {"delta": 0.0, "gamma": 0.0, "theta": 0.0, "vega": 0.0}
    for p in rows:
        if p.quantity == 0 and abs(p.realized_pnl or 0) < 0.005:
            continue
        ltp = None
        g = {}
        if p.quantity != 0:
            try:
                inp = inputs.get(p.underlying) or underlying_inputs(p.underlying)
                inputs[p.underlying] = inp
                qd = price_option(inp, p.expiry, p.strike, p.opt_type)
                ltp = qd["ltp"]
                for k in net:
                    net[k] += qd[k] * p.quantity
                g = {k: qd[k] for k in ("delta", "theta", "vega", "iv")}
            except Exception:
                ltp = p.avg_price
        unreal = round(((ltp or 0) - p.avg_price) * p.quantity, 2) if p.quantity else 0.0
        tot_unreal += unreal
        tot_margin += p.margin or 0
        tot_mtm += unreal + (p.realized_pnl or 0)
        out.append({"id": p.id, "contract": contract_name(p.underlying, p.expiry, p.strike, p.opt_type),
                    "underlying": p.underlying, "expiry": p.expiry, "strike": p.strike, "opt_type": p.opt_type,
                    "lot_size": p.lot_size, "quantity": p.quantity, "lots": round(p.quantity / p.lot_size, 2) if p.lot_size else 0,
                    "avg_price": p.avg_price, "ltp": ltp, "unrealized_pnl": unreal, "realized_pnl": round(p.realized_pnl or 0, 2),
                    "margin": p.margin, "product": p.product, **g,
                    "days_to_expiry": round(years_to_expiry(p.expiry) * 365, 2)})
    out.sort(key=lambda r: (r["quantity"] == 0, r["expiry"], r["underlying"], r["strike"]))
    return {"positions": out, "unrealized_pnl": round(tot_unreal, 2), "mtm": round(tot_mtm, 2),
            "margin_blocked": round(tot_margin, 2), "net_greeks": {k: round(v, 2) for k, v in net.items()}}


def settle_expired(sess: Session, user_id: Optional[int] = None) -> int:
    """Cash-settles every option whose expiry has passed (after 15:30 on expiry day) at the underlying's close."""
    from models import FnoPosition, FnoTrade, User, lock_user
    now = market_clock.now_ist()
    q = select(FnoPosition).where(FnoPosition.quantity != 0)
    if user_id:
        q = q.where(FnoPosition.user_id == user_id)
    n = 0
    for p in sess.exec(q).all():
        if years_to_expiry(p.expiry, now) > 0:
            continue
        try:
            spot = underlying_inputs(p.underlying)["spot"]
        except Exception:
            continue
        intrinsic = max(0.0, spot - p.strike) if p.opt_type == "CE" else max(0.0, p.strike - spot)
        units = abs(p.quantity)
        user = lock_user(sess, p.user_id)
        stt = round(intrinsic * units * 0.0015, 2) if (p.quantity > 0 and intrinsic > 0) else 0.0   # 0.15% of intrinsic
        cash = intrinsic * p.quantity - stt               # long receives, short pays
        realized = (intrinsic - p.avg_price) * p.quantity - stt
        user.balance = round(user.balance + cash, 2)
        user.realized_pnl = round(user.realized_pnl + realized, 2)
        user.total_charges_paid = round(user.total_charges_paid + stt, 2)
        sess.add(FnoTrade(user_id=p.user_id, underlying=p.underlying, expiry=p.expiry, strike=p.strike, opt_type=p.opt_type,
                          side="SETTLE", quantity=units, lots=int(units / max(p.lot_size, 1)), price=intrinsic, spot=spot,
                          charges=stt, realized_pnl=round(realized, 2),
                          note="Expired ITM - cash settled" if intrinsic > 0 else "Expired worthless"))
        p.realized_pnl = round((p.realized_pnl or 0) + realized, 2)
        p.quantity = 0
        p.margin = 0.0
        sess.add(p)
        sess.add(user)
        n += 1
    sess.commit()
    return n


# ------------------------------------------------------------------ strategy payoff

def payoff(legs: List[Dict[str, Any]], points: int = 121) -> Dict[str, Any]:
    """Payoff at expiry and today (T+0) for a set of legs, with breakevens, max profit/loss and net Greeks."""
    if not legs:
        raise FnoError("Add at least one leg.")
    und = legs[0]["underlying"].upper()
    inp = underlying_inputs(und)
    S0 = inp["spot"]
    ks = [float(L["strike"]) for L in legs]
    pad = max(inp["step"] * 4, S0 * 0.02)
    lo, hi = max(1.0, min(S0 * 0.94, min(ks) - pad)), max(S0 * 1.06, max(ks) + pad)
    grid = [lo + (hi - lo) * i / (points - 1) for i in range(points)]
    priced = []
    net_premium = 0.0
    tot = {"delta": 0.0, "gamma": 0.0, "theta": 0.0, "vega": 0.0}
    margin = 0.0
    for L in legs:
        q = price_option(inp, L["expiry"], float(L["strike"]), L["type"].upper())
        side = 1 if L["side"].upper() == "BUY" else -1
        units = int(L.get("lots", 1)) * inp["lot_size"]
        entry = float(L.get("price") or (q["ask"] if side > 0 else q["bid"]))
        net_premium += -side * entry * units
        for k in tot:
            tot[k] += q[k] * side * units
        priced.append({**L, "units": units, "side_sign": side, "entry": entry, "T": q["T"], "iv": q["iv"] / 100})
    margin = scenario_margin(und, S0, [(float(L["strike"]), L["type"].upper(), L["side_sign"] * L["units"], L["entry"]) for L in priced])
    expiry_curve, today_curve = [], []
    for S in grid:
        pe = pt = 0.0
        for L in priced:
            k = float(L["strike"])
            intrinsic = max(0.0, S - k) if L["type"].upper() == "CE" else max(0.0, k - S)
            pe += (intrinsic - L["entry"]) * L["side_sign"] * L["units"]
            val = bs_price(S, k, L["T"], RISK_FREE, smile_iv(inp["atm_iv"], S, k, max(L["T"], 1e-4)), L["type"].upper(), inp["q"])
            pt += (val - L["entry"]) * L["side_sign"] * L["units"]
        expiry_curve.append(round(pe, 2))
        today_curve.append(round(pt, 2))
    be = []
    for i in range(1, len(grid)):
        a, b = expiry_curve[i - 1], expiry_curve[i]
        if (a < 0 <= b) or (a > 0 >= b):
            be.append(round(grid[i - 1] + (grid[i] - grid[i - 1]) * (0 - a) / ((b - a) or 1), 2))
    # unlimited if the payoff keeps sloping at the edge of the range
    unlimited_up = expiry_curve[-1] - expiry_curve[-2] > 1e-6
    max_profit = None if unlimited_up else max(expiry_curve)
    max_loss = None if (expiry_curve[-1] - expiry_curve[-2] < -1e-6 or expiry_curve[0] - expiry_curve[1] < -1e-6) else min(expiry_curve)
    return {"underlying": und, "spot": S0, "grid": [round(x, 2) for x in grid], "expiry_payoff": expiry_curve,
            "today_payoff": today_curve, "breakevens": be, "max_profit": max_profit, "max_loss": max_loss,
            "net_premium": round(net_premium, 2), "greeks": {k: round(v, 2) for k, v in tot.items()},
            "margin_estimate": round(margin, 2), "lot_size": inp["lot_size"]}
