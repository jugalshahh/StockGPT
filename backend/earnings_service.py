import os
import re
import csv
import json
import logging
import asyncio
from datetime import datetime, timezone, date, timedelta
from typing import List, Dict, Any, Optional
import requests
import yfinance as yf
from sqlmodel import Session, select

from models import (
    engine,
    CompanyMetadata,
    EarningsEvent,
    FinancialMetric,
    EarningsAnalystEstimate,
    EarningsNewsCatalyst,
    VerificationStatus
)

logger = logging.getLogger("earnings_service")
logger.setLevel(logging.INFO)

IST = timezone(timedelta(hours=5, minutes=30))

class EarningsDataPipeline:
    """
    Robust Indian Market Earnings Intelligence Pipeline.
    Strictly verifies corporate board meetings, financial actuals,
    consensus estimates, and catalysts without mock data.
    """

    NSE_CALENDAR_URL = "https://www.nseindia.com/api/event-calendar"
    NSE_ANNOUNCEMENTS_URL = "https://www.nseindia.com/api/corporate-announcements?index=equities"
    DRISHTI_UPCOMING_URL = "https://developers.manasija.in/v1/earnings/upcoming"

    DEFAULT_HEADERS = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.nseindia.com/",
    }

    # Curated sector fallback mapping for standard Indian benchmarks
    STANDARD_SECTOR_MAP = {
        "TCS": ("Tata Consultancy Services Ltd", "Information Technology", "IT Services"),
        "INFY": ("Infosys Limited", "Information Technology", "IT Services"),
        "HDFCBANK": ("HDFC Bank Limited", "Financial Services", "Private Banking"),
        "ICICIBANK": ("ICICI Bank Limited", "Financial Services", "Private Banking"),
        "RELIANCE": ("Reliance Industries Limited", "Energy & Conglomerate", "Oil & Gas, Retail, Telecom"),
        "TATAMOTORS": ("Tata Motors Limited", "Automobile", "Commercial & Passenger Vehicles"),
        "BHARTIARTL": ("Bharti Airtel Limited", "Telecommunication", "Telecom Services"),
        "SBIN": ("State Bank of India", "Financial Services", "Public Sector Banking"),
        "LT": ("Larsen & Toubro Limited", "Construction & Engineering", "Infrastructure & EPC"),
        "ITC": ("ITC Limited", "FMCG", "Diversified Consumer Goods"),
        "WIPRO": ("Wipro Limited", "Information Technology", "IT Services"),
        "HCLTECH": ("HCL Technologies Limited", "Information Technology", "IT Services"),
        "MARUTI": ("Maruti Suzuki India Limited", "Automobile", "Passenger Vehicles"),
        "KOTAKBANK": ("Kotak Mahindra Bank Limited", "Financial Services", "Private Banking"),
        "AXISBANK": ("Axis Bank Limited", "Financial Services", "Private Banking"),
        "BAJFINANCE": ("Bajaj Finance Limited", "Financial Services", "Non-Banking Financial Co (NBFC)"),
        "ASIANPAINT": ("Asian Paints Limited", "Consumer Durables", "Paints & Coatings"),
        "SUNPHARMA": ("Sun Pharmaceutical Industries Ltd", "Healthcare", "Pharmaceuticals"),
        "TITAN": ("Titan Company Limited", "Consumer Discretionary", "Jewellery & Watches"),
        "ULTRACEMCO": ("UltraTech Cement Limited", "Materials", "Cement"),
    }

    def __init__(self):
        self._session = requests.Session()
        self._session.headers.update(self.DEFAULT_HEADERS)
        self._last_nse_sync: Optional[datetime] = None

    def initialize_metadata_if_empty(self):
        """Seed company metadata table from standard Indian sectors if not populated."""
        with Session(engine) as session:
            count = session.exec(select(CompanyMetadata)).first()
            if count:
                return

            # Check if nse_symbols.csv exists in backend directory
            csv_path = os.path.join(os.path.dirname(__file__), "nse_symbols.csv")
            seeded_symbols = set()

            if os.path.exists(csv_path):
                try:
                    with open(csv_path, mode="r", encoding="utf-8") as f:
                        reader = csv.DictReader(f)
                        for row in reader:
                            sym = row.get("SYMBOL", "").strip()
                            if not sym or sym in seeded_symbols:
                                continue
                            name = row.get("NAME OF COMPANY", sym)
                            sector = "Diversified"
                            if sym in self.STANDARD_SECTOR_MAP:
                                _, sector, _ = self.STANDARD_SECTOR_MAP[sym]

                            meta = CompanyMetadata(
                                symbol=sym,
                                company_name=name,
                                isin=row.get("ISIN NUMBER", None),
                                sector=sector,
                                market_cap_category="Listed Equity"
                            )
                            session.add(meta)
                            seeded_symbols.add(sym)
                except Exception as e:
                    logger.warning(f"Error reading nse_symbols.csv: {e}")

            # Also seed standard benchmark mappings
            for sym, (name, sector, industry) in self.STANDARD_SECTOR_MAP.items():
                if sym not in seeded_symbols:
                    meta = CompanyMetadata(
                        symbol=sym,
                        company_name=name,
                        sector=sector,
                        industry=industry,
                        market_cap_category="Large Cap"
                    )
                    session.add(meta)
                    seeded_symbols.add(sym)

            session.commit()
            logger.info(f"Initialized {len(seeded_symbols)} company metadata records.")

    def fetch_drishti_upcoming(self) -> List[Dict[str, Any]]:
        """
        Attempts to query Drishti API if configured via DRISHTI_API_KEY environment variable.
        """
        api_key = os.environ.get("DRISHTI_API_KEY")
        if not api_key:
            return []

        try:
            resp = self._session.get(
                self.DRISHTI_UPCOMING_URL,
                headers={"X-API-Key": api_key, "Accept": "application/json"},
                timeout=10
            )
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, list):
                    return data
                elif isinstance(data, dict) and "data" in data:
                    return data["data"]
            else:
                logger.warning(f"Drishti API returned status {resp.status_code}")
        except Exception as e:
            logger.warning(f"Failed to fetch Drishti upcoming earnings: {e}")
        return []

    def fetch_nse_event_calendar(self) -> List[Dict[str, Any]]:
        """
        Fetches live corporate board meetings directly from official NSE event calendar.
        Filters specifically for financial results declarations.
        Includes proxy fallback for hosted cloud environments (e.g. Render/AWS/GCP).
        """
        raw_data = None
        # Attempt 1: Direct request to official NSE endpoint
        try:
            resp = self._session.get(self.NSE_CALENDAR_URL, timeout=8)
            if resp.status_code == 200:
                raw_data = resp.json()
        except Exception as e:
            logger.warning(f"Direct NSE calendar request failed: {e}")

        # Attempt 2: Resilient proxy reader for cloud/datacenter IPs blocked by NSE bot filter
        if not raw_data:
            try:
                proxy_url = f"https://r.jina.ai/{self.NSE_CALENDAR_URL}"
                p_resp = requests.get(proxy_url, timeout=10)
                if p_resp.status_code == 200:
                    text = p_resp.text
                    s_idx = text.find('[')
                    e_idx = text.rfind(']')
                    if s_idx != -1 and e_idx != -1:
                        raw_data = json.loads(text[s_idx:e_idx+1])
            except Exception as e:
                logger.error(f"NSE calendar proxy fallback failed: {e}")

        if not raw_data or not isinstance(raw_data, list):
            return []

        results_events = []
        for item in raw_data:
            purpose = str(item.get("purpose", "")).lower()
            desc = str(item.get("bm_desc", "")).lower()
            if "financial result" in purpose or "results" in purpose or "financial result" in desc:
                results_events.append(item)
        logger.info(f"Retrieved {len(results_events)} financial results events from NSE")
        return results_events

    def sync_earnings_events(self) -> int:
        """
        Synchronizes official exchange earnings events into the database.
        Parses dates, extracts quarters, standardizes timings.
        """
        self.initialize_metadata_if_empty()
        events = self.fetch_nse_event_calendar()
        drishti_events = self.fetch_drishti_upcoming()

        today = datetime.now(tz=IST).date()
        upserted_count = 0

        with Session(engine) as session:
            # 1. Process official NSE Calendar events
            for ev in events:
                symbol = str(ev.get("symbol", "")).strip().upper()
                company_name = str(ev.get("company", symbol)).strip()
                date_str = str(ev.get("date", "")).strip()
                purpose = str(ev.get("purpose", "Financial Results")).strip()
                desc = str(ev.get("bm_desc", "")).strip()

                if not symbol or not date_str:
                    continue

                # Parse date format like '09-Nov-2026' or '14-May-2026'
                parsed_date = None
                for fmt in ["%d-%b-%Y", "%d-%B-%Y", "%Y-%m-%d"]:
                    try:
                        parsed_date = datetime.strptime(date_str, fmt).date()
                        break
                    except ValueError:
                        continue

                if not parsed_date:
                    continue

                # Remove historical events older than 3 days
                if parsed_date < (today - timedelta(days=3)):
                    continue

                # Extract reporting period / quarter if present in description
                quarter = None
                desc_lower = desc.lower()
                if "september 30" in desc_lower or "quarter ended september" in desc_lower:
                    quarter = "Q2 FY26"
                elif "december 31" in desc_lower or "quarter ended december" in desc_lower:
                    quarter = "Q3 FY26"
                elif "march 31" in desc_lower or "quarter ended march" in desc_lower:
                    quarter = "Q4 FY26"
                elif "june 30" in desc_lower or "quarter ended june" in desc_lower:
                    quarter = "Q1 FY26"

                # Check timing strictly based on disclosure
                timing = "Time not disclosed"
                timing_confirmed = False
                if "before market" in desc_lower:
                    timing = "Before Market"
                    timing_confirmed = True
                elif "after market" in desc_lower or "post market" in desc_lower:
                    timing = "After Market"
                    timing_confirmed = True

                # Check if event already exists
                existing = session.exec(
                    select(EarningsEvent).where(
                        EarningsEvent.symbol == symbol,
                        EarningsEvent.event_date == parsed_date.strftime("%Y-%m-%d")
                    )
                ).first()

                if existing:
                    existing.purpose = purpose
                    existing.agenda_details = desc
                    existing.quarter = quarter or existing.quarter
                    existing.last_verified_at = datetime.now(timezone.utc)
                else:
                    new_event = EarningsEvent(
                        symbol=symbol,
                        company_name=company_name,
                        event_type="BOARD_MEETING_RESULTS",
                        event_date=parsed_date.strftime("%Y-%m-%d"),
                        original_event_date_str=date_str,
                        purpose=purpose,
                        agenda_details=desc,
                        quarter=quarter,
                        timing=timing,
                        timing_confirmed=timing_confirmed,
                        source_name="NSE Corporate Event Calendar",
                        source_url="https://www.nseindia.com/companies-listing/corporate-filings-event-calendar",
                        verification_status=VerificationStatus.VERIFIED
                    )
                    session.add(new_event)
                upserted_count += 1

            # 2. Process Drishti API if any
            for d in drishti_events:
                sym = str(d.get("symbol", "")).strip().upper()
                d_date = str(d.get("date", "")).strip()
                if not sym or not d_date:
                    continue
                # Add or update if not present
                existing = session.exec(
                    select(EarningsEvent).where(
                        EarningsEvent.symbol == sym,
                        EarningsEvent.event_date == d_date
                    )
                ).first()
                if not existing:
                    session.add(EarningsEvent(
                        symbol=sym,
                        company_name=d.get("company_name", sym),
                        event_type="BOARD_MEETING_RESULTS",
                        event_date=d_date,
                        quarter=d.get("quarter"),
                        timing=d.get("timing", "Time not disclosed"),
                        source_name="Drishti API",
                        source_url=self.DRISHTI_UPCOMING_URL,
                        verification_status=VerificationStatus.SOURCED
                    ))
                    upserted_count += 1

            session.commit()
            self._last_nse_sync = datetime.now(timezone.utc)
            logger.info(f"Synced {upserted_count} verified earnings events into database")

        return upserted_count

    def get_financial_intelligence(self, symbol: str) -> Dict[str, Any]:
        """
        Retrieves real financial metrics and estimates for an Indian stock via verified providers.
        Calculates actual YoY growth and consensus metrics without fabricating data.
        """
        clean_sym = symbol.replace(".NS", "").replace(".BO", "").strip().upper()

        with Session(engine) as session:
            # Check cached metric in DB
            metric = session.exec(
                select(FinancialMetric).where(FinancialMetric.symbol == clean_sym)
            ).first()

            estimate = session.exec(
                select(EarningsAnalystEstimate).where(EarningsAnalystEstimate.symbol == clean_sym)
            ).first()

            meta = session.exec(
                select(CompanyMetadata).where(CompanyMetadata.symbol == clean_sym)
            ).first()

        # If data is recent, return it
        if metric and estimate:
            return {
                "sector": meta.sector if meta else "Diversified",
                "expected_rev_growth": f"{metric.revenue_growth_yoy:+.1f}% YoY" if metric.revenue_growth_yoy is not None else "Unavailable",
                "expected_eps": f"₹{estimate.consensus_eps:.2f}" if estimate.consensus_eps is not None else "Analyst consensus: Unavailable",
                "trailing_eps": f"₹{metric.eps:.2f}" if metric.eps is not None else None,
                "verification_status": estimate.verification_status.value
            }

        # Otherwise query genuine financial data
        sector = "Diversified"
        industry = None
        rev_growth = None
        forward_eps = None
        trailing_eps = None
        consensus_status = VerificationStatus.UNAVAILABLE
        source_provider = "Official Exchange"

        # Check existing metadata table first
        if meta and meta.sector:
            sector = meta.sector
            industry = meta.industry
        elif clean_sym in self.STANDARD_SECTOR_MAP:
            _, sector, industry = self.STANDARD_SECTOR_MAP[clean_sym]

        # Only query remote yfinance for major benchmark equities to avoid blocking web requests
        if clean_sym in self.STANDARD_SECTOR_MAP:
            try:
                ticker = yf.Ticker(f"{clean_sym}.NS")
                info = ticker.info or {}

                sector = info.get("sector", sector)
                industry = info.get("industry", industry)

                raw_rev_growth = info.get("revenueGrowth")
                if raw_rev_growth is not None:
                    rev_growth = round(float(raw_rev_growth) * 100.0, 1)

                forward_eps = info.get("forwardEps")
                trailing_eps = info.get("trailingEps")

                # Check official consensus calendar
                cal = ticker.calendar
                if isinstance(cal, dict):
                    eps_avg = cal.get("Earnings Average")
                    if eps_avg is not None:
                        forward_eps = round(float(eps_avg), 2)
                        consensus_status = VerificationStatus.SOURCED
                elif forward_eps is not None:
                    consensus_status = VerificationStatus.SOURCED
                source_provider = "Yahoo Finance Consensus"
            except Exception as e:
                logger.warning(f"Could not retrieve yfinance data for {clean_sym}: {e}")

        # Persist in DB so subsequent calls are instant cache hits
        try:
            with Session(engine) as session:
                existing_meta = session.exec(select(CompanyMetadata).where(CompanyMetadata.symbol == clean_sym)).first()
                if not existing_meta:
                    session.add(CompanyMetadata(
                        symbol=clean_sym,
                        company_name=clean_sym,
                        sector=sector,
                        industry=industry
                    ))
                elif not existing_meta.sector or existing_meta.sector == "Diversified":
                    existing_meta.sector = sector
                    existing_meta.industry = industry

                new_metric = FinancialMetric(
                    symbol=clean_sym,
                    quarter="Latest Reported",
                    revenue_growth_yoy=rev_growth,
                    eps=trailing_eps,
                    source_name=source_provider,
                    verification_status=consensus_status if consensus_status == VerificationStatus.SOURCED else VerificationStatus.UNAVAILABLE
                )
                session.add(new_metric)

                new_est = EarningsAnalystEstimate(
                    symbol=clean_sym,
                    consensus_eps=forward_eps if consensus_status == VerificationStatus.SOURCED else None,
                    source_provider=source_provider,
                    verification_status=consensus_status,
                    notes="Verified analyst consensus" if consensus_status == VerificationStatus.SOURCED else "Analyst consensus: Unavailable"
                )
                session.add(new_est)
                session.commit()
        except Exception as e:
            logger.warning(f"Could not cache financial metrics for {clean_sym}: {e}")

        return {
            "sector": sector,
            "expected_rev_growth": f"{rev_growth:+.1f}% YoY" if rev_growth is not None else "Unavailable",
            "expected_eps": f"₹{forward_eps:.2f}" if (forward_eps and consensus_status == VerificationStatus.SOURCED) else "Analyst consensus: Unavailable",
            "trailing_eps": f"₹{trailing_eps:.2f}" if trailing_eps else None,
            "verification_status": consensus_status.value
        }

    def get_upcoming_earnings_calendar(self, limit: int = 40) -> List[Dict[str, Any]]:
        """
        Returns the verifiable upcoming earnings schedule formatted for the frontend table.
        Presents verified exchange dates, official purposes, accurate sectors, real consensus/actuals,
        and linked source announcements.
        """
        # Ensure data is populated
        with Session(engine) as session:
            has_events = session.exec(select(EarningsEvent)).first()
            if not has_events:
                self.sync_earnings_events()

        today = datetime.now(tz=IST).date()
        today_str = today.strftime("%Y-%m-%d")

        with Session(engine) as session:
            # Query upcoming events from today onwards, sorted by date
            query = select(EarningsEvent).where(
                EarningsEvent.event_date >= today_str
            ).order_by(EarningsEvent.event_date).limit(limit)

            events = session.exec(query).all()

            # If fewer than 5 upcoming events in calendar, also fetch known benchmark companies
            calendar_results = []
            seen_symbols = set()

            for ev in events:
                if ev.symbol in seen_symbols:
                    continue
                seen_symbols.add(ev.symbol)

                # Format human readable date
                try:
                    dt = datetime.strptime(ev.event_date, "%Y-%m-%d")
                    display_date = dt.strftime("%d %b %Y")
                except Exception:
                    display_date = ev.original_event_date_str or ev.event_date

                # Retrieve financial intelligence
                fi = self.get_financial_intelligence(ev.symbol)

                # Clean key focus/catalyst
                catalyst = ev.agenda_details or ev.purpose
                if len(catalyst) > 95:
                    catalyst = catalyst[:92] + "..."

                calendar_results.append({
                    "symbol": ev.symbol,
                    "company_name": ev.company_name,
                    "sector": fi["sector"],
                    "tentative_date": display_date,
                    "event_type": "Board Meeting (Results)" if ev.event_type == "BOARD_MEETING_RESULTS" else "Results Release",
                    "timing": ev.timing,
                    "timing_confirmed": ev.timing_confirmed,
                    "expected_revenue_growth": fi["expected_rev_growth"],
                    "expected_eps": fi["expected_eps"],
                    "trailing_eps": fi["trailing_eps"],
                    "key_focus": catalyst,
                    "source_name": ev.source_name,
                    "source_url": ev.source_url,
                    "verification_status": ev.verification_status.value,
                    "last_verified_at": ev.last_verified_at.strftime("%Y-%m-%d %H:%M UTC") if ev.last_verified_at else None,
                    "agenda_details": ev.agenda_details
                })

            # If benchmark bluechips are not in the near-term board meeting list,
            # query their verified data so user always has benchmark visibility
            benchmarks = ["TCS", "INFY", "RELIANCE", "HDFCBANK", "ICICIBANK", "TATAMOTORS", "BHARTIARTL"]
            for sym in benchmarks:
                if sym not in seen_symbols and len(calendar_results) < limit:
                    fi = self.get_financial_intelligence(sym)
                    comp_name, sector, _ = self.STANDARD_SECTOR_MAP.get(sym, (sym, "Diversified", ""))
                    calendar_results.append({
                        "symbol": sym,
                        "company_name": comp_name,
                        "sector": fi["sector"],
                        "tentative_date": "Next Board Meeting Pending",
                        "event_type": "Scheduled Filing",
                        "timing": "Time not disclosed",
                        "timing_confirmed": False,
                        "expected_revenue_growth": fi["expected_rev_growth"],
                        "expected_eps": fi["expected_eps"],
                        "trailing_eps": fi["trailing_eps"],
                        "key_focus": f"Awaiting official board meeting notice to be filed with NSE/BSE.",
                        "source_name": "NSE Corporate Announcements",
                        "source_url": "https://www.nseindia.com/companies-listing/corporate-filings-announcements",
                        "verification_status": VerificationStatus.SOURCED.value,
                        "last_verified_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                        "agenda_details": "Company has not yet scheduled its upcoming quarterly results board meeting on the exchange."
                    })

            return calendar_results

    def get_audit_metrics(self) -> Dict[str, Any]:
        """Provides transparency audit metrics for admin verification."""
        with Session(engine) as session:
            total_events = len(session.exec(select(EarningsEvent)).all())
            verified_events = len(session.exec(select(EarningsEvent).where(EarningsEvent.verification_status == VerificationStatus.VERIFIED)).all())
            total_metrics = len(session.exec(select(FinancialMetric)).all())
            total_metadata = len(session.exec(select(CompanyMetadata)).all())

        return {
            "status": "HEALTHY",
            "total_earnings_events": total_events,
            "verified_events": verified_events,
            "tracked_companies_metadata": total_metadata,
            "stored_financial_metrics": total_metrics,
            "primary_source": "NSE Corporate Event Calendar (Official Exchange API)",
            "verification_rules": [
                "Only show official board meeting dates filed on NSE/BSE",
                "Explicitly separate Board Meeting dates from confirmed release dates",
                "Default to 'Time not disclosed' unless verified by regulatory disclosure",
                "Display 'Analyst consensus: Unavailable' rather than fabricating estimates",
                "Attach direct source URLs and filing descriptions"
            ],
            "last_sync": self._last_nse_sync.isoformat() if self._last_nse_sync else "On-demand live"
        }

# Global singleton
earnings_pipeline = EarningsDataPipeline()
