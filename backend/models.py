import os
from pathlib import Path
from datetime import datetime, timezone
from enum import Enum
from typing import List, Optional
from sqlalchemy import UniqueConstraint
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
    last_login_at: Optional[datetime] = Field(default=None)
    # Incremented on every "reset account"; tokens issued before a password change carry an older value
    token_version: int = Field(default=0)
    account_cycle: int = Field(default=1)  # trades from earlier resets are kept with older cycle numbers

    orders: List["Order"] = Relationship(back_populates="user")
    positions: List["Position"] = Relationship(back_populates="user")
    trades: List["Trade"] = Relationship(back_populates="user")
    watchlist_items: List["WatchlistItem"] = Relationship(back_populates="user")

def lock_user(session, user_id: int) -> Optional["User"]:
    """Re-reads a user row with a row lock (SELECT ... FOR UPDATE on Postgres; SQLite already serialises writes)
    so two transactions changing the same cash balance at once can't overwrite each other's update."""
    from sqlmodel import select
    stmt = select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)
    return session.exec(stmt).first()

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
    # Broker-style order attributes (plain strings so no DB enum migration is needed)
    variety: str = Field(default="REGULAR", index=True)   # REGULAR | AMO | GTT
    sl_market: bool = Field(default=False)                 # SL-M: market order once the trigger is hit
    triggered: bool = Field(default=False)                 # SL order whose trigger was hit (now a limit order)
    validity: str = Field(default="DAY")                   # DAY (expires at close) | GTT (1 year)
    expires_at: Optional[datetime] = Field(default=None)
    updated_at: Optional[datetime] = Field(default=None)
    tag: str = Field(default="")                           # e.g. "auto-square-off", "alert", "bracket-sl"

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
    dp_charges: float = Field(default=0.0)                 # depository charge on delivery sells (included in total_charges)
    realized_pnl: float = Field(default=0.0)
    timestamp: datetime = Field(default_factory=get_utc_now, index=True)
    account_cycle: int = Field(default=1, index=True)

    user_id: int = Field(foreign_key="user.id", index=True)
    user: Optional[User] = Relationship(back_populates="trades")

