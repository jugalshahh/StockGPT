"""
Option pricing maths: Black-Scholes (European, cash-settled - how NSE index and stock options settle) with
continuous dividend yield, Greeks, implied volatility and a volatility smile.
"""
import math
from typing import Dict

SQRT2PI = math.sqrt(2 * math.pi)


def _n(x: float) -> float:
    return math.exp(-0.5 * x * x) / SQRT2PI


def _N(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_price(S: float, K: float, T: float, r: float, sigma: float, opt: str, q: float = 0.0) -> float:
    """Black-Scholes-Merton price. T in years; opt 'CE' (call) or 'PE' (put)."""
    if T <= 0 or sigma <= 0:
        return max(0.0, S - K) if opt == "CE" else max(0.0, K - S)
    sq = sigma * math.sqrt(T)
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma * sigma) * T) / sq
    d2 = d1 - sq
    if opt == "CE":
        return S * math.exp(-q * T) * _N(d1) - K * math.exp(-r * T) * _N(d2)
    return K * math.exp(-r * T) * _N(-d2) - S * math.exp(-q * T) * _N(-d1)


def greeks(S: float, K: float, T: float, r: float, sigma: float, opt: str, q: float = 0.0) -> Dict[str, float]:
    """delta, gamma, theta (per calendar day), vega (per 1 IV point), rho (per 1%)."""
    if T <= 0 or sigma <= 0:
        itm = (S > K) if opt == "CE" else (S < K)
        return {"delta": (1.0 if itm else 0.0) * (1 if opt == "CE" else -1), "gamma": 0.0, "theta": 0.0, "vega": 0.0, "rho": 0.0}
    sq = sigma * math.sqrt(T)
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma * sigma) * T) / sq
    d2 = d1 - sq
    eq, er = math.exp(-q * T), math.exp(-r * T)
    gamma = eq * _n(d1) / (S * sq)
    vega = S * eq * _n(d1) * math.sqrt(T) / 100.0
    if opt == "CE":
        delta = eq * _N(d1)
        theta = (-S * eq * _n(d1) * sigma / (2 * math.sqrt(T)) - r * K * er * _N(d2) + q * S * eq * _N(d1)) / 365.0
        rho = K * T * er * _N(d2) / 100.0
    else:
        delta = eq * (_N(d1) - 1)
        theta = (-S * eq * _n(d1) * sigma / (2 * math.sqrt(T)) + r * K * er * _N(-d2) - q * S * eq * _N(-d1)) / 365.0
        rho = -K * T * er * _N(-d2) / 100.0
    return {"delta": delta, "gamma": gamma, "theta": theta, "vega": vega, "rho": rho}


def implied_vol(price: float, S: float, K: float, T: float, r: float, opt: str, q: float = 0.0) -> float:
    """Implied volatility by bisection (robust for all strikes)."""
    intrinsic = max(0.0, S - K) if opt == "CE" else max(0.0, K - S)
    if T <= 0 or price <= intrinsic + 1e-9:
        return 0.0
    lo, hi = 1e-4, 5.0
    for _ in range(100):
        mid = (lo + hi) / 2
        if bs_price(S, K, T, r, mid, opt, q) > price:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def smile_iv(atm_iv: float, S: float, K: float, T: float) -> float:
    """Equity-index style smile: OTM puts richer than OTM calls (negative skew) plus convexity in the wings.
    Moneyness is measured in standard deviations so the smile scales sensibly with expiry."""
    if T <= 0 or atm_iv <= 0:
        return atm_iv
    m = math.log(K / S) / (atm_iv * math.sqrt(T))
    iv = atm_iv * (1.0 - 0.10 * m + 0.035 * m * m)
    return max(atm_iv * 0.6, min(iv, atm_iv * 2.5))
