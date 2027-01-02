"""
Strategy alerts - TradingView-style: a strategy script watches a symbol/timeframe and fires BUY / SELL alerts.

Accuracy guarantees
  * Same code path as the backtester: compute_signals -> build_intents -> signal_events (verified trade-for-trade
    against simulate()), so an alert fires on exactly the bar the backtest would trade.
  * Closed bars only: the still-forming candle is dropped, so signals never repaint.
  * No stale trading: if the server was asleep and missed bars, old signals are logged as "missed" but never
    auto-traded; only signals from the latest closed bar(s) notify and trade.

Actions per alert: notify (in-app toast + browser notification), optional automatic PAPER order (long side,
with the alert's stop-loss / target as bracket legs) and an optional webhook (JSON POST to the user's URL - the
TradingView-style bridge users can connect to their own broker tooling).
"""
import ipaddress
import json
import logging
import socket
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import pandas as pd
from sqlmodel import Session, select

import market_clock

logger = logging.getLogger("stockgpt.alerts")
IST = timezone(timedelta(hours=5, minutes=30))

ALERT_INTERVALS = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "1d": 86400}
DATA_PERIOD = {"1m": "7d", "5m": "60d", "15m": "60d", "30m": "60d", "1h": "730d", "1d": "5y"}
MAX_BARS = 600
MAX_ACTIVE_ALERTS = 25
LOOP_SECONDS = 15


# ------------------------------------------------------------------ data

def _session_close(ts: float) -> float:
    d = datetime.fromtimestamp(ts, tz=IST)
    return d.replace(hour=15, minute=30, second=0, microsecond=0).timestamp()


def closed_frame(symbol: str, interval: str, now: Optional[float] = None) -> pd.DataFrame:
    """Recent CLOSED candles as a DataFrame (IST DatetimeIndex). The forming candle is dropped."""
    from market_data import market_data
    now = now or time.time()
    candles = market_data.get_historical_candles(symbol, interval=interval, period=DATA_PERIOD[interval])
    if getattr(market_data, "_last_candles_synthetic", False) or not candles:
        raise ValueError(f"No live {interval} data for {symbol} right now.")
    step = ALERT_INTERVALS[interval]
    out = []
    for c in candles:
        t = c["time"]
        if interval == "1d":
            closes = datetime.fromtimestamp(t, tz=IST).replace(hour=15, minute=35, second=0, microsecond=0).timestamp()
        else:
            closes = min(t + step, _session_close(t))  # the last bar of a session ends at 15:30
        if closes <= now - 2:
            out.append(c)
    out = out[-MAX_BARS:]
    if len(out) < 30:
        raise ValueError(f"Only {len(out)} closed {interval} bars available for {symbol} - need at least 30.")
    df = pd.DataFrame(out)
    df.index = pd.to_datetime(df["time"], unit="s", utc=True).dt.tz_convert(IST)
    return df[["open", "high", "low", "close", "volume"]].astype(float)


def _cfg(alert) -> Any:
    from strategy.engine import BacktestSettings
    try:
        d = json.loads(alert.settings_json or "{}")
    except ValueError:
        d = {}
    return BacktestSettings.from_dict(d)


def evaluate_config(cfg_alert, df: pd.DataFrame) -> Tuple[List[Dict[str, Any]], int, str]:
    """Runs the strategy on closed bars; returns (events, position_after_last_bar, label)."""
    from strategy.engine import build_intents, signal_events
    from strategy.service import compute_signals
    cfg = _cfg(cfg_alert)
    signals, label, *_ = compute_signals(df, cfg_alert.mode, cfg_alert.preset, cfg_alert.entry_rule, cfg_alert.exit_rule,
                                         cfg_alert.short_entry_rule, cfg_alert.short_exit_rule, cfg_alert.code, cfg)
    want = build_intents(df, signals, cfg.direction)
    events, pos = signal_events(df, want, cfg)
    return events, pos, label


def preview(cfg_alert, limit: int = 60) -> Dict[str, Any]:
    """What the alert would have fired recently (also used for chart markers and the 'Test' button)."""
    df = closed_frame(cfg_alert.symbol, cfg_alert.interval)
    events, pos, label = evaluate_config(cfg_alert, df)
    last_ts = int(df.index[-1].timestamp())
    tfmt = "%d %b %Y" if cfg_alert.interval == "1d" else "%d %b %Y %H:%M"
    sigs = [{"time": int(e["bar_time"].timestamp()), "action": e["action"], "price": e["price"], "reason": e["reason"],
             "time_ist": e["bar_time"].strftime(tfmt)} for e in events][-limit:]
    return {"strategy": label, "symbol": cfg_alert.symbol, "interval": cfg_alert.interval, "bars": len(df),
            "last_closed_bar": df.index[-1].strftime("%d %b %Y %H:%M"), "position": pos,
            "fires_on_last_bar": [s for s in sigs if s["time"] == last_ts], "signals": sigs}


# ------------------------------------------------------------------ actions

