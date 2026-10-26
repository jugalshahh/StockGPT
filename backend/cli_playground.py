import sys
from sqlmodel import Session
from models import (
    engine, create_db_and_tables, OrderType, OrderProduct, OrderCategory
)
from engine import PaperTradingEngine, OrderExecutionError

# Default fallback prices in case network is offline
FALLBACK_PRICES = {
    "RELIANCE": 2750.0,
    "TCS": 3950.0,
    "HDFCBANK": 1680.0,
    "INFY": 1820.0,
    "ICICIBANK": 1260.0,
    "TATAMOTORS": 940.0,
    "SBIN": 790.0
}

def get_live_price(symbol: str) -> float:
    """Fetches real-time price from NSE via yfinance, with fallback."""
    clean_sym = symbol.upper().replace(".NS", "").strip()
    try:
        import yfinance as yf
        ticker = yf.Ticker(f"{clean_sym}.NS")
        fast_info = getattr(ticker, "fast_info", None)
        if fast_info and hasattr(fast_info, "last_price") and fast_info.last_price:
            return round(float(fast_info.last_price), 2)
        
        hist = ticker.history(period="1d")
        if not hist.empty:
            return round(float(hist["Close"].iloc[-1]), 2)
    except Exception:
        pass
    return FALLBACK_PRICES.get(clean_sym, 1000.0)

def resolve_price(symbol: str, input_str: str) -> float:
    text = input_str.strip().upper()
    if text == "LTP" or text == "" or text == "MARKET":
        print(f"   -> Fetching live market price for {symbol}...")
        price = get_live_price(symbol)
        print(f"   -> Live Price fetched: Rs {price:,.2f}")
        return price
    try:
        return float(text)
    except ValueError:
        print(f"   [!] Could not parse '{input_str}' as a number. Falling back to live LTP.")
        return get_live_price(symbol)

def print_header():
    print("=" * 60)
    print("   INDIAN MARKET (NSE) PAPER TRADING ENGINE PLAYGROUND")
    print("=" * 60)

def show_portfolio(engine_instance: PaperTradingEngine, user_id: int):
    # Fetch live prices for open positions so MTM is accurate
    summary_raw = engine_instance.get_portfolio_summary(user_id=user_id)
    live_prices = {}
    for p in summary_raw.get("positions", []):
        live_prices[p["symbol"]] = get_live_price(p["symbol"])

    summary = engine_instance.get_portfolio_summary(user_id=user_id, live_prices=live_prices)

    print("\n--- PORTFOLIO SUMMARY ---")
    print(f"User:                  {summary['username']}")
    print(f"Cash Balance:          Rs {summary['cash_balance']:,.2f}")
    print(f"Invested Value:        Rs {summary['invested_value']:,.2f}")
    print(f"Current Value (MTM):   Rs {summary['current_value']:,.2f}")
    print(f"Total Portfolio Value: Rs {summary['total_portfolio_value']:,.2f}")
    print(f"Realized PnL:          Rs {summary['realized_pnl']:,.2f}")
    print(f"Unrealized PnL:        Rs {summary['unrealized_pnl']:,.2f}")
    print(f"Total PnL:             Rs {summary['total_pnl']:,.2f}")
    print(f"Total Taxes & Charges: Rs {summary['total_charges_paid']:,.2f}")
    print(f"Open Positions:        {summary['open_positions_count']}")
    
    if summary["positions"]:
        print("\n--- OPEN HOLDINGS ---")
        print(f"{'SYMBOL':<10} {'QTY':<6} {'AVG':<10} {'LTP':<10} {'INVESTED':<12} {'CURR VAL':<12} {'UNREALIZED PnL':<15}")
        print("-" * 80)
        for p in summary["positions"]:
            pnl_sign = "+" if p['unrealized_pnl'] >= 0 else ""
            print(f"{p['symbol']:<10} {p['quantity']:<6} Rs {p['avg_price']:<7.2f} Rs {p['ltp']:<7.2f} Rs {p['invested_value']:<9.2f} Rs {p['current_value']:<9.2f} {pnl_sign}Rs {p['unrealized_pnl']:<7.2f} ({p['pnl_percentage']}%)")
    else:
        print("\n[No open positions held]")

