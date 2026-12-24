"""
Indian market indices (NSE + BSE): chartable, searchable, backtestable - but NOT tradable.

Symbols are compact, URL-safe keys (e.g. NIFTY50). Every Yahoo ticker below was verified to return
daily data on 2026-11-17. Aliases let users type "nifty 50", "bank nifty", "^NSEI", "sensex" etc.
"""
import re
from typing import Dict, List, Optional

# symbol: (display name, yahoo ticker, exchange, category, extra aliases)
_RAW = [
    # Broad market
    ("NIFTY50", "NIFTY 50", "^NSEI", "NSE", "Broad", ["NIFTY", "NIFTY 50", "NIFTY FIFTY", "NSEI"]),
    ("SENSEX", "S&P BSE SENSEX", "^BSESN", "BSE", "Broad", ["BSE SENSEX", "BSESN", "BSE 30"]),
    ("NIFTYNEXT50", "NIFTY NEXT 50", "^NSMIDCP", "NSE", "Broad", ["NIFTY JUNIOR", "NEXT 50", "NIFTY NEXT FIFTY"]),
    ("NIFTY100", "NIFTY 100", "^CNX100", "NSE", "Broad", []),
    ("NIFTY200", "NIFTY 200", "^CNX200", "NSE", "Broad", []),
    ("NIFTY500", "NIFTY 500", "^CRSLDX", "NSE", "Broad", []),
    ("NIFTYTOTALMKT", "NIFTY TOTAL MARKET", "NIFTY_TOTAL_MKT.NS", "NSE", "Broad", ["TOTAL MARKET"]),
    ("BSE100", "BSE 100", "BSE-100.BO", "BSE", "Broad", ["S&P BSE 100"]),
    ("BSE500", "BSE 500", "BSE-500.BO", "BSE", "Broad", ["S&P BSE 500"]),
    # Market cap
    ("NIFTYMIDCAP100", "NIFTY MIDCAP 100", "NIFTY_MIDCAP_100.NS", "NSE", "Market cap", ["MIDCAP", "NIFTY MIDCAP", "MIDCAP 100"]),
    ("NIFTYMIDCAP50", "NIFTY MIDCAP 50", "^NSEMDCP50", "NSE", "Market cap", ["MIDCAP 50"]),
    ("MIDCPNIFTY", "NIFTY MIDCAP SELECT", "NIFTY_MID_SELECT.NS", "NSE", "Market cap", ["MIDCAP SELECT", "MIDCP NIFTY"]),
    ("NIFTYSMLCAP100", "NIFTY SMALLCAP 100", "^CNXSC", "NSE", "Market cap", ["SMALLCAP", "NIFTY SMALLCAP", "SMALLCAP 100"]),
    # Sectoral
    ("BANKNIFTY", "NIFTY BANK", "^NSEBANK", "NSE", "Sector", ["BANK NIFTY", "NIFTY BANK", "NSEBANK"]),
    ("FINNIFTY", "NIFTY FINANCIAL SERVICES", "NIFTY_FIN_SERVICE.NS", "NSE", "Sector", ["FIN NIFTY", "NIFTY FIN SERVICE", "NIFTY FINANCIAL"]),
    ("NIFTYPVTBANK", "NIFTY PRIVATE BANK", "NIFTY_PVT_BANK.NS", "NSE", "Sector", ["PRIVATE BANK", "NIFTY PVT BANK"]),
    ("NIFTYPSUBANK", "NIFTY PSU BANK", "^CNXPSUBANK", "NSE", "Sector", ["PSU BANK"]),
    ("NIFTYIT", "NIFTY IT", "^CNXIT", "NSE", "Sector", ["CNXIT"]),
    ("NIFTYAUTO", "NIFTY AUTO", "^CNXAUTO", "NSE", "Sector", []),
    ("NIFTYPHARMA", "NIFTY PHARMA", "^CNXPHARMA", "NSE", "Sector", []),
    ("NIFTYHEALTHCARE", "NIFTY HEALTHCARE", "NIFTY_HEALTHCARE.NS", "NSE", "Sector", ["HEALTHCARE"]),
    ("NIFTYFMCG", "NIFTY FMCG", "^CNXFMCG", "NSE", "Sector", []),
    ("NIFTYMETAL", "NIFTY METAL", "^CNXMETAL", "NSE", "Sector", []),
    ("NIFTYREALTY", "NIFTY REALTY", "^CNXREALTY", "NSE", "Sector", ["REALTY"]),
    ("NIFTYENERGY", "NIFTY ENERGY", "^CNXENERGY", "NSE", "Sector", []),
    ("NIFTYOILGAS", "NIFTY OIL & GAS", "NIFTY_OIL_AND_GAS.NS", "NSE", "Sector", ["OIL AND GAS", "NIFTY OIL AND GAS"]),
    ("NIFTYMEDIA", "NIFTY MEDIA", "^CNXMEDIA", "NSE", "Sector", []),
    ("NIFTYINFRA", "NIFTY INFRASTRUCTURE", "^CNXINFRA", "NSE", "Sector", ["NIFTY INFRA", "INFRASTRUCTURE"]),
    ("NIFTYCONSRDURBL", "NIFTY CONSUMER DURABLES", "NIFTY_CONSR_DURBL.NS", "NSE", "Sector", ["CONSUMER DURABLES"]),
    ("BANKEX", "S&P BSE BANKEX", "BSE-BANK.BO", "BSE", "Sector", ["BSE BANKEX", "BSE BANK"]),
    # Thematic
    ("NIFTYINDDEFENCE", "NIFTY INDIA DEFENCE", "NIFTY_IND_DEFENCE.NS", "NSE", "Thematic", ["DEFENCE", "NIFTY DEFENCE"]),
    ("NIFTYCPSE", "NIFTY CPSE", "NIFTY_CPSE.NS", "NSE", "Thematic", ["CPSE"]),
    ("NIFTYPSE", "NIFTY PSE", "^CNXPSE", "NSE", "Thematic", ["PSE"]),
    ("NIFTYMNC", "NIFTY MNC", "^CNXMNC", "NSE", "Thematic", ["MNC"]),
    ("NIFTYCONSUMPTION", "NIFTY INDIA CONSUMPTION", "^CNXCONSUM", "NSE", "Thematic", ["CONSUMPTION"]),
    ("NIFTYSERVICES", "NIFTY SERVICES SECTOR", "^CNXSERVICE", "NSE", "Thematic", ["SERVICES SECTOR"]),
    ("NIFTYCOMMODITIES", "NIFTY COMMODITIES", "^CNXCMDT", "NSE", "Thematic", ["COMMODITIES"]),
    # Volatility
    ("INDIAVIX", "INDIA VIX", "^INDIAVIX", "NSE", "Volatility", ["VIX", "INDIA VIX", "VOLATILITY INDEX"]),
]

