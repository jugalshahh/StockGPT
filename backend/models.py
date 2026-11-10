import os
from pathlib import Path
from datetime import datetime, timezone
from enum import Enum
from typing import List, Optional
from sqlmodel import Field, Relationship, SQLModel, create_engine, Session

def get_utc_now() -> datetime:
    return datetime.now(timezone.utc)

class OrderType(str, Enum):
    BUY = "BUY"
    SELL = "SELL"

class OrderProduct(str, Enum):
    CNC = "CNC"  # Cash & Carry (Delivery)
    MIS = "MIS"  # Margin Intraday Square-off

class OrderCategory(str, Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    SL = "SL"

class OrderStatus(str, Enum):
    PENDING = "PENDING"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"

class User(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    username: str = Field(index=True, unique=True)
    password_hash: Optional[str] = Field(default=None)  # None for temporary guest accounts
    salt: Optional[str] = Field(default=None)
    is_guest: bool = Field(default=False)
    starting_balance: float = Field(default=1000000.0)
    balance: float = Field(default=1000000.0)  # Virtual Cash
    realized_pnl: float = Field(default=0.0)
    total_charges_paid: float = Field(default=0.0)
    created_at: datetime = Field(default_factory=get_utc_now)

    orders: List["Order"] = Relationship(back_populates="user")
    positions: List["Position"] = Relationship(back_populates="user")
    trades: List["Trade"] = Relationship(back_populates="user")
    watchlist_items: List["WatchlistItem"] = Relationship(back_populates="user")

class Order(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    symbol: str = Field(index=True)
    quantity: int
    executed_quantity: int = Field(default=0)
    price: float  # Limit price or requested price
    executed_price: Optional[float] = Field(default=None)
    trigger_price: Optional[float] = Field(default=None)
    target_price: Optional[float] = Field(default=None)
    parent_order_id: Optional[int] = Field(default=None, foreign_key="order.id")
    order_type: OrderType
    product_type: OrderProduct = Field(default=OrderProduct.CNC)
    category: OrderCategory = Field(default=OrderCategory.MARKET)
    status: OrderStatus = Field(default=OrderStatus.PENDING, index=True)
    rejection_reason: Optional[str] = Field(default=None)
    charges: float = Field(default=0.0)
    timestamp: datetime = Field(default_factory=get_utc_now, index=True)

    user_id: int = Field(foreign_key="user.id", index=True)
    user: Optional[User] = Relationship(back_populates="orders")

class Position(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    symbol: str = Field(index=True)
    product_type: OrderProduct = Field(default=OrderProduct.CNC)
    quantity: int = Field(default=0)  # Net quantity held
    avg_price: float = Field(default=0.0)  # Average entry price
    realized_pnl: float = Field(default=0.0)  # Realized PnL from partial or full closures
    
    user_id: int = Field(foreign_key="user.id", index=True)
    user: Optional[User] = Relationship(back_populates="positions")

class Trade(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    order_id: int = Field(foreign_key="order.id", index=True)
    symbol: str = Field(index=True)
    order_type: OrderType
    product_type: OrderProduct
    quantity: int
    price: float
    turnover: float
    brokerage: float
    stt: float
    exchange_charges: float
    sebi_charges: float
    stamp_duty: float
    gst: float
    total_charges: float
    realized_pnl: float = Field(default=0.0)
    timestamp: datetime = Field(default_factory=get_utc_now, index=True)

    user_id: int = Field(foreign_key="user.id", index=True)
    user: Optional[User] = Relationship(back_populates="trades")

class WatchlistItem(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    symbol: str = Field(index=True)
    name: str = Field(default="")
    exchange: str = Field(default="NSE")
    user_id: int = Field(foreign_key="user.id", index=True)
    user: Optional[User] = Relationship(back_populates="watchlist_items")

# -------------------------------------------------------------
# EARNINGS INTELLIGENCE MODELS (PROVENANCE & VERIFICATION)
# -------------------------------------------------------------

class VerificationStatus(str, Enum):
    VERIFIED = "VERIFIED"        # Verified against official exchange announcements or official filings
    SOURCED = "SOURCED"          # Sourced from reputable aggregator/database
    ESTIMATED = "ESTIMATED"      # Computed via statistical/financial model
    UNAVAILABLE = "UNAVAILABLE"  # No verifiable data found, explicit absent state

class CompanyMetadata(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    symbol: str = Field(index=True, unique=True)
    company_name: str
    bse_code: Optional[str] = Field(default=None, index=True)
    aliases: Optional[str] = Field(default=None)  # Comma-separated aliases
    series: Optional[str] = Field(default="EQ")
    isin: Optional[str] = Field(default=None)
    sector: Optional[str] = Field(default="Diversified")
    industry: Optional[str] = Field(default=None)
    market_cap_category: Optional[str] = Field(default="Large Cap")
    last_updated: datetime = Field(default_factory=get_utc_now)

class EarningsEvent(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    symbol: str = Field(index=True)
    company_name: str
    event_type: str = Field(default="BOARD_MEETING_RESULTS")  # BOARD_MEETING_RESULTS or CONFIRMED_RESULTS
    event_date: str = Field(index=True)  # YYYY-MM-DD
    original_event_date_str: str = Field(default="")  # e.g., '09-Nov-2026'
    purpose: str = Field(default="Financial Results")
    agenda_details: Optional[str] = Field(default=None)
    quarter: Optional[str] = Field(default=None)  # e.g., 'Q2 FY26'
    financial_year: Optional[str] = Field(default=None)
    timing: str = Field(default="Time not disclosed")  # Before Market, After Market, or Time not disclosed
    timing_confirmed: bool = Field(default=False)
    source_name: str = Field(default="NSE Corporate Event Calendar")
    source_url: str = Field(default="https://www.nseindia.com/companies-listing/corporate-filings-event-calendar")
    announcement_pdf_url: Optional[str] = Field(default=None)
    status: str = Field(default="SCHEDULED")  # SCHEDULED, COMPLETED, CANCELLED
    verification_status: VerificationStatus = Field(default=VerificationStatus.VERIFIED)
    created_at: datetime = Field(default_factory=get_utc_now)
    last_verified_at: datetime = Field(default_factory=get_utc_now)

class FinancialMetric(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    symbol: str = Field(index=True)
    quarter: str = Field(default="")  # e.g., 'Q1 FY26'
    revenue_cr: Optional[float] = Field(default=None)
    revenue_growth_yoy: Optional[float] = Field(default=None)
    revenue_growth_qoq: Optional[float] = Field(default=None)
    eps: Optional[float] = Field(default=None)
    eps_growth_yoy: Optional[float] = Field(default=None)
    net_profit_cr: Optional[float] = Field(default=None)
    profit_growth_yoy: Optional[float] = Field(default=None)
    operating_margin_pct: Optional[float] = Field(default=None)
    reporting_type: str = Field(default="Consolidated")  # Consolidated or Standalone
    is_actual: bool = Field(default=True)
    source_name: str = Field(default="Official Company Filing")
    source_url: Optional[str] = Field(default=None)
    verification_status: VerificationStatus = Field(default=VerificationStatus.SOURCED)
    last_updated: datetime = Field(default_factory=get_utc_now)

class EarningsAnalystEstimate(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    symbol: str = Field(index=True)
    period: str = Field(default="Upcoming Quarter")
    consensus_eps: Optional[float] = Field(default=None)
    consensus_eps_high: Optional[float] = Field(default=None)
    consensus_eps_low: Optional[float] = Field(default=None)
    consensus_revenue_cr: Optional[float] = Field(default=None)
    number_of_analysts: Optional[int] = Field(default=None)
    source_provider: str = Field(default="Analyst Consensus")
    verification_status: VerificationStatus = Field(default=VerificationStatus.UNAVAILABLE)
    notes: Optional[str] = Field(default="Analyst consensus: Unavailable")
    last_updated: datetime = Field(default_factory=get_utc_now)

class EarningsNewsCatalyst(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    symbol: str = Field(index=True)
    headline: str
    summary: str
    source_name: str
    source_url: str
    published_at: Optional[str] = Field(default=None)
    is_company_development: bool = Field(default=True)  # True = corporate development, False = AI market context
    created_at: datetime = Field(default_factory=get_utc_now)

# -------------------------------------------------------------
# INDIAN IPO PLATFORM MODELS (PERSISTENCE & AUDIT TRAIL)
# -------------------------------------------------------------

class IPOLifecycleStatus(str, Enum):
    DRHP_FILED = "DRHP_FILED"
    RHP_FILED = "RHP_FILED"
    UPCOMING = "UPCOMING"
    OPEN = "OPEN"
    CLOSED = "CLOSED"
    ALLOTMENT_COMPLETED = "ALLOTMENT_COMPLETED"
    LISTED = "LISTED"

class IPOMaster(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    ipo_id: str = Field(index=True, unique=True)  # e.g., 'BOMBAY-COATED-2025'
    company_name: str = Field(index=True)
    symbol: Optional[str] = Field(default=None, index=True)
    issue_type: str = Field(default="Mainboard")  # Mainboard or SME
    exchange: str = Field(default="NSE/BSE")      # NSE, BSE, or NSE/BSE
    industry: Optional[str] = Field(default=None)
    company_description: Optional[str] = Field(default=None)
    lifecycle_status: IPOLifecycleStatus = Field(default=IPOLifecycleStatus.UPCOMING, index=True)

    # Issue information
    price_band_min: Optional[float] = Field(default=None)
    price_band_max: Optional[float] = Field(default=None)
    issue_price: Optional[float] = Field(default=None)
    price_band_display: str = Field(default="Not Announced")
    total_issue_size_cr: Optional[float] = Field(default=None)
    issue_size_display: str = Field(default="Not Announced")
    fresh_issue_cr: Optional[float] = Field(default=None)
    ofs_cr: Optional[float] = Field(default=None)
    lot_size: Optional[int] = Field(default=None)
    min_investment: Optional[float] = Field(default=None)
    face_value: Optional[float] = Field(default=None)
    reservation_breakdown: Optional[str] = Field(default=None)

    # Timeline dates (YYYY-MM-DD strings for portable storage)
    drhp_filed_date: Optional[str] = Field(default=None)
    rhp_filed_date: Optional[str] = Field(default=None)
    open_date: Optional[str] = Field(default=None, index=True)
    close_date: Optional[str] = Field(default=None, index=True)
    allotment_date: Optional[str] = Field(default=None)
    refund_initiation_date: Optional[str] = Field(default=None)
    demat_credit_date: Optional[str] = Field(default=None)
    listing_date: Optional[str] = Field(default=None, index=True)

    # Subscription summary
    total_subscription_x: Optional[float] = Field(default=None)
    qib_subscription_x: Optional[float] = Field(default=None)
    nii_subscription_x: Optional[float] = Field(default=None)
    retail_subscription_x: Optional[float] = Field(default=None)

    # Listing performance
    listing_open_price: Optional[float] = Field(default=None)
    listing_high: Optional[float] = Field(default=None)
    listing_low: Optional[float] = Field(default=None)
    listing_close_price: Optional[float] = Field(default=None)
    listing_gain_pct: Optional[float] = Field(default=None)
    current_cmp: Optional[float] = Field(default=None)
    current_gain_pct: Optional[float] = Field(default=None)

    # Grey Market Premium (GMP) - Explicitly flagged as Unofficial
    gmp_price: Optional[float] = Field(default=None)
    gmp_pct: Optional[float] = Field(default=None)
    gmp_display: str = Field(default="Not Announced")
    gmp_updated_at: Optional[str] = Field(default=None)

    # Administrative & Documents
    registrar: Optional[str] = Field(default=None)
    lead_managers: Optional[str] = Field(default=None)
    official_rhp_url: Optional[str] = Field(default=None)
    official_prospectus_url: Optional[str] = Field(default=None)
    nse_issue_url: Optional[str] = Field(default=None)
    bse_issue_url: Optional[str] = Field(default=None)

    # Provenance
    verification_status: VerificationStatus = Field(default=VerificationStatus.SOURCED)
    source_name: str = Field(default="Official Exchange / Chittorgarh / SEBI")
    source_url: str = Field(default="https://www.nseindia.com")
    last_updated: datetime = Field(default_factory=get_utc_now)
    created_at: datetime = Field(default_factory=get_utc_now)

class IPOSubscriptionHistory(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    ipo_id: str = Field(index=True)
    bidding_day: int = Field(default=1)  # Day 1, Day 2, Day 3
    as_of_time: str = Field(default="")
    qib_x: Optional[float] = Field(default=None)
    nii_x: Optional[float] = Field(default=None)
    retail_x: Optional[float] = Field(default=None)
    total_x: Optional[float] = Field(default=None)
    recorded_at: datetime = Field(default_factory=get_utc_now)

class IPODataChangeAudit(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    ipo_id: str = Field(index=True)
    field_name: str
    old_value: Optional[str] = Field(default=None)
    new_value: Optional[str] = Field(default=None)
    changed_by: str = Field(default="SYSTEM_AUTO_SYNC")  # SYSTEM_AUTO_SYNC or ADMIN_MANUAL
    reason: Optional[str] = Field(default="Official exchange sync")
    changed_at: datetime = Field(default_factory=get_utc_now)

# -------------------------------------------------------------
# UNIFIED NEWS INTELLIGENCE MODELS (SINGLE-COPY, AUDITED)
# -------------------------------------------------------------

class NewsSourceType(str, Enum):
    OFFICIAL_EXCHANGE = "OFFICIAL_EXCHANGE"    # NSE, BSE
    OFFICIAL_REGULATORY = "OFFICIAL_REGULATORY"  # SEBI, RBI, PIB, Fed, ECB
    MAINSTREAM_FINANCIAL = "MAINSTREAM_FINANCIAL"  # Business Standard, Economic Times

class NewsPriority(str, Enum):
    P0 = "P0"  # Critical (Score 80-100)
    P1 = "P1"  # High (Score 60-79)
    P2 = "P2"  # Medium (Score 35-59)
    P3 = "P3"  # Low (Score 0-34)

class NewsSentiment(str, Enum):
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    NEUTRAL = "NEUTRAL"
    MIXED = "MIXED"

class NewsSection(str, Enum):
    MARKET_INTELLIGENCE = "MARKET_INTELLIGENCE"  # Indian Equities
    GLOBAL_MACRO = "GLOBAL_MACRO"                # Macro, Geopolitics, Commodities, FX
    GENERAL = "GENERAL"

class NewsSource(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    source_id: str = Field(index=True, unique=True)  # e.g., 'NSE_ANNOUNCEMENTS', 'RBI_PRESS'
    name: str
    source_type: NewsSourceType
    base_url: str
    feed_url: str
    credibility_weight: int = Field(default=20)  # out of 20
    is_active: bool = Field(default=True)
    last_fetched_at: Optional[datetime] = Field(default=None)
    status_msg: Optional[str] = Field(default="HEALTHY")

class NewsStoryCluster(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    cluster_id: str = Field(index=True, unique=True)  # e.g., 'STORY_20261108_FED_RATE'
    headline: str
    summary: str
    created_at: datetime = Field(default_factory=get_utc_now)
    last_updated: datetime = Field(default_factory=get_utc_now)

class NewsArticle(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    article_id: str = Field(index=True, unique=True)  # SHA-256 fingerprint of canonical URL / title
    canonical_url: str = Field(index=True)
    headline: str = Field(index=True)
    summary: str
    full_content: Optional[str] = Field(default=None)
    source_name: str = Field(index=True)
    source_id: str = Field(index=True)
    published_at: datetime = Field(index=True)
    ingested_at: datetime = Field(default_factory=get_utc_now, index=True)

    # Classification & Section Mapping
    section: NewsSection = Field(default=NewsSection.MARKET_INTELLIGENCE, index=True)
    story_cluster_id: Optional[str] = Field(default=None, index=True)
    sector: str = Field(default="Broad Market", index=True)

    # 100-Point Priority Scoring
    priority: NewsPriority = Field(default=NewsPriority.P2, index=True)
    priority_score: int = Field(default=50)  # 0 to 100
    market_significance_pts: int = Field(default=15)
    stock_relevance_pts: int = Field(default=15)
    source_credibility_pts: int = Field(default=15)
    potential_impact_pts: int = Field(default=10)
    recency_pts: int = Field(default=5)

    # Qualitative Assessment
    sentiment: NewsSentiment = Field(default=NewsSentiment.NEUTRAL, index=True)
    market_impact: str = Field(default="MEDIUM")  # CRITICAL, HIGH, MEDIUM, LOW, UNKNOWN
    impact_duration: str = Field(default="Multi-Day")  # Intraday, Multi-Day, Structural
    affected_assets: Optional[str] = Field(default=None)  # e.g. "NIFTY, BANK NIFTY, Crude Oil, USD/INR"

    # Provenance
    verification_status: VerificationStatus = Field(default=VerificationStatus.VERIFIED)
    is_official_evidence: bool = Field(default=False)  # True for NSE/BSE/RBI/SEBI

class NewsArticleEntity(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    article_id: str = Field(index=True)
    symbol: str = Field(index=True)  # e.g., 'TCS', 'HDFCBANK'
    bse_code: Optional[str] = Field(default=None)
    company_name: str
    is_primary: bool = Field(default=True)
    mention_type: str = Field(default="PRIMARY")  # PRIMARY, SECONDARY, COMPETITOR, INCIDENTAL, SECTOR
    relevance_score: int = Field(default=80)  # 0 to 100
    created_at: datetime = Field(default_factory=get_utc_now)

class NewsFetchLog(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    source_id: str = Field(index=True)
    status_code: int
    articles_found: int
    new_articles_ingested: int
    error_message: Optional[str] = Field(default=None)
    duration_ms: int
    fetched_at: datetime = Field(default_factory=get_utc_now)

# Consistent absolute path so the exact same SQLite database is accessed regardless of CWD
BACKEND_DIR = Path(__file__).resolve().parent
DB_PATH = BACKEND_DIR / "paper_trading.db"
sqlite_url = f"sqlite:///{DB_PATH.as_posix()}"
engine = create_engine(
    sqlite_url,
    connect_args={"check_same_thread": False, "timeout": 30.0}
)

def create_db_and_tables():
    SQLModel.metadata.create_all(engine)
    # Enable WAL mode and synchronous=NORMAL for robust concurrency and speed
    from sqlalchemy import text
    with engine.connect() as conn:
        try:
            conn.execute(text("PRAGMA journal_mode=WAL;"))
            conn.execute(text("PRAGMA synchronous=NORMAL;"))
            conn.commit()
        except Exception:
            pass

        # Perform lightweight migration for existing databases if columns don't exist
        for table, col_name, col_type in [
            ("user", "password_hash", "TEXT"),
            ("user", "salt", "TEXT"),
            ("user", "is_guest", "BOOLEAN DEFAULT 0"),
            ("user", "starting_balance", "FLOAT DEFAULT 1000000.0"),
            ("companymetadata", "bse_code", "TEXT"),
            ("companymetadata", "aliases", "TEXT"),
            ("newsarticleentity", "mention_type", "TEXT DEFAULT 'PRIMARY'"),
            ("newsarticleentity", "relevance_score", "INTEGER DEFAULT 80")
        ]:
            try:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type}"))
                conn.commit()
            except Exception:
                pass  # column already exists
