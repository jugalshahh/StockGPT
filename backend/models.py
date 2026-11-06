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
    status: OrderStatus = Field(default=OrderStatus.PENDING)
    rejection_reason: Optional[str] = Field(default=None)
    charges: float = Field(default=0.0)
    timestamp: datetime = Field(default_factory=get_utc_now)

    user_id: int = Field(foreign_key="user.id")
    user: Optional[User] = Relationship(back_populates="orders")

class Position(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    symbol: str = Field(index=True)
    product_type: OrderProduct = Field(default=OrderProduct.CNC)
    quantity: int = Field(default=0)  # Net quantity held
    avg_price: float = Field(default=0.0)  # Average entry price
    realized_pnl: float = Field(default=0.0)  # Realized PnL from partial or full closures
    
    user_id: int = Field(foreign_key="user.id")
    user: Optional[User] = Relationship(back_populates="positions")

class Trade(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    order_id: int = Field(foreign_key="order.id")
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
    timestamp: datetime = Field(default_factory=get_utc_now)

    user_id: int = Field(foreign_key="user.id")
    user: Optional[User] = Relationship(back_populates="trades")

class WatchlistItem(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    symbol: str = Field(index=True)
    name: str = Field(default="")
    exchange: str = Field(default="NSE")
    user_id: int = Field(foreign_key="user.id")
    user: Optional[User] = Relationship(back_populates="watchlist_items")

# Consistent absolute path so the exact same SQLite database is accessed regardless of CWD
BACKEND_DIR = Path(__file__).resolve().parent
DB_PATH = BACKEND_DIR / "paper_trading.db"
sqlite_url = f"sqlite:///{DB_PATH.as_posix()}"
engine = create_engine(sqlite_url, connect_args={"check_same_thread": False})

def create_db_and_tables():
    SQLModel.metadata.create_all(engine)
    # Perform lightweight migration for existing databases if columns don't exist
    from sqlalchemy import text
    with engine.connect() as conn:
        for col_def in [
            ("password_hash", "TEXT"),
            ("salt", "TEXT"),
            ("is_guest", "BOOLEAN DEFAULT 0"),
            ("starting_balance", "FLOAT DEFAULT 1000000.0")
        ]:
            col_name, col_type = col_def
            try:
                conn.execute(text(f"ALTER TABLE user ADD COLUMN {col_name} {col_type}"))
                conn.commit()
            except Exception:
                pass  # column already exists
