import pytest
from fastapi.testclient import TestClient
from market_data import market_data
from main import app
from models import create_db_and_tables

create_db_and_tables()  # same migration step the app runs on startup
client = TestClient(app)

def test_market_status():
    status = market_data.is_market_open()
    assert isinstance(status, bool)
    
    res = client.get("/api/market/status")
    assert res.status_code == 200
    data = res.json()
    assert data["exchange"] == "NSE"
    assert "ist_time" in data
    assert data["is_open"] == status

def test_live_quote_format():
    quote = market_data.get_live_quote("RELIANCE")
    assert quote["symbol"] == "RELIANCE"
    assert quote["ltp"] > 0
    assert "open" in quote
    assert "high" in quote
    assert "low" in quote
    assert quote["high"] >= quote["low"]
    assert "change" in quote
    assert "change_percent" in quote
    assert "volume" in quote

def test_candles_format_for_tradingview():
    candles = market_data.get_historical_candles("TCS", interval="5m", period="1d")
    assert isinstance(candles, list)
    assert len(candles) > 0
    
    first = candles[0]
    # TradingView Lightweight Charts requires these exact keys
    assert "time" in first
    assert isinstance(first["time"], int)
    assert "open" in first
    assert "high" in first
    assert "low" in first
    assert "close" in first
    assert "volume" in first
    assert first["high"] >= first["low"]

def test_quote_endpoint():
    res = client.get("/api/market/quote/INFY")
    assert res.status_code == 200
    data = res.json()
    assert data["symbol"] == "INFY"
    assert data["ltp"] > 0

def test_candles_endpoint():
    res = client.get("/api/market/candles/HDFCBANK?interval=15m&period=5d")
    assert res.status_code == 200
    data = res.json()
    assert data["symbol"] == "HDFCBANK"
    assert data["interval"] == "15m"
    assert len(data["candles"]) > 0

def test_enriched_watchlist_endpoint():
    # Watchlists are private: unauthenticated access is rejected, a guest session gets its own
    assert client.get("/api/watchlist").status_code == 401
    token = client.post("/api/auth/guest", json={}).json()["user"]["token"]
    res = client.get("/api/watchlist", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    items = res.json()
    assert len(items) > 0
    item = items[0]
    assert "symbol" in item
    assert "ltp" in item
    assert item["ltp"] > 0
    assert "change_percent" in item

def test_websocket_stream():
    with client.websocket_connect("/ws/market-data") as websocket:
        # Upon connect, should receive initial TICK
        msg = websocket.receive_json()
        assert msg["type"] == "TICK"
        assert "symbol" in msg["data"]
        assert "ltp" in msg["data"]