class TradeJournal(SQLModel, table=True):
    """One journal entry per executed trade: the why, the feeling and the lesson."""
    id: Optional[int] = Field(default=None, primary_key=True)
    trade_id: int = Field(foreign_key="trade.id", index=True, unique=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    setup: str = Field(default="")            # e.g. "Breakout", "Pullback to EMA21"
    thesis: str = Field(default="")           # why the trade was taken
    emotion: str = Field(default="")          # Calm / FOMO / Fear / Greed / Revenge / Confident
    rating: int = Field(default=0)            # 1-5 execution quality
    followed_plan: Optional[bool] = Field(default=None)
    mistakes: str = Field(default="")
    lessons: str = Field(default="")
    tags: str = Field(default="")             # comma separated
    notes: str = Field(default="")
    created_at: datetime = Field(default_factory=get_utc_now)
    updated_at: datetime = Field(default_factory=get_utc_now)

class AppSetting(SQLModel, table=True):
    """Small key/value store (e.g. the auto-generated token signing secret)."""
    key: str = Field(primary_key=True)
    value: str


class CashLedger(SQLModel, table=True):
    """Every change to a user's virtual cash outside of trading (deposits, resets) - full audit trail."""
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    kind: str = Field(default="DEPOSIT")       # DEPOSIT | RESET
    amount: float = Field(default=0.0)
    balance_after: float = Field(default=0.0)
    note: str = Field(default="")
    created_at: datetime = Field(default_factory=get_utc_now, index=True)


class FnoPosition(SQLModel, table=True):
    """Options position (net quantity in units = lots x lot size; negative = short/written)."""
    __tablename__ = "fno_position"
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    underlying: str = Field(index=True)          # NIFTY | BANKNIFTY | FINNIFTY | <stock symbol>
    expiry: str = Field(index=True)              # YYYY-MM-DD
    strike: float
    opt_type: str                                # CE | PE
    lot_size: int
    quantity: int = Field(default=0)             # units, signed
    avg_price: float = Field(default=0.0)
    realized_pnl: float = Field(default=0.0)
    margin: float = Field(default=0.0)           # cash blocked for short options
    product: str = Field(default="NRML")         # NRML (carry) | MIS (intraday)
    updated_at: datetime = Field(default_factory=get_utc_now)


class FnoTrade(SQLModel, table=True):
    __tablename__ = "fno_trade"
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    underlying: str = Field(index=True)
    expiry: str
    strike: float
    opt_type: str
    side: str                                    # BUY | SELL | SETTLE
    quantity: int                                # units (positive)
    lots: int
    price: float
    spot: float = Field(default=0.0)
    iv: float = Field(default=0.0)
    charges: float = Field(default=0.0)
    realized_pnl: float = Field(default=0.0)
    note: str = Field(default="")
    timestamp: datetime = Field(default_factory=get_utc_now, index=True)


class StrategyAlert(SQLModel, table=True):
    """A strategy script watching one symbol/timeframe. Evaluated on every CLOSED bar with the same engine as the
    backtester; signals become AlertEvents, optional paper orders and an optional webhook call."""
    __tablename__ = "strategy_alert"
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    name: str = Field(default="Strategy alert")
    symbol: str = Field(index=True)
    interval: str = Field(default="15m")             # 1m 5m 15m 30m 1h 1d
    mode: str = Field(default="preset")              # preset | rules | python
    preset: Optional[str] = Field(default=None)
    entry_rule: str = Field(default="")
    exit_rule: str = Field(default="")
    short_entry_rule: str = Field(default="")
    short_exit_rule: str = Field(default="")
    code: str = Field(default="")
    settings_json: str = Field(default="{}")          # BacktestSettings (direction, stops, targets, ...)
    action: str = Field(default="notify")             # notify | paper
    quantity: int = Field(default=1)
    product_type: str = Field(default="MIS")
    webhook_url: str = Field(default="")
    webhook_secret: str = Field(default="")
    active: bool = Field(default=True, index=True)
    last_bar_ts: int = Field(default=0)              # newest closed bar already evaluated (unix s)
    position: int = Field(default=0)                  # strategy state after last bar: 1 long, -1 short, 0 flat
    last_checked_at: Optional[datetime] = Field(default=None)
    last_error: str = Field(default="")
    trigger_count: int = Field(default=0)
    created_at: datetime = Field(default_factory=get_utc_now)


class AlertEvent(SQLModel, table=True):
    """One fired signal (BUY / SELL / SELL_SHORT / BUY_TO_COVER)."""
    __tablename__ = "alert_event"
    id: Optional[int] = Field(default=None, primary_key=True)
    alert_id: Optional[int] = Field(default=None, foreign_key="strategy_alert.id", index=True)
    price_alert_id: Optional[int] = Field(default=None, index=True)   # set for simple price alerts
    user_id: int = Field(foreign_key="user.id", index=True)
    symbol: str
    interval: str
    action: str
    price: float
    reason: str = Field(default="")
    bar_time: int = Field(default=0)
    message: str = Field(default="")
    order_id: Optional[int] = Field(default=None)
    order_status: str = Field(default="")             # placed / skipped: why / failed: why
    webhook_status: str = Field(default="")
    read: bool = Field(default=False, index=True)
    created_at: datetime = Field(default_factory=get_utc_now, index=True)


class Fundamentals(SQLModel, table=True):
    """Daily fundamentals snapshot per NSE stock (screener universe + any symbol looked up). Percentages are stored
    as percent numbers (15.2 = 15.2%), money in rupee crore, debt/equity as a plain ratio."""
    id: Optional[int] = Field(default=None, primary_key=True)
    symbol: str = Field(index=True, unique=True)
    name: str = Field(default="")
    sector: str = Field(default="")
    industry: str = Field(default="")
    in_universe: bool = Field(default=False, index=True)    # part of the Nifty 500 screener universe
    price: Optional[float] = None
    market_cap_cr: Optional[float] = None
    pe: Optional[float] = None
    forward_pe: Optional[float] = None
    pb: Optional[float] = None
    peg: Optional[float] = None
    ev_ebitda: Optional[float] = None
    eps: Optional[float] = None
    book_value: Optional[float] = None
    dividend_yield: Optional[float] = None
    roe: Optional[float] = None
    roa: Optional[float] = None
    roce: Optional[float] = None
    profit_margin: Optional[float] = None
    operating_margin: Optional[float] = None
    revenue_growth: Optional[float] = None
    earnings_growth: Optional[float] = None
    debt_to_equity: Optional[float] = None
    current_ratio: Optional[float] = None
    beta: Optional[float] = None
    high_52w: Optional[float] = None
    low_52w: Optional[float] = None
    promoter_pct: Optional[float] = None       # insiders / promoter group
    institution_pct: Optional[float] = None    # FII + DII + mutual funds
    revenue_cr: Optional[float] = None
    net_income_cr: Optional[float] = None
    summary: str = Field(default="")
    detail_json: str = Field(default="")        # statements + shareholding + profile (filled on first detail view)
    detail_updated_at: Optional[datetime] = None
    extra_json: str = Field(default="")         # extra Yahoo fields for the live screener (JSON)
    error: str = Field(default="")
    updated_at: Optional[datetime] = Field(default=None, index=True)


class PriceAlert(SQLModel, table=True):
    """Simple price alert, checked by the broker clock every few seconds in market hours."""
    __tablename__ = "price_alert"
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    symbol: str = Field(index=True)
    condition: str = Field(default="crossing_up")   # crossing_up | crossing_down | above | below | change_up | change_down
    value: float = Field(default=0.0)                # price, or % day change for change_*
    note: str = Field(default="")
    repeat: bool = Field(default=False)              # crossing alerts only: fire on every crossing
    active: bool = Field(default=True, index=True)
    last_price: Optional[float] = None               # previous observation (crossing detection)
    trigger_count: int = Field(default=0)
    triggered_at: Optional[datetime] = None
    triggered_price: Optional[float] = None
    created_at: datetime = Field(default_factory=get_utc_now)


class TelegramLink(SQLModel, table=True):
    """Telegram chat that receives a user's alerts. Linked by sending /start <code> to the bot."""
    __tablename__ = "telegram_link"
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True, unique=True)
    chat_id: Optional[str] = Field(default=None, index=True)
    tg_username: str = Field(default="")
    link_code: str = Field(default="", index=True)
    code_created_at: Optional[datetime] = None
    linked_at: Optional[datetime] = None
    notify_orders: bool = Field(default=True)