def _webhook_allowed(url: str) -> Optional[str]:
    """Blocks internal/private targets (SSRF) - only public http(s) on ports 80/443."""
    try:
        p = urlparse(url)
        if p.scheme not in ("http", "https") or not p.hostname:
            return "Webhook URL must start with http:// or https://"
        if p.port not in (None, 80, 443):
            return "Webhook port must be 80 or 443"
        for info in socket.getaddrinfo(p.hostname, None):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
                return "Webhook URL points to a private or internal address"
    except Exception as e:
        return f"Webhook URL is not reachable: {e}"
    return None


def _send_webhook(url: str, payload: Dict[str, Any]) -> str:
    import requests
    err = _webhook_allowed(url)
    if err:
        return f"blocked: {err}"
    try:
        r = requests.post(url, json=payload, timeout=5, allow_redirects=False,
                          headers={"User-Agent": "StockGPT-Alerts/1.0", "Content-Type": "application/json"})
        return f"sent ({r.status_code})"
    except Exception as e:
        return f"failed: {str(e)[:120]}"


def _paper_trade(session: Session, alert, ev: Dict[str, Any]) -> Tuple[Optional[int], str]:
    from engine import OrderExecutionError, PaperTradingEngine
    from indices import is_index
    from market_data import market_data
    from models import Order, OrderCategory, OrderProduct, OrderStatus, OrderType, Position
    if is_index(alert.symbol):
        return None, "skipped: indices can't be traded"
    action = ev["action"]
    if action in ("SELL_SHORT", "BUY_TO_COVER"):
        return None, "skipped: auto paper trades are long-only (short signals notify only)"
    q = market_data.get_live_quote(alert.symbol)
    if q.get("price_unavailable"):
        return None, "skipped: live price unavailable"
    ltp = float(q["ltp"])
    product = OrderProduct.MIS if alert.product_type == "MIS" else OrderProduct.CNC
    eng = PaperTradingEngine()
    try:
        if action == "BUY":
            if session.exec(select(Position).where(Position.user_id == alert.user_id, Position.symbol == alert.symbol,
                                                   Position.quantity > 0)).first():
                return None, "skipped: already holding this symbol"
            cfg = _cfg(alert)
            sl = round(ltp * (1 - cfg.stop_loss_pct / 100), 2) if cfg.stop_loss_pct else None
            tp = round(ltp * (1 + cfg.take_profit_pct / 100), 2) if cfg.take_profit_pct else None
            order = eng.place_order(user_id=alert.user_id, symbol=alert.symbol, quantity=max(1, alert.quantity),
                                    order_type=OrderType.BUY, price=ltp, product_type=product,
                                    category=OrderCategory.MARKET, trigger_price=sl, target_price=tp, session=session, ltp=ltp)
            return order.id, f"placed: BUY {max(1, alert.quantity)} @ ₹{ltp:,.2f}" + (f", SL ₹{sl:,.2f}" if sl else "") + (f", target ₹{tp:,.2f}" if tp else "")
        # SELL = exit the long position the strategy opened
        pos = session.exec(select(Position).where(Position.user_id == alert.user_id, Position.symbol == alert.symbol,
                                                  Position.quantity > 0)).first()
        if not pos:
            return None, "skipped: no open position to exit (a stop/target may have closed it already)"
        for o in session.exec(select(Order).where(Order.user_id == alert.user_id, Order.symbol == alert.symbol,
                                                  Order.status == OrderStatus.PENDING, Order.parent_order_id.is_not(None))).all():
            o.status = OrderStatus.CANCELLED
            o.rejection_reason = "Cancelled: strategy alert exited the position"
            session.add(o)
        session.commit()
        order = eng.place_order(user_id=alert.user_id, symbol=alert.symbol, quantity=pos.quantity, order_type=OrderType.SELL,
                                price=ltp, product_type=pos.product_type, category=OrderCategory.MARKET, session=session, ltp=ltp)
        return order.id, f"placed: SELL {pos.quantity} @ ₹{ltp:,.2f}"
    except OrderExecutionError as e:
        return None, f"failed: {e}"


