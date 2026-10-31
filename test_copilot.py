import requests
import json
import sys

# Set console encoding to UTF-8
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

def ask_copilot(symbol="RELIANCE", timeframe="15m", query="What is the trend, RSI status, and are there any patterns or key levels?"):
    print(f"\n=======================================================")
    print(f"🤖 Asking StockGPT AI Copilot: {symbol} ({timeframe})")
    print(f"❓ Query: \"{query}\"")
    print(f"=======================================================\n")
    print("⏳ Thinking and analyzing live chart confluence...")

    url = "http://127.0.0.1:8000/api/ai/copilot"
    payload = {
        "symbol": symbol,
        "timeframe": timeframe,
        "query": query
    }

    try:
        response = requests.post(url, json=payload, timeout=60)
        data = response.json()
        if response.status_code == 200 and data.get("status") == "SUCCESS":
            ai_data = data["data"]
            print("\n✅ AI RESPONSE RECEIVED:\n")
            print(ai_data["answer"])
            print("\n-------------------------------------------------------")
            print(f"📊 Trend Bias: {ai_data.get('trend_bias')}")
            print(f"🎯 Patterns Found: {len(ai_data.get('patterns', []))}")
            if ai_data.get("patterns"):
                for p in ai_data["patterns"]:
                    print(f"   • {p.get('name')}: {p.get('description')}")
            print("=======================================================\n")
        else:
            print("❌ Error from API:", data)
    except Exception as e:
        print(f"❌ Connection error: {e}")

if __name__ == "__main__":
    sym = sys.argv[1] if len(sys.argv) > 1 else "RELIANCE"
    tf = sys.argv[2] if len(sys.argv) > 2 else "15m"
    q = sys.argv[3] if len(sys.argv) > 3 else "What is the trend, RSI status, and are there any patterns or key levels?"
    ask_copilot(sym, tf, q)
