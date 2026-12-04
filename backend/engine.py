"""
Paper-trading engine with broker-accurate rules (modelled on Zerodha / Kite):

Order types      MARKET, LIMIT, SL (stop-limit), SL-M (stop-market), GTT (good-till-triggered, 1 year), AMO
Varieties        REGULAR (DAY validity, expires at 15:30), AMO (queued while the market is closed, runs at 09:15),
                 GTT. A regular order placed while the market is closed is converted to an AMO automatically.
Limit orders     fill only when the market reaches the price, at that price or better (never instantly at a
                 non-marketable price).
MIS              no new intraday exposure after 15:20; open MIS positions are auto squared off from 15:20 at market
                 with the broker's ₹50 + GST square-off fee; pending MIS orders are cancelled.
Delivery         CNC buys show in Positions on day one and move to Holdings on T+1. Selling settled holdings adds
                 the DP (depository) charge once per scrip per day.
Margin           pending BUY orders block cash, so you can't over-commit funds with several open limit orders.
"""
from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, List, Optional, Tuple

from sqlmodel import Session, select

import math
import market_clock
from models import (
    User, Order, Position, Trade, WatchlistItem,
    OrderType, OrderProduct, OrderCategory, OrderStatus, engine, get_utc_now, lock_user
)
from taxes import AUTO_SQUAREOFF_FEE, calculate_indian_charges, TradeCharges


