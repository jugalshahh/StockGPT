import logging
import re
from typing import Optional, List, Dict, Any, Tuple
from sqlmodel import Session, select, or_
from models import engine, CompanyMetadata

logger = logging.getLogger("stock_master")

# Comprehensive Curated Master Mapping for Major Indian Equities
# Symbol -> (Company Name, BSE Code, Sector, Industry, [Aliases])
CURATED_COMPANY_MASTER: Dict[str, Tuple[str, str, str, str, List[str]]] = {
    "TCS": (
        "Tata Consultancy Services Limited",
        "532540",
        "Information Technology",
        "IT Services & Consulting",
        ["Tata Consultancy Services", "Tata Consultancy", "TCS"]
    ),
    "INFY": (
        "Infosys Limited",
        "500209",
        "Information Technology",
        "IT Services & Consulting",
        ["Infosys", "Infosys Ltd", "Infy"]
    ),
    "WIPRO": (
        "Wipro Limited",
        "507685",
        "Information Technology",
        "IT Services & Consulting",
        ["Wipro", "Wipro Ltd"]
    ),
    "HCLTECH": (
        "HCL Technologies Limited",
        "532281",
        "Information Technology",
        "IT Services & Consulting",
        ["HCL Technologies", "HCL Tech", "HCL"]
    ),
    "TECHM": (
        "Tech Mahindra Limited",
        "532755",
        "Information Technology",
        "IT Services & Consulting",
        ["Tech Mahindra", "TechM"]
    ),
    "RELIANCE": (
        "Reliance Industries Limited",
        "500325",
        "Energy, Oil & Gas",
        "Oil & Gas Refining & Marketing",
        ["Reliance Industries", "RIL", "Reliance", "Jio", "Reliance Retail"]
    ),
    "HDFCBANK": (
        "HDFC Bank Limited",
        "500180",
        "Banking & Financials",
        "Private Sector Banking",
        ["HDFC Bank", "HDFC"]
    ),
    "ICICIBANK": (
        "ICICI Bank Limited",
        "532174",
        "Banking & Financials",
        "Private Sector Banking",
        ["ICICI Bank", "ICICI"]
    ),
    "SBIN": (
        "State Bank of India",
        "500112",
        "Banking & Financials",
        "Public Sector Banking",
        ["State Bank of India", "SBI", "State Bank"]
    ),
    "KOTAKBANK": (
        "Kotak Mahindra Bank Limited",
        "500247",
        "Banking & Financials",
        "Private Sector Banking",
        ["Kotak Mahindra Bank", "Kotak Bank", "Kotak"]
    ),
    "AXISBANK": (
        "Axis Bank Limited",
        "532215",
        "Banking & Financials",
        "Private Sector Banking",
        ["Axis Bank", "Axis"]
    ),
    "BAJFINANCE": (
        "Bajaj Finance Limited",
        "500034",
        "Banking & Financials",
        "Non-Banking Financial Co (NBFC)",
        ["Bajaj Finance", "Bajaj Fin", "Bajaj Finserv NBFC"]
    ),
    "BAJAJFINSV": (
        "Bajaj Finserv Limited",
        "532978",
        "Banking & Financials",
        "Financial Services & Insurance",
        ["Bajaj Finserv"]
    ),
    "TATAMOTORS": (
        "Tata Motors Limited",
        "500570",
        "Automobile",
        "Passenger & Commercial Vehicles",
        ["Tata Motors", "TaMo", "JLR", "Jaguar Land Rover India"]
    ),
    "MARUTI": (
        "Maruti Suzuki India Limited",
        "532500",
        "Automobile",
        "Passenger Vehicles",
        ["Maruti Suzuki", "Maruti", "Maruti Suzuki India"]
    ),
    "M&M": (
        "Mahindra & Mahindra Limited",
        "500520",
        "Automobile",
        "Automotive & Farm Equipment",
        ["Mahindra & Mahindra", "Mahindra", "M&M"]
    ),
    "BAJAJ-AUTO": (
        "Bajaj Auto Limited",
        "532977",
        "Automobile",
        "Two & Three Wheelers",
        ["Bajaj Auto"]
    ),
    "EICHERMOT": (
        "Eicher Motors Limited",
        "505200",
        "Automobile",
        "Two Wheelers & Commercial",
        ["Eicher Motors", "Eicher", "Royal Enfield"]
    ),
    "HEROMOTOCO": (
        "Hero MotoCorp Limited",
        "500182",
        "Automobile",
        "Two Wheelers",
        ["Hero MotoCorp", "Hero Honda", "Hero"]
    ),
    "SUNPHARMA": (
        "Sun Pharmaceutical Industries Ltd",
        "524715",
        "Pharmaceuticals & Healthcare",
        "Pharmaceuticals",
        ["Sun Pharmaceutical", "Sun Pharma"]
    ),
    "DRREDDY": (
        "Dr. Reddy's Laboratories Limited",
        "500124",
        "Pharmaceuticals & Healthcare",
        "Pharmaceuticals",
        ["Dr. Reddy's Laboratories", "Dr Reddys", "Dr Reddy"]
    ),
    "CIPLA": (
        "Cipla Limited",
        "500087",
        "Pharmaceuticals & Healthcare",
        "Pharmaceuticals",
        ["Cipla", "Cipla Ltd"]
    ),
    "APOLLOHOSP": (
        "Apollo Hospitals Enterprise Limited",
        "508869",
        "Pharmaceuticals & Healthcare",
        "Healthcare Services & Hospitals",
        ["Apollo Hospitals", "Apollo Hospital"]
    ),
    "TATASTEEL": (
        "Tata Steel Limited",
        "500470",
        "Metals & Mining",
        "Iron & Steel",
        ["Tata Steel", "Tisco"]
    ),
    "JSWSTEEL": (
        "JSW Steel Limited",
        "500228",
        "Metals & Mining",
        "Iron & Steel",
        ["JSW Steel", "JSW"]
    ),
    "HINDALCO": (
        "Hindalco Industries Limited",
        "500440",
        "Metals & Mining",
        "Aluminium & Copper",
        ["Hindalco Industries", "Hindalco", "Novelis India"]
    ),
    "COALINDIA": (
        "Coal India Limited",
        "533278",
        "Metals & Mining",
        "Coal",
        ["Coal India", "CIL"]
    ),
    "ITC": (
        "ITC Limited",
        "500875",
        "FMCG",
        "Diversified FMCG & Cigarettes",
        ["ITC Limited", "ITC Ltd", "India Tobacco Company"]
    ),
    "HINDUNILVR": (
        "Hindustan Unilever Limited",
        "500696",
        "FMCG",
        "Household & Personal Care",
        ["Hindustan Unilever", "HUL", "Unilever India"]
    ),
    "NESTLEIND": (
        "Nestle India Limited",
        "500790",
        "FMCG",
        "Packaged Foods",
        ["Nestle India", "Nestle"]
    ),
    "BRITANNIA": (
        "Britannia Industries Limited",
        "500825",
        "FMCG",
        "Bakery & Confectionery",
        ["Britannia Industries", "Britannia"]
    ),
    "ASIANPAINT": (
        "Asian Paints Limited",
        "500820",
        "Consumer Durables",
        "Paints & Coatings",
        ["Asian Paints", "Asian Paint"]
    ),
    "TITAN": (
        "Titan Company Limited",
        "500114",
        "Consumer Durables",
        "Gems, Jewellery & Watches",
        ["Titan Company", "Titan", "Tanishq"]
    ),
    "LT": (
        "Larsen & Toubro Limited",
        "500510",
        "Infrastructure & EPC",
        "Engineering & Construction",
        ["Larsen & Toubro", "L&T", "L and T"]
    ),
    "BHARTIARTL": (
        "Bharti Airtel Limited",
        "532454",
        "Telecommunications",
        "Telecom Services",
        ["Bharti Airtel", "Airtel"]
    ),
    "ONGC": (
        "Oil and Natural Gas Corporation Limited",
        "500312",
        "Energy, Oil & Gas",
        "Oil Exploration & Production",
        ["Oil and Natural Gas Corporation", "ONGC"]
    ),
    "BPCL": (
        "Bharat Petroleum Corporation Limited",
        "500547",
        "Energy, Oil & Gas",
        "Refining & Marketing",
        ["Bharat Petroleum", "BPCL"]
    ),
    "IOC": (
        "Indian Oil Corporation Limited",
        "530965",
        "Energy, Oil & Gas",
        "Refining & Marketing",
        ["Indian Oil Corporation", "IOCL", "Indian Oil", "IOC"]
    ),
    "NTPC": (
        "NTPC Limited",
        "532555",
        "Energy, Oil & Gas",
        "Power Generation",
        ["NTPC Limited", "NTPC"]
    ),
    "POWERGRID": (
        "Power Grid Corporation of India Limited",
        "532898",
        "Energy, Oil & Gas",
        "Power Transmission",
        ["Power Grid Corporation", "PowerGrid", "PGCIL"]
    ),
    "ADANIENT": (
        "Adani Enterprises Limited",
        "512599",
        "Infrastructure & EPC",
        "Trading & Infrastructure",
        ["Adani Enterprises", "AEL", "Adani Group"]
    ),
    "ADANIPORTS": (
        "Adani Ports and Special Economic Zone Limited",
        "532921",
        "Infrastructure & EPC",
        "Ports & Logistics",
        ["Adani Ports", "APSEZ"]
    ),
    "ZOMATO": (
        "Zomato Limited",
        "543320",
        "Consumer Services",
        "Food Delivery & Quick Commerce",
        ["Zomato", "Blinkit", "Zomato Ltd"]
    ),
    "SWIGGY": (
        "Swiggy Limited",
        "544280",
        "Consumer Services",
        "Food Delivery & Quick Commerce",
        ["Swiggy", "Instamart", "Swiggy Ltd"]
    ),
    "PAYTM": (
        "One 97 Communications Limited",
        "543396",
        "Banking & Financials",
        "Fintech & Payment Services",
        ["Paytm", "One97 Communications", "One 97"]
    ),
    "NYKAA": (
        "FSN E-Commerce Ventures Limited",
        "543384",
        "Consumer Services",
        "E-Commerce & Beauty Care",
        ["Nykaa", "FSN E-Commerce"]
    ),
    "DMART": (
        "Avenue Supermarts Limited",
        "540376",
        "Consumer Services",
        "Hypermarkets & Retail",
        ["Avenue Supermarts", "DMart", "D-Mart"]
    ),
    "HAL": (
        "Hindustan Aeronautics Limited",
        "541154",
        "Aerospace & Defence",
        "Defence Aircraft & Systems",
        ["Hindustan Aeronautics", "HAL"]
    ),
    "BEL": (
        "Bharat Electronics Limited",
        "500049",
        "Aerospace & Defence",
        "Defence Electronics",
        ["Bharat Electronics", "BEL"]
    ),
    "ESDS": (
        "ESDS Software Solution Limited",
        "544001",
        "Information Technology",
        "Cloud & Data Center Services",
        ["ESDS Software Solution", "ESDS Software", "ESDS"]
    )
}

