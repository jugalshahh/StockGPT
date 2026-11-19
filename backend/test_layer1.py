import pytest
from sqlmodel import Session, SQLModel, create_engine
from models import User, Order, Position, Trade, OrderType, OrderProduct, OrderCategory, OrderStatus
from engine import PaperTradingEngine, OrderExecutionError
from taxes import calculate_indian_charges

@pytest.fixture(autouse=True)
def market_hours(monkeypatch):
    """These engine tests trade 'during market hours' (outside hours orders become AMOs, like a real broker)."""
    import market_clock
    monkeypatch.setattr(market_clock, "is_market_open", lambda *a, **k: True)
    monkeypatch.setattr(market_clock, "after_mis_cutoff", lambda *a, **k: False)


@pytest.fixture(name="session")
def session_fixture():
    # In-memory SQLite for high-speed isolated testing
    test_engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(test_engine)
    with Session(test_engine) as session:
        yield session

def test_indian_charges_buy_delivery():
    # Buy 100 shares of RELIANCE at ₹3000 -> Turnover = ₹3,00,000
    charges = calculate_indian_charges(action="BUY", quantity=100, price=3000.0, product_type="CNC")
    assert charges.turnover == 300000.0
    # Zerodha delivery brokerage is ₹0
    assert charges.brokerage == 0.0
    # STT: 0.1% = 300.0
    assert charges.stt == 300.0
    # Stamp duty: 0.015% = 45.0
    assert charges.stamp_duty == 45.0
    # Total charges should be greater than zero and net amount = turnover + total_charges
    assert charges.total_charges > 0
    assert charges.net_amount == round(charges.turnover + charges.total_charges, 2)

def test_buy_order_execution(session: Session):
    engine = PaperTradingEngine(db_session=session)
    user = engine.get_or_create_user(username="test_buyer", initial_balance=500000.0, session=session)
    initial_balance = user.balance

    # Buy 50 shares of TCS at ₹4000
    order = engine.place_order(
        user_id=user.id,
        symbol="TCS",
        quantity=50,
        order_type=OrderType.BUY,
        price=4000.0,
        product_type=OrderProduct.CNC,
        session=session
    )

    assert order.status == OrderStatus.COMPLETED
    assert user.balance < initial_balance  # Cash deducted
    assert user.total_charges_paid > 0

    # Verify Position created
    summary = engine.get_portfolio_summary(user_id=user.id, live_prices={"TCS": 4000.0}, session=session)
    assert summary["open_positions_count"] == 1
    pos = summary["positions"][0]
    assert pos["symbol"] == "TCS"
    assert pos["quantity"] == 50
    assert pos["avg_price"] == 4000.0
    assert pos["invested_value"] == 200000.0

def test_averaging_up_on_multiple_buys(session: Session):
    engine = PaperTradingEngine(db_session=session)
    user = engine.get_or_create_user(username="averager", initial_balance=1000000.0, session=session)

    # Buy 10 shares of INFY at ₹1500
    engine.place_order(user.id, "INFY", 10, OrderType.BUY, 1500.0, session=session)
    # Buy 10 more shares of INFY at ₹1700
    engine.place_order(user.id, "INFY", 10, OrderType.BUY, 1700.0, session=session)

    summary = engine.get_portfolio_summary(user.id, session=session)
    pos = summary["positions"][0]
    assert pos["quantity"] == 20
    # Weighted avg = (10*1500 + 10*1700) / 20 = 1600.0
    assert pos["avg_price"] == 1600.0

def test_sell_order_realized_profit(session: Session):
    engine = PaperTradingEngine(db_session=session)
    user = engine.get_or_create_user(username="profit_taker", initial_balance=500000.0, session=session)

    # 1. Buy 20 shares of HDFCBANK at ₹1500 (Cost = ₹30,000 + charges)
    engine.place_order(user.id, "HDFCBANK", 20, OrderType.BUY, 1500.0, session=session)
    balance_after_buy = user.balance

    # 2. Sell 10 shares of HDFCBANK at ₹1600 (Gross Profit = 10 * 100 = ₹1,000)
    sell_order = engine.place_order(user.id, "HDFCBANK", 10, OrderType.SELL, 1600.0, session=session)
    assert sell_order.status == OrderStatus.COMPLETED

    # Balance should have increased from sales proceeds
    assert user.balance > balance_after_buy
    # Realized PnL should be around ₹1,000 minus charges
    assert user.realized_pnl > 900.0

    # Remaining position should have 10 shares
    summary = engine.get_portfolio_summary(user.id, session=session)
    assert summary["positions"][0]["quantity"] == 10
    assert summary["positions"][0]["avg_price"] == 1500.0

def test_insufficient_funds_rejection(session: Session):
    engine = PaperTradingEngine(db_session=session)
    user = engine.get_or_create_user(username="small_trader", initial_balance=5000.0, session=session)

    # Try to buy 100 shares of RELIANCE at ₹3000 (Needs ₹3,00,000)
    with pytest.raises(OrderExecutionError, match="Insufficient funds"):
        engine.place_order(user.id, "RELIANCE", 100, OrderType.BUY, 3000.0, session=session)

def test_insufficient_holdings_sell_rejection(session: Session):
    engine = PaperTradingEngine(db_session=session)
    user = engine.get_or_create_user(username="short_seller", initial_balance=50000.0, session=session)

    # Try to sell shares not owned
    with pytest.raises(OrderExecutionError, match="Insufficient holdings"):
        engine.place_order(user.id, "SBIN", 10, OrderType.SELL, 800.0, session=session)
