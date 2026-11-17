import asyncio
import json
import logging
from typing import Dict, Set, Any, Optional
from fastapi import WebSocket, WebSocketDisconnect
from market_data import market_data
from engine import PaperTradingEngine

logger = logging.getLogger("market_streamer")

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
        
        # Send initial quotes immediately upon connection (static snapshot)
        for sym in default_syms:
            quote = market_data.get_live_quote(sym, allow_simulation=False)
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
        new_syms = []
        for s in symbols:
            clean = market_data._normalize_symbol(str(s))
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
                clean = s.upper().strip()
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

                    # Never trigger stop-loss / target fills off placeholder prices
                    live_ltp_map = {sym: q["ltp"] for sym, q in latest_quotes.items()
                                    if "ltp" in q and not q.get("price_unavailable")}

                    # Non-blocking trigger checking in worker thread
                    executed_orders = await asyncio.to_thread(
                        self._engine.check_and_execute_pending_orders, live_ltp_map
                    )

                    # Broadcast to each client based on their subscriptions
                    dead_connections = []
                    for ws, client_syms in list(self.active_connections.items()):
                        for sym in client_syms:
                            if sym in latest_quotes:
                                try:
                                    await ws.send_json({
                                        "type": "TICK",
                                        "data": latest_quotes[sym]
                                    })
                                except Exception:
                                    dead_connections.append(ws)
                                    break

                        # If orders were triggered & filled (Target or SL), broadcast event to refresh portfolio
                        if executed_orders:
                            try:
                                await ws.send_json({
                                    "type": "ORDERS_TRIGGERED",
                                    "data": [o.id for o in executed_orders]
                                })
                            except Exception:
                                pass

                    for dead_ws in dead_connections:
                        self.disconnect(dead_ws)

                await asyncio.sleep(1.0)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in streamer loop: {e}")
                await asyncio.sleep(1.0)

stream_manager = MarketStreamManager()
