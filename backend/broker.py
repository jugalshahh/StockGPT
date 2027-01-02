"""
Background broker: the exchange-side clock that a real broker runs, independent of any browser being open.

  * every ~3 s in market hours: match pending LIMIT / SL / SL-M / GTT orders and bracket legs against live prices
  * at the open: execute after-market orders (AMO market orders at the opening price)
  * from 15:20: auto square-off of intraday (MIS) positions with the broker fee
  * after 15:30: cancel unexecuted DAY orders; expire one-year GTTs
  * on wake-up after downtime: square off MIS positions left over from earlier sessions

Executed orders are queued for the WebSocket streamer so open browsers refresh instantly.
"""
import logging
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List

from sqlmodel import Session, select

import market_clock

logger = logging.getLogger("stockgpt.broker")
executed_queue: deque = deque(maxlen=500)      # order ids filled by the broker (read by streamer.py)
_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="broker-quotes")


def _quotes(symbols: List[str]) -> Dict[str, Dict]:
    from market_data import market_data
    wanted = set(symbols)
    try:   # one batched Yahoo request for every symbol with an open order (was one request per symbol)
        fut = _POOL.submit(market_data.get_live_quotes, list(wanted), False)
        got = fut.result(timeout=20)
    except Exception as e:
        logger.warning("Broker quote batch failed: %s", e)
        got = {}
    return {s: got.get(market_data._normalize_symbol(s)) or {"price_unavailable": True} for s in wanted}


def _done(order) -> None:
    """Order filled by the broker: refresh open browsers and tell the user on Telegram."""
    executed_queue.append(order.id)
    try:
        import notify
        side = getattr(order.order_type, "value", order.order_type)
        px = order.executed_price or order.price or 0
        why = {"bracket-sl": " (stop-loss)", "bracket-target": " (target)", "auto-square-off": " (auto square-off)"}.get(order.tag or "", "")
        notify.notify_user(order.user_id, f"✅ Executed{why}: {side} {order.quantity} {order.symbol} @ ₹{px:,.2f}", kind="order")
    except Exception as e:
        logger.debug("order notify failed: %s", e)


class BrokerRunner:
    def __init__(self):
        self._stop = threading.Event()
        self._thread = None
        self._amo_done_for = None
        self._eod_done_for = None
        self._sq_done_for = None
        self.last_cycle = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="broker", daemon=True)
        self._thread.start()
        logger.info("Broker runner started")

    def stop(self):
        self._stop.set()

    def cycle(self):
        """One pass of the broker clock (also called directly by tests)."""
        from engine import PaperTradingEngine
        from models import Order, OrderStatus, Position, engine as db
        eng = PaperTradingEngine()
        now = market_clock.now_ist()
        today = now.date()
        with Session(db, expire_on_commit=False) as s:
            quote_fn = lambda sym: _quotes([sym]).get(sym, {})

            # Leftover MIS positions from an earlier session (server was asleep at 15:20): square off now
            if self._sq_done_for != ("stale", today):
                for o in eng.square_off_mis(s, quote_fn, stale_only=True):
                    _done(o)
                self._sq_done_for = ("stale", today)

            if market_clock.is_market_open(now):
                if self._amo_done_for != today:
                    for o in eng.run_amo_at_open(s, quote_fn):
                        _done(o)
                    self._amo_done_for = today
                # "Any pending orders?" is answered from memory until the order table is written (db_activity):
                # with nothing to match, the 3-second clock never touches the database and it can sleep
                pending = s.exec(select(Order).where(Order.status == OrderStatus.PENDING, Order.variety != "AMO")).all() \
                    if _has_pending_orders() else []
                if pending:
                    quotes = _quotes([o.symbol for o in pending])
                    for o in pending:
                        q = quotes.get(o.symbol) or {}
                        if q.get("price_unavailable") or q.get("stale") or q.get("ltp") is None:   # never fill on old prices
                            continue
                        if eng.process_order(s, o, float(q["ltp"])):
                            _done(o)
                try:                                       # simple price alerts
                    import price_alerts
                    syms = _active_price_alert_symbols()
                    if syms:
                        price_alerts.evaluate(s, _quotes(syms))
                except Exception as e:
                    logger.error("price alerts failed: %s", e)
                if market_clock.after_mis_cutoff(now) and _has_open_mis():
                    for o in eng.square_off_mis(s, quote_fn):
                        _done(o)
            elif market_clock.is_trading_day(now) and now.time() > market_clock.CLOSE and self._eod_done_for != today:
                # last chance square-off (e.g. server was asleep 15:20-15:30), then end-of-day expiry
                for o in eng.square_off_mis(s, quote_fn):
                    _done(o)
                n = eng.expire_day_orders(s)
                try:
                    import fno
                    settled = fno.settle_expired(s)       # cash-settle options that expired today
                    if settled:
                        logger.info("Settled %s expired option positions", settled)
                except Exception as e:
                    logger.error("Option settlement failed: %s", e)
                if n:
                    logger.info("Expired %s day orders", n)
                self._eod_done_for = today
        self.last_cycle = now.strftime("%H:%M:%S")

    def _loop(self):
        while not self._stop.is_set():
            try:
                self.cycle()
            except Exception as e:
                logger.error("broker cycle failed: %s", e)
            self._stop.wait(3 if market_clock.is_market_open() else 30)


def _has_pending_orders() -> bool:
    import db_activity
    from models import Order, OrderStatus, engine as db

    def load():
        with Session(db) as s:
            return s.exec(select(Order.id).where(Order.status == OrderStatus.PENDING, Order.variety != "AMO")
                          .limit(1)).first() is not None
    return db_activity.cached(("broker_has_pending",), [Order], load)


def _active_price_alert_symbols():
    import db_activity
    import price_alerts
    from models import PriceAlert, engine as db

    def load():
        with Session(db) as s:
            return price_alerts.active_symbols(s)
    return db_activity.cached(("price_alert_symbols",), [PriceAlert], load)


def _has_open_mis() -> bool:
    import db_activity
    from models import OrderProduct, Position, engine as db

    def load():
        with Session(db) as s:
            return s.exec(select(Position.id).where(Position.product_type == OrderProduct.MIS, Position.quantity > 0)
                          .limit(1)).first() is not None
    return db_activity.cached(("broker_has_open_mis",), [Position], load)


broker_runner = BrokerRunner()