INDICES: Dict[str, Dict] = {}
_ALIASES: Dict[str, str] = {}


def _key(text: str) -> str:
    """'Nifty 50' / 'NIFTY-50' / '^nsei' -> 'NIFTY50' / 'NSEI' (alias lookup key)."""
    return re.sub(r"[^A-Z0-9&]", "", (text or "").upper())


for sym, name, yahoo, exch, cat, aliases in _RAW:
    INDICES[sym] = {"symbol": sym, "name": name, "yahoo": yahoo, "exchange": exch, "category": cat,
                    "aliases": aliases}
    for a in [sym, name, yahoo, *aliases]:
        _ALIASES.setdefault(_key(a), sym)


def resolve_index(text: str) -> Optional[str]:
    """Returns the canonical index symbol for any spelling/alias, else None."""
    if not text:
        return None
    return _ALIASES.get(_key(text))


def is_index(symbol: str) -> bool:
    return resolve_index(symbol) is not None


# NSE symbols that changed after corporate actions: old name -> current name. Watchlists, alerts, news tags and
# built-in lists may still carry the old symbol, so every quote/candle/fundamentals lookup goes through this map.
# Add an entry whenever NSE renames a scrip (Yahoo drops the old ticker and answers 404).
SYMBOL_RENAMES: Dict[str, str] = {
    "TATAMOTORS": "TMPV",   # Tata Motors -> Tata Motors Passenger Vehicles, NSE symbol change effective 24 Oct 2025
}


def current_symbol(symbol: str) -> str:
    """NSE equity symbol after known renames (indices and unknown symbols pass through unchanged)."""
    s = (symbol or "").upper().replace(".NS", "").strip()
    return SYMBOL_RENAMES.get(s, s)


def yahoo_ticker(symbol: str) -> str:
    """Yahoo ticker for an index or an NSE equity symbol."""
    idx = resolve_index(symbol)
    if idx:
        return INDICES[idx]["yahoo"]
    return f"{current_symbol(symbol)}.NS"


def search_indices(query: str) -> List[Dict]:
    """Ranked index matches for the symbol search box (exact > prefix > contains)."""
    q = _key(query)
    if not q:
        return []
    exact, prefix, contains = [], [], []
    for sym, meta in INDICES.items():
        keys = [_key(sym), _key(meta["name"]), *(_key(a) for a in meta["aliases"])]
        if q in keys:
            exact.append(sym)
        elif any(k.startswith(q) for k in keys):
            prefix.append(sym)
        elif len(q) >= 3 and any(q in k for k in keys):
            contains.append(sym)
    # Headline indices first inside each bucket
    order = list(INDICES)
    rank = lambda s: order.index(s)
    return [catalog_item(s) for s in sorted(exact, key=rank) + sorted(prefix, key=rank) + sorted(contains, key=rank)]


def catalog_item(sym: str) -> Dict:
    meta = INDICES[sym]
    return {"symbol": sym, "name": meta["name"], "exchange": meta["exchange"], "type": "INDEX",
            "category": meta["category"], "tradable": False}


def all_indices() -> List[Dict]:
    return [catalog_item(s) for s in INDICES]


NOT_TRADABLE_MSG = ("{name} is an index, not a stock - it can't be bought or sold directly. "
                    "You can chart it, add it to your watchlist, backtest on it and ask the Copilot about it.")
