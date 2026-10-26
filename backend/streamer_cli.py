import asyncio
import json
import websockets
import sys
from market_data import market_data

async def run_live_ticker(symbols: list):
    print("=" * 65)
    print("      NSE LIVE MARKET DATA & TICK STREAMER PLAYGROUND")
    print("=" * 65)
    
    status = market_data.is_market_open()
    print(f"Market Status: {'[OPEN]' if status else '[CLOSED - Simulation Mode Active]'}")
    print(f"Subscribed Symbols: {', '.join(symbols)}")
    print("-" * 65)
    print(f"{'TIME':<10} {'SYMBOL':<12} {'LTP (Rs)':<12} {'CHANGE':<12} {'CHANGE %':<10} {'SIMULATED'}")
    print("-" * 65)

    uri = "ws://127.0.0.1:8000/ws/market-data"
    
    try:
        async with websockets.connect(uri) as ws:
            # Subscribe to the requested symbols
            await ws.send(json.dumps({"action": "SUBSCRIBE", "symbols": symbols}))

            count = 0
            while True:
                msg = await ws.recv()
                data = json.loads(msg)
                if data.get("type") == "TICK":
                    tick = data.get("data", {})
                    sym = tick.get("symbol", "")
                    if sym in symbols:
                        ltp = tick.get("ltp", 0.0)
                        chg = tick.get("change", 0.0)
                        pct = tick.get("change_percent", 0.0)
                        sim = "[Sim]" if tick.get("is_simulated") else "[Live]"
                        chg_str = f"+{chg:.2f}" if chg >= 0 else f"{chg:.2f}"
                        pct_str = f"+{pct:.2f}%" if pct >= 0 else f"{pct:.2f}%"
                        
                        import datetime
                        now_str = datetime.datetime.now().strftime("%H:%M:%S")
                        print(f"{now_str:<10} {sym:<12} Rs {ltp:<9.2f} {chg_str:<12} {pct_str:<10} {sim}")

                        count += 1
                        if len(sys.argv) > 1 and sys.argv[1] == "--demo" and count >= 8:
                            print("-" * 65)
                            print("[SUCCESS] Received 8 consecutive live ticks from WebSocket stream.")
                            break
    except ConnectionRefusedError:
        print("[!] Backend server is not running on port 8000.")
        print("    Start it with: .\\backend\\.venv\\Scripts\\uvicorn.exe main:app --reload")

def main():
    symbols = ["RELIANCE", "TCS", "INFY", "HDFCBANK"]
    try:
        asyncio.run(run_live_ticker(symbols))
    except KeyboardInterrupt:
        print("\nStream stopped by user.")

if __name__ == "__main__":
    main()