def _fire(session: Session, alert, ev: Dict[str, Any], label: str, stale: bool) -> None:
    from models import AlertEvent
    from indices import is_index
    t = ev["bar_time"]
    unit = "" if is_index(alert.symbol) else "₹"
    verb = {"BUY": "BUY", "SELL": "SELL", "SELL_SHORT": "SELL SHORT", "BUY_TO_COVER": "BUY TO COVER"}[ev["action"]]
    if alert.interval == "1d":
        when = f"daily bar of {t.strftime('%d %b')}"
    else:
        close_ts = min(t.timestamp() + ALERT_INTERVALS[alert.interval], _session_close(t.timestamp()))
        when = f"{alert.interval} bar {t.strftime('%H:%M')}-{datetime.fromtimestamp(close_ts, tz=IST).strftime('%H:%M')} IST, {t.strftime('%d %b')}"
    msg = f"{alert.name}: {verb} {alert.symbol} @ {unit}{ev['price']:,.2f} - {ev['reason']} ({when})"
    order_id, order_status, hook = None, "", ""
    if stale:
        msg = "[missed while server was asleep] " + msg
        order_status = "skipped: signal is old (server was asleep) - not traded"
    else:
        if alert.action == "paper":
            order_id, order_status = _paper_trade(session, alert, ev)
        if alert.webhook_url:
            hook = _send_webhook(alert.webhook_url, {
                "alert": alert.name, "alert_id": alert.id, "symbol": alert.symbol, "exchange": "NSE",
                "action": ev["action"], "price": ev["price"], "reason": ev["reason"], "interval": alert.interval,
                "bar_time": t.isoformat(), "strategy": label, "quantity": alert.quantity, "secret": alert.webhook_secret or None,
            })
    session.add(AlertEvent(alert_id=alert.id, user_id=alert.user_id, symbol=alert.symbol, interval=alert.interval,
                           action=ev["action"], price=ev["price"], reason=ev["reason"], bar_time=int(t.timestamp()),
                           message=msg, order_id=order_id, order_status=order_status, webhook_status=hook, read=stale))
    alert.trigger_count = (alert.trigger_count or 0) + (0 if stale else 1)
    if not stale:
        try:
            import notify
            notify.notify_user(alert.user_id, ("📈 " if ev["action"] in ("BUY", "BUY_TO_COVER") else "📉 ") + msg
                               + (" | Paper order: " + order_status if order_status else ""))
        except Exception:
            pass


def run_alert(session: Session, alert, now: Optional[float] = None) -> int:
    """Evaluates one alert if a new bar has closed. Returns the number of events fired."""
    now = now or time.time()
    df = closed_frame(alert.symbol, alert.interval, now)
    last_ts = int(df.index[-1].timestamp())
    alert.last_checked_at = datetime.now(timezone.utc)
    if last_ts <= (alert.last_bar_ts or 0):
        return 0  # no new closed bar yet: nothing to compute
    events, pos, label = evaluate_config(alert, df)
    fired = 0
    if alert.last_bar_ts:  # first run only arms the alert - history is never fired
        step = ALERT_INTERVALS[alert.interval]
        fresh_after = last_ts - (step if alert.interval != "1d" else 0)
        for ev in events:
            ts = int(ev["bar_time"].timestamp())
            if ts > alert.last_bar_ts:
                _fire(session, alert, ev, label, stale=ts < fresh_after)
                fired += 1
    alert.last_bar_ts = last_ts
    alert.position = pos
    alert.last_error = ""
    session.add(alert)
    session.commit()
    return fired


# ------------------------------------------------------------------ background runner

def _should_check(alert, now: float) -> bool:
    from market_data import market_data
    if alert.interval == "1d":
        d = datetime.fromtimestamp(now, tz=IST)
        return market_clock.is_trading_day(d) and d.hour * 60 + d.minute >= 15 * 60 + 35
    if market_data.is_market_open():
        return True
    # a few minutes after the close so the final bar of the session is evaluated
    d = datetime.fromtimestamp(now, tz=IST)
    return market_clock.is_trading_day(d) and 15 * 60 + 30 <= d.hour * 60 + d.minute <= 15 * 60 + 45


def _in_alert_window(now: float) -> bool:
    """Alerts can only fire on a trading day between the open and shortly after the close (1d alerts at 15:35).
    Outside that window the loop skips the database entirely, so a serverless Postgres (Neon) can scale to zero
    instead of being woken every 15 seconds all night."""
    d = datetime.fromtimestamp(now, tz=IST)
    return market_clock.is_trading_day(d) and 9 * 60 + 10 <= d.hour * 60 + d.minute <= 16 * 60


class AlertRunner:
    def __init__(self):
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self.last_cycle: Optional[str] = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="strategy-alerts", daemon=True)
        self._thread.start()
        logger.info("Strategy alert runner started")

    def stop(self):
        self._stop.set()

    def _loop(self):
        from models import StrategyAlert, engine
        while not self._stop.wait(LOOP_SECONDS):
            now = time.time()
            if not _in_alert_window(now):
                continue
            if not _any_active_alert():               # from memory until strategy_alert is written
                continue
            try:
                with Session(engine) as s:
                    alerts = s.exec(select(StrategyAlert).where(StrategyAlert.active == True)).all()  # noqa: E712
                    for a in alerts:
                        if not _should_check(a, now):
                            continue
                        try:
                            run_alert(s, a, now)
                        except Exception as e:
                            s.rollback()
                            a.last_error = str(e)[:300]
                            a.last_checked_at = datetime.now(timezone.utc)
                            s.add(a)
                            s.commit()
                self.last_cycle = datetime.now(IST).strftime("%H:%M:%S")
            except Exception as e:
                logger.error("alert loop failed: %s", e)


def _any_active_alert() -> bool:
    import db_activity
    from models import StrategyAlert, engine

    def load():
        with Session(engine) as s:
            return s.exec(select(StrategyAlert.id).where(StrategyAlert.active == True).limit(1)).first() is not None  # noqa: E712
    return db_activity.cached(("any_active_strategy_alert",), [StrategyAlert], load)


alert_runner = AlertRunner()