class StockMasterService:
    def __init__(self):
        self._initialized = False

    def sync_curated_master(self):
        """Seeds and enriches CompanyMetadata with official BSE codes, sectors, industries, and aliases."""
        with Session(engine) as session:
            for sym, (name, bse, sec, ind, aliases) in CURATED_COMPANY_MASTER.items():
                record = session.exec(select(CompanyMetadata).where(CompanyMetadata.symbol == sym)).first()
                alias_str = ", ".join(aliases)
                if not record:
                    session.add(CompanyMetadata(
                        symbol=sym,
                        company_name=name,
                        bse_code=bse,
                        sector=sec,
                        industry=ind,
                        aliases=alias_str
                    ))
                else:
                    record.bse_code = bse
                    record.sector = sec
                    record.industry = ind
                    record.aliases = alias_str
                    # Update company name if placeholder
                    if record.company_name == sym or not record.company_name:
                        record.company_name = name
            session.commit()
        self._initialized = True
        logger.info(f"Synchronized curated company master metadata for {len(CURATED_COMPANY_MASTER)} companies.")

    def seed_from_nse_listing(self) -> int:
        """Adds every NSE-listed equity from nse_symbols.csv that the company master is missing (a fresh
        database otherwise only knows the Nifty 500). Idempotent and cheap: one query + one bulk insert."""
        import csv
        import os
        path = os.path.join(os.path.dirname(__file__), "nse_symbols.csv")
        if not os.path.exists(path):
            return 0
        with Session(engine) as session:
            existing = set(session.exec(select(CompanyMetadata.symbol)).all())
            new_rows = []
            with open(path, encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
                    sym = r.get("SYMBOL", "").upper()
                    if not sym or sym in existing:
                        continue
                    existing.add(sym)
                    new_rows.append(CompanyMetadata(symbol=sym, company_name=r.get("NAME OF COMPANY") or sym,
                                                    series=r.get("SERIES") or "EQ", isin=r.get("ISIN NUMBER") or None,
                                                    sector="Diversified", market_cap_category="Listed Equity"))
            if new_rows:
                session.add_all(new_rows)
                session.commit()
        if new_rows:
            logger.info(f"Seeded {len(new_rows)} NSE-listed companies into the company master.")
        return len(new_rows)

    def resolve_company(self, query: str) -> Optional[CompanyMetadata]:
        """
        Resolves query to exact CompanyMetadata.
        Matches by:
        1. Exact NSE symbol (case-insensitive)
        2. Exact BSE code
        3. Exact or primary alias
        4. Exact company name match
        5. Substring company name match (disambiguated)
        """
        if not query or not query.strip():
            return None

        clean_q = query.strip()
        upper_q = clean_q.upper().replace(".NS", "").replace(".BO", "")

        # Lazy init curated metadata
        if not self._initialized:
            self.sync_curated_master()

        with Session(engine) as session:
            # 1. Exact NSE Symbol match
            by_sym = session.exec(select(CompanyMetadata).where(CompanyMetadata.symbol == upper_q)).first()
            if by_sym:
                return by_sym

            # 2. Exact BSE Code match (e.g. 532540)
            if clean_q.isdigit():
                by_bse = session.exec(select(CompanyMetadata).where(CompanyMetadata.bse_code == clean_q)).first()
                if by_bse:
                    return by_bse

            # 3. Exact Alias match
            all_with_aliases = session.exec(select(CompanyMetadata).where(CompanyMetadata.aliases != None)).all()
            for comp in all_with_aliases:
                aliases = [a.strip().upper() for a in (comp.aliases or "").split(",") if a.strip()]
                if upper_q in aliases:
                    return comp

            # 4. Exact company name (case-insensitive)
            by_name_exact = session.exec(
                select(CompanyMetadata).where(CompanyMetadata.company_name.ilike(clean_q))
            ).first()
            if by_name_exact:
                return by_name_exact

            # 5. Word boundary / prefix match on Company Name
            # e.g. "Tata Consultancy Services" -> TCS
            by_name_prefix = session.exec(
                select(CompanyMetadata).where(CompanyMetadata.company_name.ilike(f"{clean_q}%"))
            ).first()
            if by_name_prefix:
                return by_name_prefix

            # 6. Fallback substring search on Company Name
            by_name_sub = session.exec(
                select(CompanyMetadata).where(CompanyMetadata.company_name.ilike(f"%{clean_q}%"))
            ).first()
            if by_name_sub:
                return by_name_sub

        return None

    def autocomplete(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        """
        Provides rapid autocomplete suggestions across symbol, BSE code, name, and aliases.
        """
        if not query or not query.strip():
            # Return top bluechips by default
            return [
                {
                    "symbol": sym,
                    "company_name": data[0],
                    "bse_code": data[1],
                    "sector": data[2],
                    "industry": data[3],
                    "aliases": data[4]
                }
                for sym, data in list(CURATED_COMPANY_MASTER.items())[:limit]
            ]

        clean_q = query.strip()
        upper_q = clean_q.upper().replace(".NS", "").replace(".BO", "")

        if not self._initialized:
            self.sync_curated_master()

        results = []
        seen_symbols = set()

        with Session(engine) as session:
            # 1. Exact symbol prefix matches first (e.g. TC -> TCS)
            sym_matches = session.exec(
                select(CompanyMetadata)
                .where(CompanyMetadata.symbol.ilike(f"{upper_q}%"))
                .order_by(CompanyMetadata.symbol)
                .limit(limit)
            ).all()

            for c in sym_matches:
                if c.symbol not in seen_symbols:
                    seen_symbols.add(c.symbol)
                    results.append(self._format_suggestion(c))

            # 2. BSE code matches if digits
            if clean_q.isdigit() and len(results) < limit:
                bse_matches = session.exec(
                    select(CompanyMetadata)
                    .where(CompanyMetadata.bse_code.ilike(f"{clean_q}%"))
                    .limit(limit - len(results))
                ).all()
                for c in bse_matches:
                    if c.symbol not in seen_symbols:
                        seen_symbols.add(c.symbol)
                        results.append(self._format_suggestion(c))

            # 3. Company Name prefix matches
            if len(results) < limit:
                name_prefix_matches = session.exec(
                    select(CompanyMetadata)
                    .where(CompanyMetadata.company_name.ilike(f"{clean_q}%"))
                    .limit(limit - len(results))
                ).all()
                for c in name_prefix_matches:
                    if c.symbol not in seen_symbols:
                        seen_symbols.add(c.symbol)
                        results.append(self._format_suggestion(c))

            # 4. Company Name substring matches
            if len(results) < limit:
                name_sub_matches = session.exec(
                    select(CompanyMetadata)
                    .where(CompanyMetadata.company_name.ilike(f"%{clean_q}%"))
                    .limit(limit - len(results))
                ).all()
                for c in name_sub_matches:
                    if c.symbol not in seen_symbols:
                        seen_symbols.add(c.symbol)
                        results.append(self._format_suggestion(c))

            # 5. Alias substring matches
            if len(results) < limit:
                alias_matches = session.exec(
                    select(CompanyMetadata)
                    .where(CompanyMetadata.aliases.ilike(f"%{clean_q}%"))
                    .limit(limit - len(results))
                ).all()
                for c in alias_matches:
                    if c.symbol not in seen_symbols:
                        seen_symbols.add(c.symbol)
                        results.append(self._format_suggestion(c))

        return results[:limit]

    def _format_suggestion(self, c: CompanyMetadata) -> Dict[str, Any]:
        aliases_list = [a.strip() for a in (c.aliases or "").split(",") if a.strip()]
        return {
            "symbol": c.symbol,
            "company_name": c.company_name,
            "bse_code": c.bse_code,
            "sector": c.sector or "Diversified",
            "industry": c.industry or "General",
            "aliases": aliases_list
        }

stock_master_service = StockMasterService()