class OrderExecutionError(Exception):
    pass


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class PaperTradingEngine:
    def __init__(self, db_session: Optional[Session] = None):
        self._session = db_session

    def _get_session(self) -> Session:
        if self._session:
            return self._session
        return Session(engine, expire_on_commit=False)

    # ------------------------------------------------------------------ helpers

    def get_or_create_user(self, username: str = "trader", initial_balance: float = 1000000.0, session: Optional[Session] = None) -> User:
        owns_session = session is None
        sess = session or self._get_session()
        try:
            user = sess.exec(select(User).where(User.username == username)).first()
            if not user:
                user = User(username=username, balance=initial_balance, realized_pnl=0.0, total_charges_paid=0.0)
                sess.add(user)
                sess.commit()
                sess.refresh(user)
                for sym, name in [("RELIANCE", "Reliance Industries Ltd"), ("TCS", "Tata Consultancy Services Ltd"),
                                  ("HDFCBANK", "HDFC Bank Ltd"), ("INFY", "Infosys Ltd"), ("ICICIBANK", "ICICI Bank Ltd"),
                                  ("ITC", "ITC Limited"), ("BHARTIARTL", "Bharti Airtel Ltd"), ("SBIN", "State Bank of India")]:
                    sess.add(WatchlistItem(symbol=sym, name=name, exchange="NSE", user_id=user.id))
                sess.commit()
            return user
        finally:
            if owns_session and not self._session:
                sess.close()

    @staticmethod
    def blocked_margin(sess: Session, user_id: int) -> float:
        """Cash reserved by pending BUY orders (regular limit/SL and AMO) - like a broker blocking margin."""
        rows = sess.exec(select(Order).where(Order.user_id == user_id, Order.status == OrderStatus.PENDING,
                                             Order.order_type == OrderType.BUY, Order.parent_order_id.is_(None),
                                             Order.variety != "GTT")).all()
        equity = sum(o.quantity * (o.price or 0) * 1.0012 for o in rows)
        try:
            from fno import total_fno_margin
            options = total_fno_margin(sess, user_id)   # margin blocked by short option positions
        except Exception:
            options = 0.0
        return round(equity + options, 2)

    @staticmethod
    def today_cnc_bought(sess: Session, user_id: int, symbol: str) -> int:
        """Delivery shares bought today (T1 - they settle into holdings on the next trading day)."""
        start = market_clock.start_of_today_utc()
        rows = sess.exec(select(Trade).where(Trade.user_id == user_id, Trade.symbol == symbol,
                                             Trade.product_type == OrderProduct.CNC, Trade.timestamp >= start)).all()
        bought = sum(t.quantity for t in rows if t.order_type == OrderType.BUY)
        sold = sum(t.quantity for t in rows if t.order_type == OrderType.SELL)
        return max(0, bought - sold)  # a same-day buy+sell is an intraday reversal, not a holding

    def _held_qty(self, sess: Session, user_id: int, symbol: str) -> int:
        return sum(p.quantity for p in sess.exec(select(Position).where(Position.user_id == user_id,
                                                                        Position.symbol == symbol)).all())

    @staticmethod
    def pending_sell_qty(sess: Session, user_id: int, symbol: str) -> int:
        """Shares tied up in the user's own pending sell orders (bracket legs and GTTs excluded)."""
        return sum(o.quantity for o in sess.exec(select(Order).where(
            Order.user_id == user_id, Order.symbol == symbol, Order.status == OrderStatus.PENDING,
            Order.order_type == OrderType.SELL, Order.parent_order_id == None, Order.variety != "GTT")).all())  # noqa: E711

    # ------------------------------------------------------------------ placing orders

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
        session: Optional[Session] = None,
        ltp: Optional[float] = None,
        variety: str = "REGULAR",
        sl_market: bool = False,
        tag: str = "",
        force_open: bool = False,
    ) -> Order:
        """
        `price` = limit price (or the live price for market orders); `ltp` = current market price.
        Returns the Order (COMPLETED if it filled now, otherwise PENDING). Raises OrderExecutionError on rejection.
        """
        symbol = symbol.upper().strip()
        from indices import is_index
        if is_index(symbol):
            raise OrderExecutionError(f"{symbol} is an index and can't be traded directly.")
        if quantity <= 0:
            raise OrderExecutionError("Quantity must be greater than zero.")
        if price is None or not math.isfinite(price) or price <= 0:
            raise OrderExecutionError("Price must be greater than zero.")
        for label, value in (("Trigger", trigger_price), ("Target", target_price), ("Live", ltp)):
            if value is not None and (not math.isfinite(value) or value < 0):
                raise OrderExecutionError(f"{label} price must be a positive number.")
        ltp = float(ltp or price)
        variety = (variety or "REGULAR").upper()
        if variety not in ("REGULAR", "AMO", "GTT"):
            raise OrderExecutionError("Variety must be REGULAR, AMO or GTT.")

        owns_session = session is None
        sess = session or self._get_session()
        try:
            user = lock_user(sess, user_id)   # row lock: the broker thread may be filling this user's orders
            if not user:
                raise OrderExecutionError(f"User with ID {user_id} not found.")
            market_open = force_open or market_clock.is_market_open()
            auto_amo = False
            if variety == "REGULAR" and not market_open and parent_order_id is None:
                variety, auto_amo = "AMO", True

            # --- validation per order type
            if variety == "GTT":
                if product_type != OrderProduct.CNC:
                    raise OrderExecutionError("GTT orders are for delivery (CNC) only.")
                if not trigger_price or trigger_price <= 0:
                    raise OrderExecutionError("A GTT needs a trigger price.")
            if variety == "AMO" and category == OrderCategory.SL:
                raise OrderExecutionError("After-market orders can be MARKET or LIMIT.")
            if category == OrderCategory.SL and variety == "REGULAR":
                if not trigger_price or trigger_price <= 0:
                    raise OrderExecutionError("Stop-loss orders need a trigger price.")
                if order_type == OrderType.SELL and trigger_price >= ltp:
                    raise OrderExecutionError(f"Sell stop-loss trigger must be below the current price (₹{ltp:,.2f}).")
                if order_type == OrderType.BUY and trigger_price <= ltp:
                    raise OrderExecutionError(f"Buy stop-loss trigger must be above the current price (₹{ltp:,.2f}).")
                if not sl_market:
                    if order_type == OrderType.SELL and price > trigger_price:
                        raise OrderExecutionError("For a sell SL order the limit price must be at or below the trigger.")
                    if order_type == OrderType.BUY and price < trigger_price:
                        raise OrderExecutionError("For a buy SL order the limit price must be at or above the trigger.")
            if product_type == OrderProduct.MIS and variety == "REGULAR" and parent_order_id is None and not force_open:
                mis_held = sum(p.quantity for p in sess.exec(select(Position).where(
                    Position.user_id == user_id, Position.symbol == symbol, Position.product_type == OrderProduct.MIS)).all())
                increases = order_type == OrderType.BUY or quantity > mis_held
                if market_clock.after_mis_cutoff() and increases:
                    raise OrderExecutionError("Intraday (MIS) orders are blocked after 15:20 - the broker squares off "
                                              "MIS positions from 15:20. Use CNC (delivery) instead.")
            # Sells need shares (no short selling in this paper account) - checked up front for pending sells too
            if order_type == OrderType.SELL and parent_order_id is None:
                held = self._held_qty(sess, user_id, symbol)
                # Shares already promised to other pending sell orders aren't free (GTTs don't block holdings)
                reserved = 0 if variety == "GTT" else self.pending_sell_qty(sess, user_id, symbol)
                if reserved and held - reserved < quantity:
                    raise OrderExecutionError(f"Insufficient free holdings: you hold {held} shares of {symbol} and "
                                              f"{reserved} are already in pending sell orders, tried to sell {quantity}.")
                if held < quantity:
                    raise OrderExecutionError(f"Insufficient holdings: you hold {held} shares of {symbol}, "
                                              f"tried to sell {quantity}.")
            # Buys need free cash (pending buys block margin)
            if order_type == OrderType.BUY and parent_order_id is None and variety != "GTT":
                need = quantity * (price if category != OrderCategory.MARKET else ltp) * 1.0012
                free = user.balance - self.blocked_margin(sess, user_id)
                if need > free:
                    raise OrderExecutionError(f"Insufficient funds: need about ₹{need:,.2f}, available ₹{free:,.2f}"
                                              f" (₹{user.balance - free:,.2f} is blocked by pending orders).")

            order = Order(symbol=symbol, quantity=quantity, price=round(price, 2), trigger_price=trigger_price,
                          target_price=target_price, parent_order_id=parent_order_id, order_type=order_type,
                          product_type=product_type, category=category, status=OrderStatus.PENDING, user_id=user_id,
                          timestamp=get_utc_now(), variety=variety, sl_market=bool(sl_market), tag=tag,
                          validity="GTT" if variety == "GTT" else "DAY")
            if variety == "GTT":
                order.expires_at = get_utc_now() + timedelta(days=365)
                order.tag = tag or ("gtt-up" if trigger_price > ltp else "gtt-down")
                order.category = OrderCategory.LIMIT
            if auto_amo:
                order.rejection_reason = None
            sess.add(order)
            sess.flush()

            if variety == "REGULAR":
                if category == OrderCategory.MARKET:
                    self._fill(sess, user, order, ltp)
                elif category == OrderCategory.LIMIT and self._limit_marketable(order, ltp):
                    self._fill(sess, user, order, ltp)
            sess.commit()
            sess.refresh(order)
            return order
        except OrderExecutionError:
            sess.rollback()
            raise
        except Exception:
            sess.rollback()
            raise
        finally:
            if owns_session and not self._session:
                sess.close()

    @staticmethod
    def _limit_marketable(order: Order, ltp: float) -> bool:
        return (order.order_type == OrderType.BUY and ltp <= order.price) or \
               (order.order_type == OrderType.SELL and ltp >= order.price)

    # ------------------------------------------------------------------ filling

    def _fill(self, sess: Session, user: User, order: Order, exec_price: float, extra_fee: float = 0.0) -> None:
        """Executes an order at exec_price: charges, cash, position, trade record, bracket legs."""
        exec_price = round(float(exec_price), 2)
        include_dp = False
        if order.order_type == OrderType.SELL and order.product_type == OrderProduct.CNC:
            pos = sess.exec(select(Position).where(Position.user_id == user.id, Position.symbol == order.symbol,
                                                   Position.product_type == OrderProduct.CNC)).first()
            settled = (pos.quantity if pos else 0) - self.today_cnc_bought(sess, user.id, order.symbol)
            start = market_clock.start_of_today_utc()
            sold_today = sess.exec(select(Trade).where(Trade.user_id == user.id, Trade.symbol == order.symbol,
                                                       Trade.order_type == OrderType.SELL, Trade.dp_charges > 0,
                                                       Trade.timestamp >= start)).first()
            include_dp = settled > 0 and not sold_today   # once per scrip per day, only when holdings leave demat
        charges = calculate_indian_charges(action=order.order_type.value, quantity=order.quantity, price=exec_price,
                                           product_type=order.product_type.value, include_dp=include_dp)
        if extra_fee:
            charges.total_charges = round(charges.total_charges + extra_fee, 2)
            charges.net_amount = round(charges.net_amount - extra_fee if order.order_type == OrderType.SELL
                                       else charges.net_amount + extra_fee, 2)
        order.executed_price = exec_price
        order.executed_quantity = order.quantity
        order.charges = charges.total_charges
        if order.order_type == OrderType.BUY:
            self._execute_buy(sess, user, order, charges)
        else:
            self._execute_sell(sess, user, order, charges)
        order.status = OrderStatus.COMPLETED
        order.updated_at = get_utc_now()
        sess.add(order)

        # Bracket legs (stop-loss as SL-M + target as limit), OCO: one filling cancels the other
        if order.order_type == OrderType.BUY and order.parent_order_id is None:
            legs = []
            if order.trigger_price and order.trigger_price > 0 and order.category != OrderCategory.SL:
                legs.append(Order(symbol=order.symbol, quantity=order.quantity, price=order.trigger_price,
                                  trigger_price=order.trigger_price, parent_order_id=order.id, order_type=OrderType.SELL,
                                  product_type=order.product_type, category=OrderCategory.SL, sl_market=True,
                                  status=OrderStatus.PENDING, user_id=user.id, timestamp=get_utc_now(),
                                  variety="GTT" if order.product_type == OrderProduct.CNC else "REGULAR",
                                  validity="GTT" if order.product_type == OrderProduct.CNC else "DAY", tag="bracket-sl"))
            if order.target_price and order.target_price > 0:
                legs.append(Order(symbol=order.symbol, quantity=order.quantity, price=order.target_price,
                                  trigger_price=None, parent_order_id=order.id, order_type=OrderType.SELL,
                                  product_type=order.product_type, category=OrderCategory.LIMIT,
                                  status=OrderStatus.PENDING, user_id=user.id, timestamp=get_utc_now(),
                                  variety="GTT" if order.product_type == OrderProduct.CNC else "REGULAR",
                                  validity="GTT" if order.product_type == OrderProduct.CNC else "DAY", tag="bracket-target"))
            for leg in legs:
                if leg.variety == "GTT":
                    leg.expires_at = get_utc_now() + timedelta(days=365)
                sess.add(leg)

    def _execute_buy(self, sess: Session, user: User, order: Order, charges: TradeCharges):
        required_funds = charges.net_amount
        if user.balance < required_funds:
            raise OrderExecutionError(f"Insufficient funds: required ₹{required_funds:,.2f}, available ₹{user.balance:,.2f}")
        user.balance = round(user.balance - required_funds, 2)
        user.total_charges_paid = round(user.total_charges_paid + charges.total_charges, 2)
        sess.add(user)
        position = sess.exec(select(Position).where(Position.user_id == user.id, Position.symbol == order.symbol,
                                                    Position.product_type == order.product_type)).first()
        if not position:
            position = Position(symbol=order.symbol, product_type=order.product_type, quantity=order.quantity,
                                avg_price=order.executed_price, realized_pnl=0.0, user_id=user.id)
        elif position.quantity == 0:
            position.quantity = order.quantity
            position.avg_price = order.executed_price
        else:
            cost = position.quantity * position.avg_price + order.quantity * order.executed_price
            position.quantity += order.quantity
            position.avg_price = round(cost / position.quantity, 2)
        sess.add(position)
        sess.add(self._trade(user, order, charges, 0.0))

    def _execute_sell(self, sess: Session, user: User, order: Order, charges: TradeCharges):
        position = sess.exec(select(Position).where(Position.user_id == user.id, Position.symbol == order.symbol,
                                                    Position.product_type == order.product_type,
                                                    Position.quantity >= order.quantity)).first()
        if not position:
            alt = sess.exec(select(Position).where(Position.user_id == user.id, Position.symbol == order.symbol,
                                                   Position.quantity >= order.quantity)).first()
            if alt:
                position = alt
                order.product_type = alt.product_type
        if not position:
            held = self._held_qty(sess, user.id, order.symbol)
            raise OrderExecutionError(f"Insufficient holdings: attempted to sell {order.quantity}, "
                                      f"but you hold {held} shares of {order.symbol}.")
        gross_pnl = (order.executed_price - position.avg_price) * order.quantity
        trade_net_pnl = round(gross_pnl - charges.total_charges, 2)
        user.balance = round(user.balance + charges.net_amount, 2)
        user.realized_pnl = round(user.realized_pnl + trade_net_pnl, 2)
        user.total_charges_paid = round(user.total_charges_paid + charges.total_charges, 2)
        sess.add(user)
        position.quantity -= order.quantity
        position.realized_pnl = round(position.realized_pnl + trade_net_pnl, 2)
        sess.add(position)
        sess.add(self._trade(user, order, charges, trade_net_pnl))

    @staticmethod
    def _trade(user: User, order: Order, charges: TradeCharges, pnl: float) -> Trade:
        return Trade(account_cycle=user.account_cycle or 1, order_id=order.id, symbol=order.symbol,
                     order_type=order.order_type, product_type=order.product_type, quantity=order.quantity,
                     price=order.executed_price, turnover=charges.turnover, brokerage=charges.brokerage, stt=charges.stt,
                     exchange_charges=charges.exchange_charges, sebi_charges=charges.sebi_charges,
                     stamp_duty=charges.stamp_duty, gst=charges.gst, total_charges=charges.total_charges,
                     dp_charges=charges.dp_charges, realized_pnl=pnl, user_id=user.id)

    # ------------------------------------------------------------------ matching (runs in the broker thread)

    def _try_fill(self, sess: Session, order: Order, price: float, extra_fee: float = 0.0) -> bool:
        user = lock_user(sess, order.user_id)
        if not user:
            return False
        order_id = order.id
        try:
            self._fill(sess, user, order, price, extra_fee)
            if order.parent_order_id:   # OCO: cancel the sibling bracket leg
                for sib in sess.exec(select(Order).where(Order.parent_order_id == order.parent_order_id,
                                                         Order.user_id == order.user_id, Order.id != order.id,
                                                         Order.status == OrderStatus.PENDING)).all():
                    sib.status = OrderStatus.CANCELLED
                    sib.rejection_reason = "Cancelled: the other bracket leg executed (OCO)"
                    sess.add(sib)
            sess.commit()
            return True
        except OrderExecutionError as e:
            sess.rollback()                      # undo any partial fill bookkeeping
            order = sess.get(Order, order_id)
            order.status = OrderStatus.REJECTED
            order.rejection_reason = str(e)
            order.updated_at = get_utc_now()
            sess.add(order)
            sess.commit()
            return False

    def process_order(self, sess: Session, order: Order, ltp: float) -> bool:
        """Checks one pending REGULAR/GTT order against the live price. Returns True if it filled."""
        if order.status != OrderStatus.PENDING or order.variety == "AMO" or ltp is None:
            return False
        # GTT: wait for the trigger, then it becomes a regular DAY limit order
        if order.variety == "GTT" and (order.tag or "").startswith("gtt"):
            up = order.tag == "gtt-up"
            if (up and ltp >= order.trigger_price) or (not up and ltp <= order.trigger_price):
                order.variety, order.validity, order.tag = "REGULAR", "DAY", "gtt-triggered"
                order.updated_at = get_utc_now()
                sess.add(order)
                sess.commit()
            else:
                return False
        if order.category == OrderCategory.SL and not order.triggered:
            hit = (order.order_type == OrderType.SELL and ltp <= order.trigger_price) or \
                  (order.order_type == OrderType.BUY and ltp >= order.trigger_price)
            if not hit:
                return False
            if order.sl_market:
                return self._try_fill(sess, order, ltp)
            order.triggered = True
            order.category = OrderCategory.LIMIT
            order.updated_at = get_utc_now()
            sess.add(order)
            sess.commit()
        if order.category in (OrderCategory.LIMIT,) and self._limit_marketable(order, ltp):
            return self._try_fill(sess, order, ltp)
        return False

    def run_amo_at_open(self, sess: Session, quote_fn: Callable[[str], Dict]) -> List[Order]:
        """At the session open: AMO market orders fill at the opening price; AMO limits become DAY limit orders."""
        done = []
        open_utc = market_clock.today_open().astimezone(timezone.utc)
        for o in sess.exec(select(Order).where(Order.status == OrderStatus.PENDING, Order.variety == "AMO")).all():
            if _aware(o.timestamp) > open_utc:
                continue  # placed after today's open (e.g. after close) -> next session
            q = quote_fn(o.symbol) or {}
            if q.get("price_unavailable") or q.get("stale"):
                continue
            o.variety, o.validity, o.updated_at = "REGULAR", "DAY", get_utc_now()
            sess.add(o)
            sess.commit()
            if o.category == OrderCategory.MARKET:
                if self._try_fill(sess, o, float(q.get("open") or q["ltp"])):
                    done.append(o)
            elif self.process_order(sess, o, float(q["ltp"])):
                done.append(o)
        return done

    def square_off_mis(self, sess: Session, quote_fn: Callable[[str], Dict], stale_only: bool = False) -> List[Order]:
        """Broker auto square-off of intraday positions (15:20) incl. the ₹50+GST fee; cancels pending MIS orders."""
        done = []
        open_utc = market_clock.today_open().astimezone(timezone.utc)
        for p in sess.exec(select(Position).where(Position.product_type == OrderProduct.MIS, Position.quantity > 0)).all():
            if stale_only:
                last = sess.exec(select(Trade).where(Trade.user_id == p.user_id, Trade.symbol == p.symbol,
                                                     Trade.product_type == OrderProduct.MIS)
                                 .order_by(Trade.timestamp.desc())).first()
                if last and _aware(last.timestamp) >= open_utc:
                    continue  # opened today: only square off at the cut-off
            for o in sess.exec(select(Order).where(Order.user_id == p.user_id, Order.symbol == p.symbol,
                                                   Order.product_type == OrderProduct.MIS,
                                                   Order.status == OrderStatus.PENDING)).all():
                o.status = OrderStatus.CANCELLED
                o.rejection_reason = "Cancelled by MIS auto square-off"
                sess.add(o)
            sess.commit()
            q = quote_fn(p.symbol) or {}
            if q.get("price_unavailable") or q.get("stale"):
                continue
            o = Order(symbol=p.symbol, quantity=p.quantity, price=float(q["ltp"]), order_type=OrderType.SELL,
                      product_type=OrderProduct.MIS, category=OrderCategory.MARKET, status=OrderStatus.PENDING,
                      user_id=p.user_id, timestamp=get_utc_now(), tag="auto-square-off")
            sess.add(o)
            sess.flush()
            if self._try_fill(sess, o, float(q["ltp"]), extra_fee=AUTO_SQUAREOFF_FEE):
                done.append(o)
        return done

    def expire_day_orders(self, sess: Session) -> int:
        """End of day: unexecuted DAY orders are cancelled (AMO and GTT orders stay)."""
        n = 0
        close_utc = market_clock.session_bounds(market_clock.now_ist())[1].astimezone(timezone.utc)
        for o in sess.exec(select(Order).where(Order.status == OrderStatus.PENDING, Order.validity == "DAY",
                                               Order.variety == "REGULAR")).all():
            if _aware(o.timestamp) <= close_utc:
                o.status = OrderStatus.CANCELLED
                o.rejection_reason = "Expired: day orders are cancelled at market close"
                o.updated_at = get_utc_now()
                sess.add(o)
                n += 1
        now = get_utc_now()
        for o in sess.exec(select(Order).where(Order.status == OrderStatus.PENDING, Order.validity == "GTT")).all():
            if o.expires_at and _aware(o.expires_at) < now:
                o.status = OrderStatus.CANCELLED
                o.rejection_reason = "GTT expired after one year"
                sess.add(o)
                n += 1
        sess.commit()
        return n

    def check_and_execute_pending_orders(self, live_prices: Dict[str, float], session: Optional[Session] = None) -> List[Order]:
        """Back-compat wrapper: process every pending REGULAR/GTT order with the given prices."""
        owns_session = session is None
        sess = session or self._get_session()
        done = []
        try:
            for o in sess.exec(select(Order).where(Order.status == OrderStatus.PENDING, Order.variety != "AMO")).all():
                ltp = live_prices.get(o.symbol.upper())
                if ltp is not None and self.process_order(sess, o, ltp):
                    done.append(o)
            return done
        finally:
            if owns_session and not self._session:
                sess.close()

    # ------------------------------------------------------------------ portfolio

    def get_portfolio_summary(self, user_id: int, live_prices: Optional[Dict[str, float]] = None,
                              session: Optional[Session] = None, prev_closes: Optional[Dict[str, float]] = None) -> Dict:
        """Positions with MTM, holdings split (settled vs T1), blocked margin and available cash."""
        live_prices = live_prices or {}
        prev_closes = prev_closes or {}
        owns_session = session is None
        sess = session or self._get_session()
        try:
            user = sess.get(User, user_id)
            if not user:
                raise OrderExecutionError(f"User with ID {user_id} not found.")
            positions = sess.exec(select(Position).where(Position.user_id == user_id, Position.quantity > 0)).all()
            invested = current = day_pnl = 0.0
            rows = []
            for p in positions:
                ltp = live_prices.get(p.symbol, p.avg_price)
                inv, cur = round(p.quantity * p.avg_price, 2), round(p.quantity * ltp, 2)
                t1 = min(p.quantity, self.today_cnc_bought(sess, user_id, p.symbol)) if p.product_type == OrderProduct.CNC else 0
                pc = prev_closes.get(p.symbol)
                dchg = round((ltp - pc) * p.quantity, 2) if pc else None
                if dchg is not None:
                    day_pnl += dchg
                invested += inv
                current += cur
                rows.append({"id": p.id, "symbol": p.symbol, "product_type": p.product_type.value, "quantity": p.quantity,
                             "avg_price": p.avg_price, "ltp": ltp, "invested_value": inv, "current_value": cur,
                             "unrealized_pnl": round(cur - inv, 2),
                             "pnl_percentage": round((cur - inv) / inv * 100, 2) if inv > 0 else 0.0,
                             "realized_pnl": p.realized_pnl, "t1_quantity": t1,
                             "settled_quantity": p.quantity - t1 if p.product_type == OrderProduct.CNC else 0,
                             "is_holding": p.product_type == OrderProduct.CNC and p.quantity - t1 > 0,
                             "day_change": dchg, "prev_close": pc})
            blocked = self.blocked_margin(sess, user_id)
            unrealized = round(current - invested, 2)
            return {"user_id": user.id, "username": user.username, "cash_balance": user.balance,
                    "blocked_margin": blocked, "available_cash": round(user.balance - blocked, 2),
                    "invested_value": round(invested, 2), "current_value": round(current, 2),
                    "total_portfolio_value": round(user.balance + current, 2), "unrealized_pnl": unrealized,
                    "realized_pnl": user.realized_pnl, "total_pnl": round(user.realized_pnl + unrealized, 2),
                    "day_pnl": round(day_pnl, 2), "total_charges_paid": user.total_charges_paid,
                    "open_positions_count": len(rows), "positions": rows,
                    "market_open": market_clock.is_market_open(),
                    "mis_cutoff_passed": market_clock.after_mis_cutoff()}
        finally:
            if owns_session and not self._session:
                sess.close()

    def reset_account(self, user_id: int, initial_balance: float = 1000000.0, session: Optional[Session] = None):
        """Restores cash and closes positions; trades and journal entries are kept forever."""
        owns_session = session is None
        sess = session or self._get_session()
        try:
            user = sess.get(User, user_id)
            if not user:
                return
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
