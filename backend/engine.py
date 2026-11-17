from datetime import datetime, timezone
from typing import Dict, List, Optional
from sqlmodel import Session, select
from models import (
    User, Order, Position, Trade, WatchlistItem,
    OrderType, OrderProduct, OrderCategory, OrderStatus, engine, get_utc_now
)
from taxes import calculate_indian_charges, TradeCharges

class OrderExecutionError(Exception):
    pass

class PaperTradingEngine:
    def __init__(self, db_session: Optional[Session] = None):
        self._session = db_session

    def _get_session(self) -> Session:
        if self._session:
            return self._session
        return Session(engine, expire_on_commit=False)

    def get_or_create_user(self, username: str = "trader", initial_balance: float = 1000000.0, session: Optional[Session] = None) -> User:
        owns_session = session is None
        sess = session or self._get_session()
        try:
            user = sess.exec(select(User).where(User.username == username)).first()
            if not user:
                user = User(
                    username=username,
                    balance=initial_balance,
                    realized_pnl=0.0,
                    total_charges_paid=0.0
                )
                sess.add(user)
                sess.commit()
                sess.refresh(user)

                # Add default bluechip watchlist for NSE
                default_symbols = [
                    ("RELIANCE", "Reliance Industries Ltd"),
                    ("TCS", "Tata Consultancy Services Ltd"),
                    ("HDFCBANK", "HDFC Bank Ltd"),
                    ("INFY", "Infosys Ltd"),
                    ("ICICIBANK", "ICICI Bank Ltd"),
                    ("ITC", "ITC Limited"),
                    ("BHARTIARTL", "Bharti Airtel Ltd"),
                    ("SBIN", "State Bank of India")
                ]
                for sym, name in default_symbols:
                    sess.add(WatchlistItem(symbol=sym, name=name, exchange="NSE", user_id=user.id))
                sess.commit()
            return user
        finally:
            if owns_session and not self._session:
                sess.close()

    def place_order(
        self,
        user_id: int,
        symbol: str,
        quantity: int,
        order_type: OrderType,
        price: float,
        product_type: OrderProduct = OrderProduct.CNC,
        category: OrderCategory = OrderCategory.MARKET,
        trigger_price: Optional[float] = None,
        target_price: Optional[float] = None,
        parent_order_id: Optional[int] = None,
        session: Optional[Session] = None
    ) -> Order:
        """
        Validates, calculates taxes, matches order, updates positions, and modifies user ledger.
        Supports Zerodha-style Stoploss (SL) and Target (OCO / GTT) legs.
        """
        symbol = symbol.upper().strip()
        from indices import is_index
        if is_index(symbol):
            raise OrderExecutionError(f"{symbol} is an index and can't be traded directly.")
        if quantity <= 0:
            raise OrderExecutionError("Quantity must be greater than zero.")
        if price <= 0:
            raise OrderExecutionError("Price must be greater than zero.")

        owns_session = session is None
        sess = session or self._get_session()
        try:
            user = sess.exec(select(User).where(User.id == user_id)).first()
            if not user:
                raise OrderExecutionError(f"User with ID {user_id} not found.")

            charges: TradeCharges = calculate_indian_charges(
                action=order_type.value,
                quantity=quantity,
                price=price,
                product_type=product_type.value
            )

            # Check if order is a Trigger / Pending SL or Limit order
            is_pending_trigger = (category == OrderCategory.SL and trigger_price is not None)
            
            order = Order(
                symbol=symbol,
                quantity=quantity,
                price=price,
                executed_price=None if is_pending_trigger else price,
                executed_quantity=0 if is_pending_trigger else quantity,
                trigger_price=trigger_price,
                target_price=target_price,
                parent_order_id=parent_order_id,
                order_type=order_type,
                product_type=product_type,
                category=category,
                status=OrderStatus.PENDING if is_pending_trigger else OrderStatus.PENDING,
                charges=charges.total_charges,
                user_id=user_id,
                timestamp=get_utc_now()
            )
            sess.add(order)
            sess.flush()  # To obtain order.id

            if not is_pending_trigger:
                if order_type == OrderType.BUY:
                    self._execute_buy(sess, user, order, charges)
                else:
                    self._execute_sell(sess, user, order, charges)

                order.status = OrderStatus.COMPLETED

                # Zerodha Bracket / GTT Order Behavior:
                # If a BUY order completed with stoploss or target attached, automatically place the protective exit legs
                if order_type == OrderType.BUY:
                    if trigger_price is not None and trigger_price > 0:
                        # Create Stoploss SELL leg (Pending Trigger)
                        sl_order = Order(
                            symbol=symbol,
                            quantity=quantity,
                            price=trigger_price,
                            executed_price=None,
                            executed_quantity=0,
                            trigger_price=trigger_price,
                            target_price=None,
                            parent_order_id=order.id,
                            order_type=OrderType.SELL,
                            product_type=product_type,
                            category=OrderCategory.SL,
                            status=OrderStatus.PENDING,
                            charges=0.0,
                            user_id=user_id,
                            timestamp=get_utc_now()
                        )
                        sess.add(sl_order)

                    if target_price is not None and target_price > 0:
                        # Create Target Limit SELL leg (Pending Trigger)
                        target_order = Order(
                            symbol=symbol,
                            quantity=quantity,
                            price=target_price,
                            executed_price=None,
                            executed_quantity=0,
                            trigger_price=target_price,
                            target_price=None,
                            parent_order_id=order.id,
                            order_type=OrderType.SELL,
                            product_type=product_type,
                            category=OrderCategory.LIMIT,
                            status=OrderStatus.PENDING,
                            charges=0.0,
                            user_id=user_id,
                            timestamp=get_utc_now()
                        )
                        sess.add(target_order)

            sess.commit()
            sess.refresh(order)
            return order
        except Exception as e:
            sess.rollback()
            raise e
        finally:
            if owns_session and not self._session:
                sess.close()

    def _execute_buy(self, sess: Session, user: User, order: Order, charges: TradeCharges):
        required_funds = charges.net_amount  # turnover + total_charges
        if user.balance < required_funds:
            order.status = OrderStatus.REJECTED
            order.rejection_reason = f"Insufficient funds: Required ₹{required_funds:,.2f}, Available ₹{user.balance:,.2f}"
            sess.commit()
            raise OrderExecutionError(order.rejection_reason)

        # Deduct balance and accumulate charges
        user.balance = round(user.balance - required_funds, 2)
        user.total_charges_paid = round(user.total_charges_paid + charges.total_charges, 2)

        # Find or create Position (strictly 1 row per user, symbol, product_type)
        position = sess.exec(
            select(Position).where(
                Position.user_id == user.id,
                Position.symbol == order.symbol,
                Position.product_type == order.product_type
            )
        ).first()

        if not position:
            position = Position(
                symbol=order.symbol,
                product_type=order.product_type,
                quantity=order.quantity,
                avg_price=order.executed_price,
                realized_pnl=0.0,
                user_id=user.id
            )
            sess.add(position)
        elif position.quantity == 0:
            position.quantity = order.quantity
            position.avg_price = order.executed_price
            sess.add(position)
        else:
            # Weighted average price formula
            current_cost = position.quantity * position.avg_price
            new_cost = order.quantity * order.executed_price
            position.quantity += order.quantity
            position.avg_price = round((current_cost + new_cost) / position.quantity, 2)
            sess.add(position)

        # Record Trade
        trade = Trade(
            account_cycle=user.account_cycle or 1,
            order_id=order.id,
            symbol=order.symbol,
            order_type=order.order_type,
            product_type=order.product_type,
            quantity=order.quantity,
            price=order.executed_price,
            turnover=charges.turnover,
            brokerage=charges.brokerage,
            stt=charges.stt,
            exchange_charges=charges.exchange_charges,
            sebi_charges=charges.sebi_charges,
            stamp_duty=charges.stamp_duty,
            gst=charges.gst,
            total_charges=charges.total_charges,
            realized_pnl=0.0,
            user_id=user.id
        )
        sess.add(trade)

    def _execute_sell(self, sess: Session, user: User, order: Order, charges: TradeCharges):
        # 1. Look for matching position with quantity > 0 for this symbol and product_type
        position = sess.exec(
            select(Position).where(
                Position.user_id == user.id,
                Position.symbol == order.symbol,
                Position.product_type == order.product_type,
                Position.quantity > 0
            )
        ).first()

        # 2. If user holds shares in this symbol under another product_type (e.g. CNC vs MIS), seamlessly execute against it
        if not position or position.quantity < order.quantity:
            alt_position = sess.exec(
                select(Position).where(
                    Position.user_id == user.id,
                    Position.symbol == order.symbol,
                    Position.quantity >= order.quantity
                )
            ).first()
            if alt_position:
                position = alt_position
                order.product_type = alt_position.product_type

        # 3. If still not found, check total aggregate quantity across all product types for this symbol
        if not position or position.quantity < order.quantity:
            total_held = sess.exec(
                select(Position).where(
                    Position.user_id == user.id,
                    Position.symbol == order.symbol
                )
            ).all()
            total_qty = sum(p.quantity for p in total_held)
            order.status = OrderStatus.REJECTED
            order.rejection_reason = f"Insufficient holdings: Attempted to sell {order.quantity}, but you only hold {total_qty} shares of {order.symbol}."
            sess.commit()
            raise OrderExecutionError(order.rejection_reason)

        # Calculate gross realized pnl & net realized pnl after trade charges
        gross_pnl = (order.executed_price - position.avg_price) * order.quantity
        trade_net_pnl = round(gross_pnl - charges.total_charges, 2)

        # Credit net sale amount to user balance
        credit_amount = charges.net_amount  # turnover - total_charges
        user.balance = round(user.balance + credit_amount, 2)
        user.realized_pnl = round(user.realized_pnl + trade_net_pnl, 2)
        user.total_charges_paid = round(user.total_charges_paid + charges.total_charges, 2)

        # Update position
        position.quantity -= order.quantity
        position.realized_pnl = round(position.realized_pnl + trade_net_pnl, 2)
        sess.add(position)

        # Record Trade
        trade = Trade(
            account_cycle=user.account_cycle or 1,
            order_id=order.id,
            symbol=order.symbol,
            order_type=order.order_type,
            product_type=order.product_type,
            quantity=order.quantity,
            price=order.executed_price,
            turnover=charges.turnover,
            brokerage=charges.brokerage,
            stt=charges.stt,
            exchange_charges=charges.exchange_charges,
            sebi_charges=charges.sebi_charges,
            stamp_duty=charges.stamp_duty,
            gst=charges.gst,
            total_charges=charges.total_charges,
            realized_pnl=trade_net_pnl,
            user_id=user.id
        )
        sess.add(trade)

    def check_and_execute_pending_orders(
        self,
        live_prices: Dict[str, float],
        session: Optional[Session] = None
    ) -> List[Order]:
        """
        Scans all PENDING conditional orders (Stoploss and Target/Limit) and checks
        against incoming live LTP ticks. If a target or stoploss price condition is met:
        1. Automatically executes the sell leg at the target or SL trigger price.
        2. Automatically cancels the sibling bracket order (OCO - One Cancels Other).
        3. Returns the list of newly executed orders.
        """
        owns_session = session is None
        sess = session or self._get_session()
        executed_orders = []

        try:
            pending_orders = sess.exec(
                select(Order).where(Order.status == OrderStatus.PENDING)
            ).all()

            for order in pending_orders:
                sym = order.symbol.upper()
                if sym not in live_prices:
                    continue

                current_ltp = live_prices[sym]
                should_execute = False
                exec_price = current_ltp

                # Case 1: Target order (category == LIMIT, order_type == SELL)
                # Triggers when market LTP rises to or above target price
                if order.order_type == OrderType.SELL and order.category == OrderCategory.LIMIT:
                    target_lvl = order.price or order.trigger_price
                    if target_lvl is not None and current_ltp >= target_lvl:
                        should_execute = True
                        exec_price = target_lvl

                # Case 2: Stoploss order (category == SL, order_type == SELL)
                # Triggers when market LTP drops to or below trigger price
                elif order.order_type == OrderType.SELL and order.category == OrderCategory.SL:
                    sl_lvl = order.trigger_price or order.price
                    if sl_lvl is not None and current_ltp <= sl_lvl:
                        should_execute = True
                        exec_price = sl_lvl

                # Case 3: Buy Limit or Buy SL (if any)
                elif order.order_type == OrderType.BUY and order.category == OrderCategory.LIMIT:
                    if order.price is not None and current_ltp <= order.price:
                        should_execute = True
                        exec_price = order.price

                if should_execute:
                    user = sess.get(User, order.user_id)
                    if not user:
                        continue

                    # Calculate taxes and charges for execution
                    charges = calculate_indian_charges(
                        action=order.order_type.value,
                        quantity=order.quantity,
                        price=exec_price,
                        product_type=order.product_type.value
                    )

                    order.executed_price = exec_price
                    order.executed_quantity = order.quantity
                    order.charges = charges.total_charges
                    order.status = OrderStatus.COMPLETED

                    try:
                        if order.order_type == OrderType.BUY:
                            self._execute_buy(sess, user, order, charges)
                        else:
                            self._execute_sell(sess, user, order, charges)

                        # OCO (One-Cancels-Other):
                        # If this was a bracket leg with parent_order_id, cancel sibling pending leg!
                        if order.parent_order_id:
                            siblings = sess.exec(
                                select(Order).where(
                                    Order.parent_order_id == order.parent_order_id,
                                    Order.id != order.id,
                                    Order.status == OrderStatus.PENDING
                                )
                            ).all()
                            for sib in siblings:
                                sib.status = OrderStatus.CANCELLED
                                sess.add(sib)

                        sess.add(order)
                        sess.commit()
                        sess.refresh(order)
                        executed_orders.append(order)
                    except Exception as e:
                        sess.rollback()

            return executed_orders
        finally:
            if owns_session and not self._session:
                sess.close()

    def get_portfolio_summary(
        self,
        user_id: int,
        live_prices: Optional[Dict[str, float]] = None,
        session: Optional[Session] = None
    ) -> Dict:
        """
        Returns full portfolio snapshot with Mark-to-Market (MTM) calculations.
        """
        live_prices = live_prices or {}
        owns_session = session is None
        sess = session or self._get_session()
        try:
            user = sess.exec(select(User).where(User.id == user_id)).first()
            if not user:
                raise OrderExecutionError(f"User with ID {user_id} not found.")

            positions = sess.exec(
                select(Position).where(Position.user_id == user_id, Position.quantity > 0)
            ).all()

            invested_value = 0.0
            current_value = 0.0
            positions_data = []

            for p in positions:
                ltp = live_prices.get(p.symbol, p.avg_price)
                pos_invested = round(p.quantity * p.avg_price, 2)
                pos_current = round(p.quantity * ltp, 2)
                pos_unrealized_pnl = round(pos_current - pos_invested, 2)
                pnl_pct = round((pos_unrealized_pnl / pos_invested) * 100, 2) if pos_invested > 0 else 0.0

                invested_value += pos_invested
                current_value += pos_current

                positions_data.append({
                    "id": p.id,
                    "symbol": p.symbol,
                    "product_type": p.product_type.value,
                    "quantity": p.quantity,
                    "avg_price": p.avg_price,
                    "ltp": ltp,
                    "invested_value": pos_invested,
                    "current_value": pos_current,
                    "unrealized_pnl": pos_unrealized_pnl,
                    "pnl_percentage": pnl_pct,
                    "realized_pnl": p.realized_pnl
                })

            unrealized_pnl = round(current_value - invested_value, 2)
            total_portfolio_value = round(user.balance + current_value, 2)
            total_pnl = round(user.realized_pnl + unrealized_pnl, 2)

            return {
                "user_id": user.id,
                "username": user.username,
                "cash_balance": user.balance,
                "invested_value": round(invested_value, 2),
                "current_value": round(current_value, 2),
                "total_portfolio_value": total_portfolio_value,
                "unrealized_pnl": unrealized_pnl,
                "realized_pnl": user.realized_pnl,
                "total_pnl": total_pnl,
                "total_charges_paid": user.total_charges_paid,
                "open_positions_count": len(positions_data),
                "positions": positions_data
            }
        finally:
            if owns_session and not self._session:
                sess.close()

    def reset_account(self, user_id: int, initial_balance: float = 1000000.0, session: Optional[Session] = None):
        """
        Resets user portfolio back to clean state with initial virtual cash.
        """
        owns_session = session is None
        sess = session or self._get_session()
        try:
            user = sess.exec(select(User).where(User.id == user_id)).first()
            if not user:
                return

            # Trade history and journal entries are kept forever (lifetime record).
            # Only open state is cleared: pending orders are cancelled and positions closed out.
            for order in sess.exec(select(Order).where(Order.user_id == user_id, Order.status == OrderStatus.PENDING)).all():
                order.status = OrderStatus.CANCELLED
                order.rejection_reason = "Cancelled by account reset"
                sess.add(order)
            for pos in sess.exec(select(Position).where(Position.user_id == user_id)).all():
                sess.delete(pos)
            user.account_cycle = (user.account_cycle or 1) + 1

            user.balance = initial_balance
            user.realized_pnl = 0.0
            user.total_charges_paid = 0.0
            sess.add(user)
            sess.commit()
        finally:
            if owns_session and not self._session:
                sess.close()