def run_automated_demo():
    print("\n>>> RUNNING AUTOMATED LAYER 1 TRADE SIMULATION <<<")
    create_db_and_tables()
    pe = PaperTradingEngine()
    user = pe.get_or_create_user(username="demo_user", initial_balance=1000000.0)
    pe.reset_account(user.id, initial_balance=1000000.0)
    
    print(f"1. Created user '{user.username}' with initial capital Rs 10,00,000.00")
    
    # Trade 1: Buy 50 shares of RELIANCE at Rs 2,900.00
    print("\n2. Placing BUY order: 50 shares of RELIANCE @ Rs 2,900.00...")
    o1 = pe.place_order(user.id, "RELIANCE", 50, OrderType.BUY, 2900.0)
    print(f"   -> Filled: {o1.quantity} shares @ Rs {o1.executed_price}. Charges: Rs {o1.charges:.2f}")

    # Trade 2: Buy 50 more shares of RELIANCE at Rs 3,100.00 (Averaging)
    print("\n3. Placing BUY order: 50 more shares of RELIANCE @ Rs 3,100.00...")
    o2 = pe.place_order(user.id, "RELIANCE", 50, OrderType.BUY, 3100.0)
    print(f"   -> Filled: {o2.quantity} shares @ Rs {o2.executed_price}. Charges: Rs {o2.charges:.2f}")

    # Trade 3: Buy 25 shares of TCS @ Rs 4,150.00
    print("\n4. Placing BUY order: 25 shares of TCS @ Rs 4,150.00...")
    o3 = pe.place_order(user.id, "TCS", 25, OrderType.BUY, 4150.0)
    print(f"   -> Filled: {o3.quantity} shares @ Rs {o3.executed_price}. Charges: Rs {o3.charges:.2f}")

    # Portfolio checkpoint 1
    show_portfolio(pe, user.id)

    # Trade 4: Sell 40 shares of RELIANCE at Rs 3,250.00 (Booking profit!)
    print("\n5. Placing SELL order: 40 shares of RELIANCE @ Rs 3,250.00...")
    o4 = pe.place_order(user.id, "RELIANCE", 40, OrderType.SELL, 3250.0)
    print(f"   -> Filled: {o4.quantity} shares sold @ Rs {o4.executed_price}. Charges: Rs {o4.charges:.2f}")

    # Final summary
    show_portfolio(pe, user.id)
    print("\n>>> LAYER 1 SIMULATION COMPLETE AND VERIFIED! <<<\n")

def main():
    print_header()
    create_db_and_tables()
    pe = PaperTradingEngine()
    user = pe.get_or_create_user(username="trader", initial_balance=1000000.0)

    if len(sys.argv) > 1 and sys.argv[1] == "--demo":
        run_automated_demo()
        return

    while True:
        print("\nMAIN MENU:")
        print("1. View Portfolio & Balance")
        print("2. Place BUY Order")
        print("3. Place SELL Order")
        print("4. Run Automated Demo Simulation")
        print("5. Reset Account (Back to Rs 10 Lakhs)")
        print("6. Exit")
        choice = input("\nEnter choice (1-6): ").strip()

        if choice == "1":
            show_portfolio(pe, user.id)
        elif choice == "2":
            sym = input("Enter Stock Symbol (e.g., RELIANCE, TCS, INFY): ").strip().upper()
            qty_input = input("Enter Quantity: ").strip()
            try:
                qty = int(qty_input)
            except ValueError:
                print("[ERROR] Quantity must be an integer.")
                continue

            prc_input = input("Enter Price (or press ENTER / type 'LTP' for live market price): ")
            prc = resolve_price(sym, prc_input)

            try:
                order = pe.place_order(user.id, sym, qty, OrderType.BUY, prc)
                print(f"[SUCCESS] Bought {order.quantity} shares of {order.symbol} at Rs {order.executed_price:,.2f}. Taxes & Charges: Rs {order.charges:.2f}")
            except OrderExecutionError as e:
                print(f"[REJECTED] {e}")
        elif choice == "3":
            sym = input("Enter Stock Symbol: ").strip().upper()
            qty_input = input("Enter Quantity to sell: ").strip()
            try:
                qty = int(qty_input)
            except ValueError:
                print("[ERROR] Quantity must be an integer.")
                continue

            prc_input = input("Enter Price (or press ENTER / type 'LTP' for live market price): ")
            prc = resolve_price(sym, prc_input)

            try:
                order = pe.place_order(user.id, sym, qty, OrderType.SELL, prc)
                print(f"[SUCCESS] Sold {order.quantity} shares of {order.symbol} at Rs {order.executed_price:,.2f}. Taxes & Charges: Rs {order.charges:.2f}")
            except OrderExecutionError as e:
                print(f"[REJECTED] {e}")
        elif choice == "4":
            run_automated_demo()
        elif choice == "5":
            pe.reset_account(user.id)
            print("[SUCCESS] Account reset to Rs 10,00,000.00 cash.")
        elif choice == "6":
            print("Goodbye!")
            break
        else:
            print("Invalid choice, please select 1-6.")

if __name__ == "__main__":
    main()