class StoredCandle(SQLModel, table=True):
    """Intraday candle history kept beyond Yahoo's short window (1m: 7 days, 5m/15m: 60 days).
    Filled every time a chart is loaded, so history keeps growing while the market trades."""
    __tablename__ = "stored_candle"
    __table_args__ = (UniqueConstraint("symbol", "interval", "ts", name="uq_candle_sym_int_ts"),)
    id: Optional[int] = Field(default=None, primary_key=True)
    symbol: str = Field(index=True)
    interval: str = Field(index=True)
    ts: int = Field(index=True)                # candle open time, unix seconds (UTC)
    open: float
    high: float
    low: float
    close: float
    volume: int = Field(default=0)

class SavedStrategy(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    name: str
    kind: str = Field(default="rules")       # rules | python
    entry_rule: str = Field(default="")
    exit_rule: str = Field(default="")
    code: str = Field(default="")
    settings_json: str = Field(default="{}")
    created_at: datetime = Field(default_factory=get_utc_now)
    updated_at: datetime = Field(default_factory=get_utc_now)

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

# -------------------------------------------------------------
# DATABASE ENGINE
# -------------------------------------------------------------
class ExchangeFiling(SQLModel, table=True):
    """Every NSE corporate filing the collector has seen (announcements, corporate actions, results notices,
    insider disclosures), kept so a company's filing history grows past NSE's short RSS window."""
    __tablename__ = "exchange_filing"
    id: Optional[int] = Field(default=None, primary_key=True)
    uid: str = Field(index=True, unique=True)          # sha1 of feed + link + title + pubDate
    symbol: Optional[str] = Field(default=None, index=True)
    company: str = Field(default="")
    category: str = Field(default="announcement", index=True)   # announcement, corporate_action, results, insider
    subject: str = Field(default="")
    details: str = Field(default="")
    published_at: Optional[datetime] = Field(default=None, index=True)   # UTC
    published_raw: str = Field(default="")
    link: str = Field(default="")
    source: str = Field(default="NSE RSS")
    fetched_at: datetime = Field(default_factory=get_utc_now)


class InsiderTrade(SQLModel, table=True):
    """One transaction from an NSE insider-trading disclosure (SEBI PIT regulation 7(2)), parsed from its XBRL."""
    __tablename__ = "insider_trade"
    id: Optional[int] = Field(default=None, primary_key=True)
    uid: str = Field(index=True, unique=True)          # xbrl link + context, or an import row hash
    symbol: str = Field(index=True)
    company: str = Field(default="")
    person: str = Field(default="")
    person_category: str = Field(default="")
    instrument: str = Field(default="")
    txn_type: str = Field(default="")                   # Buy, Sell, Pledge, Revoke, Invoke ...
    mode: str = Field(default="")                       # Market Purchase, ESOP, Off Market ...
    qty: Optional[float] = Field(default=None)
    value_inr: Optional[float] = Field(default=None)
    before_qty: Optional[float] = Field(default=None)
    before_pct: Optional[float] = Field(default=None)
    after_qty: Optional[float] = Field(default=None)
    after_pct: Optional[float] = Field(default=None)
    trade_from: Optional[str] = Field(default=None)
    trade_to: Optional[str] = Field(default=None)
    intimated_on: Optional[str] = Field(default=None)
    exchange: str = Field(default="")
    filed_at: Optional[datetime] = Field(default=None, index=True)       # UTC
    xbrl_url: str = Field(default="")
    source: str = Field(default="NSE XBRL")
    fetched_at: datetime = Field(default_factory=get_utc_now)


class QuarterResult(SQLModel, table=True):
    """Quarterly results kept forever: every quarter Yahoo returns is stored, so the history grows past Yahoo's
    ~5 quarters, and quarters imported from a results file (NSE/BSE download, Screener export) fill the past."""
    __tablename__ = "quarter_result"
    __table_args__ = (UniqueConstraint("symbol", "period_end", name="uq_quarter_sym_period"),)
    id: Optional[int] = Field(default=None, primary_key=True)
    symbol: str = Field(index=True)
    period_end: str = Field(index=True)                 # YYYY-MM-DD
    revenue_cr: Optional[float] = Field(default=None)
    operating_profit_cr: Optional[float] = Field(default=None)
    ebitda_cr: Optional[float] = Field(default=None)
    net_profit_cr: Optional[float] = Field(default=None)
    eps: Optional[float] = Field(default=None)
    eps_basis: str = Field(default="")                  # reported, or approx (net profit / shares outstanding)
    source: str = Field(default="Yahoo Finance")
    updated_at: datetime = Field(default_factory=get_utc_now)


# Production MUST set DATABASE_URL to a persistent Postgres database (e.g. Neon / Supabase / Render Postgres).
# Render's free web-service disk is wiped on every restart/redeploy, which previously deleted all users & trades.
# Without DATABASE_URL we fall back to a local SQLite file for development.
BACKEND_DIR = Path(__file__).resolve().parent
DB_PATH = BACKEND_DIR / "paper_trading.db"

def _use_temp_db() -> bool:
    """USE_TEMP_DB=1 runs on a throwaway SQLite file even when DATABASE_URL is set (e.g. while the Postgres
    provider is over its free quota), without having to delete the DATABASE_URL secret."""
    return os.environ.get("USE_TEMP_DB", "").strip() == "1"

def _resolve_database_url() -> str:
    if _use_temp_db():
        return "sqlite:////tmp/paper_trading.db"   # /tmp is always writable in the container
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if not url:
        return f"sqlite:///{DB_PATH.as_posix()}"
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url

DATABASE_URL = _resolve_database_url()
IS_SQLITE = DATABASE_URL.startswith("sqlite")

if IS_SQLITE:
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False, "timeout": 30.0})
else:
    engine = create_engine(
        DATABASE_URL,
        pool_pre_ping=True,      # survive serverless Postgres idling connections
        pool_recycle=300,
        pool_size=5,
        max_overflow=5,
    )

