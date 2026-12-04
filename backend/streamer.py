import asyncio
import json
import logging
from typing import Dict, Set, Any, Optional
from fastapi import WebSocket, WebSocketDisconnect
from market_data import market_data
from engine import PaperTradingEngine

logger = logging.getLogger("market_streamer")
MAX_SUBSCRIPTIONS = 200   # per connection: a watchlist, open positions and the chart fit easily

class MarketStreamManager:
    def __init__(self):
        # Maps active WebSocket connection to its subscribed set of symbols
        self.active_connections: Dict[WebSocket, Set[str]] = {}
        self._broadcast_task: Optional[asyncio.Task] = None
        self._running = False
        self._engine = PaperTradingEngine()

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        # Default subscriptions to top bluechips
        default_syms = {"RELIANCE", "TCS", "HDFCBANK", "INFY"}
        self.active_connections[websocket] = set(default_syms)
        
        # Initial snapshot quotes, fetched in worker threads: a blocking Yahoo call here would freeze the whole
        # event loop (every other request and live feed) while this client connects
        quotes = await asyncio.gather(*[asyncio.to_thread(market_data.get_live_quote, sym, False) for sym in default_syms],
                                      return_exceptions=True)
        for quote in quotes:
            if isinstance(quote, dict):
                await websocket.send_json({"type": "TICK", "data": quote})

        # Send market status immediately upon connection
        is_open = market_data.is_market_open()
        await websocket.send_json({
            "type": "MARKET_STATUS",
            "data": {
                "is_open": is_open,
                "status": "OPEN" if is_open else "CLOSED",
                "message": "Market is open" if is_open else "Market is closed. Simulator inactive."
            }
        })

        if not self._running:
            self._running = True
            self._broadcast_task = asyncio.create_task(self._broadcast_loop())

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            del self.active_connections[websocket]
        if not self.active_connections:
            self._running = False
            if self._broadcast_task:
                self._broadcast_task.cancel()
                self._broadcast_task = None

    async def subscribe(self, websocket: WebSocket, symbols: list):
        """Adds symbols and immediately sends a snapshot quote for the new ones, so a freshly opened
        stock or index shows its real price even while the market is closed (no live ticks then)."""
        if websocket not in self.active_connections:
            return
        current = self.active_connections[websocket]
        if not isinstance(symbols, list):
            return
        new_syms = []
        for s in symbols[:MAX_SUBSCRIPTIONS]:
            if len(current) >= MAX_SUBSCRIPTIONS:   # each symbol is polled every second for every client
                break
            if not isinstance(s, str) or not s.strip() or len(s) > 40:
                continue
            clean = market_data._normalize_symbol(s)
            if clean and clean not in current:
                current.add(clean)
                new_syms.append(clean)
        if not new_syms:
            return
        quotes = await asyncio.gather(*[asyncio.to_thread(market_data.get_live_quote, sym, False) for sym in new_syms],
                                      return_exceptions=True)
        for q in quotes:
            if isinstance(q, dict):
                try:
                    await websocket.send_json({"type": "TICK", "data": q})
                except Exception:
                    break

    def unsubscribe(self, websocket: WebSocket, symbols: list):
        if websocket in self.active_connections:
            for s in symbols:
                clean = market_data._normalize_symbol(str(s))   # same normalisation as subscribe()
                self.active_connections[websocket].discard(clean)

    def get_all_active_symbols(self) -> Set[str]:
        all_symbols = set()
        for syms in self.active_connections.values():
            all_symbols.update(syms)
        return all_symbols

    async def _broadcast_loop(self):
        """
        Broadcasts live ticks to connected clients when market is open.
        When market is closed, the simulator is completely turned down and no moving ticks are broadcast.
        """
        last_status_sent = 0.0
        while self._running:
            try:
                now_ts = asyncio.get_event_loop().time()
                if not market_data.is_market_open():
                    # Market is closed: do not run simulator or broadcast moving ticks
                    if now_ts - last_status_sent >= 10.0:
                        dead_connections = []
                        for ws in list(self.active_connections.keys()):
                            try:
                                await ws.send_json({
                                    "type": "MARKET_STATUS",
                                    "data": {
                                        "is_open": False,
                                        "status": "CLOSED",
                                        "message": "Market is closed. Simulator inactive."
                                    }
                                })
                            except Exception:
                                dead_connections.append(ws)
                        for dead_ws in dead_connections:
                            self.disconnect(dead_ws)
                        last_status_sent = now_ts
                    await asyncio.sleep(2.0)
                    continue

                active_syms = list(self.get_all_active_symbols())
                if active_syms:
                    # Non-blocking parallel fetch of latest quotes using thread pool (no simulation drift)
                    fetch_tasks = [asyncio.to_thread(market_data.get_live_quote, sym, False) for sym in active_syms]
                    quotes_list = await asyncio.gather(*fetch_tasks, return_exceptions=True)

                    latest_quotes = {}
                    for sym, res in zip(active_syms, quotes_list):
                        if isinstance(res, dict):
                            latest_quotes[sym] = res

                    # Order matching now lives in broker.py (runs even with no browser open);
                    # here we only forward the ids it filled so open pages refresh their portfolio.
                    from broker import executed_queue
                    executed_ids = []
                    while executed_queue:
                        executed_ids.append(executed_queue.popleft())

                    # One batched TICKS message per client per second (instead of one message per symbol)
                    dead_connections = []
                    for ws, client_syms in list(self.active_connections.items()):
                        batch = [latest_quotes[sym] for sym in client_syms if sym in latest_quotes]
                        try:
                            if batch:
                                await ws.send_json({"type": "TICKS", "data": batch})
                            if executed_ids:
                                await ws.send_json({"type": "ORDERS_TRIGGERED", "data": executed_ids})
                        except Exception:
                            dead_connections.append(ws)

                    for dead_ws in dead_connections:
                        self.disconnect(dead_ws)

                await asyncio.sleep(1.0)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in streamer loop: {e}")
                await asyncio.sleep(1.0)

stream_manager = MarketStreamManager()
