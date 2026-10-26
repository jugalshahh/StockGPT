import pytest
from fastapi.testclient import TestClient
from backtester import backtester
from main import app

client = TestClient(app)

def test_backtest_ema_cross():
    res = backtester.run_backtest(
        symbol="RELIANCE",
        strategy_name="EMA_CROSS",
        interval="1d",
        period="6mo",
        initial_capital=100000.0,
        params={"fast_period": 9, "slow_period": 21}
    )
    assert res["symbol"] == "RELIANCE"
    assert res["strategy"] == "EMA_CROSS"
    assert "total_net_profit" in res
    assert "win_rate" in res
    assert "profit_factor" in res
    assert "equity_curve" in res
    assert len(res["equity_curve"]) > 0

    # Verify trades have Indian charges deducted
    if len(res["trades"]) > 0:
        first_trade = res["trades"][0]
        assert "charges" in first_trade
        assert first_trade["charges"] > 0
        assert "net_pnl" in first_trade
        assert "gross_pnl" in first_trade
        assert first_trade["net_pnl"] < first_trade["gross_pnl"]  # Net must be less than gross because of taxes

def test_backtest_rsi():
    res = backtester.run_backtest(
        symbol="TCS",
        strategy_name="RSI",
        interval="1d",
        period="6mo",
        initial_capital=100000.0,
        params={"rsi_period": 14, "oversold": 30, "overbought": 70}
    )
    assert res["symbol"] == "TCS"
    assert res["strategy"] == "RSI"
    assert res["initial_capital"] == 100000.0
    assert "max_drawdown_pct" in res

def test_backtest_api_endpoint():
    payload = {
        "symbol": "INFY",
        "strategy": "EMA_CROSS",
        "interval": "1d",
        "period": "3mo",
        "initial_capital": 50000.0,
        "params": {"fast_period": 9, "slow_period": 21}
    }
    response = client.post("/api/backtest/run", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "SUCCESS"
    assert data["data"]["symbol"] == "INFY"
    assert "total_return_pct" in data["data"]