# Every query counts as database activity and every committed write invalidates cached reads of that table
# (db_activity.py): polled endpoints are served from memory so a serverless Postgres can sleep between changes.
import db_activity  # noqa: E402
db_activity.install(engine)

def describe_database() -> str:
    if IS_SQLITE:
        return "sqlite (ephemeral on Render - set DATABASE_URL for persistence)"
    return "postgresql (persistent)"


def storage_is_temporary() -> bool:
    """True when accounts will be wiped on the next restart: SQLite on a host with a throwaway disk
    (Render sets RENDER=true). Local SQLite on your own machine is persistent."""
    import os
    return IS_SQLITE and (bool(os.environ.get("RENDER")) or _use_temp_db())

def _add_missing_columns():
    """Tiny, portable migration: add any model column missing from an existing table."""
    from sqlalchemy import inspect, text
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    dialect = engine.dialect
    preparer = dialect.identifier_preparer
    for table in SQLModel.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue
        present = {c["name"] for c in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in present:
                continue
            col_type = column.type.compile(dialect=dialect)
            default_sql = ""
            default = getattr(column.default, "arg", None) if column.default is not None else None
            if isinstance(default, bool):
                default_sql = f" DEFAULT {'TRUE' if default else 'FALSE'}" if not IS_SQLITE else f" DEFAULT {1 if default else 0}"
            elif isinstance(default, (int, float)):
                default_sql = f" DEFAULT {default}"
            elif isinstance(default, str):
                default_sql = " DEFAULT '" + default.replace("'", "''") + "'"
            stmt = f"ALTER TABLE {preparer.quote(table.name)} ADD COLUMN {preparer.quote(column.name)} {col_type}{default_sql}"
            try:
                with engine.begin() as conn:
                    conn.execute(text(stmt))
            except Exception as e:  # pragma: no cover - logged, never fatal
                print(f"[migration] skipped {table.name}.{column.name}: {e}")
    if not IS_SQLITE and "alert_event" in existing_tables:
        cols = {c["name"]: c for c in inspector.get_columns("alert_event")}
        if cols.get("alert_id", {}).get("nullable") is False:
            try:
                with engine.begin() as conn:
                    conn.execute(text('ALTER TABLE alert_event ALTER COLUMN alert_id DROP NOT NULL'))
            except Exception as e:  # pragma: no cover
                print(f"[migration] alert_event.alert_id nullable: {e}")

def create_db_and_tables():
    SQLModel.metadata.create_all(engine)
    if IS_SQLITE:
        from sqlalchemy import text
        with engine.connect() as conn:
            try:
                conn.execute(text("PRAGMA journal_mode=WAL;"))
                conn.execute(text("PRAGMA synchronous=NORMAL;"))
                conn.commit()
            except Exception:
                pass
    _add_missing_columns()


class BacktestRun(SQLModel, table=True):
    """A saved backtest for Strategy Lab history (e.g. the Autopilot bot's night lab).
    Written only when a backtest request sets save_history; see backtest_history.py."""
    __tablename__ = "backtest_run"
    id: Optional[int] = Field(default=None, primary_key=True)
    run_id: str = Field(index=True, unique=True)
    user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    source: str = Field(default="web", index=True)      # bot | web
    batch: str = Field(default="", index=True)          # e.g. night-lab-2026-12-12
    symbol: str = Field(default="", index=True)
    mode: str = Field(default="preset")
    preset: str = Field(default="")
    label: str = Field(default="")
    interval: str = Field(default="1d")
    period: str = Field(default="1y")
    request_json: str = Field(default="{}")
    summary_json: str = Field(default="{}")
    result_json: str = Field(default="{}")
    created_at: datetime = Field(default_factory=get_utc_now, index=True)
