import math
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any
import pandas as pd
import numpy as np
import yfinance as yf
from taxes import calculate_indian_charges

class BacktestEngine:
    def __init__(self):
        pass

    def fetch_historical_data(self, symbol: str, interval: str = "1d", period: str = "1y") -> pd.DataFrame:
        clean_sym = symbol.upper().replace(".NS", "").strip()
        ticker = yf.Ticker(f"{clean_sym}.NS")
        df = ticker.history(period=period, interval=interval)
        if df.empty:
            # Fallback to 1d if intraday period was too long
            df = ticker.history(period="1y", interval="1d")
        if df.empty:
            raise ValueError(f"No historical price data found for {symbol}")
        df = df.dropna()
        return df

    def run_backtest(
        self,
        symbol: str,
        strategy_name: str = "EMA_CROSS",
        interval: str = "1d",
        period: str = "1y",
        initial_capital: float = 100000.0,
        params: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        params = params or {}
        df = self.fetch_historical_data(symbol, interval=interval, period=period)

        # 1. Compute Indicators
        df = self._compute_indicators(df, strategy_name, params)

        # 2. Generate Signals
        # 1 = BUY, -1 = SELL, 0 = HOLD
        df["signal"] = 0
        if strategy_name == "EMA_CROSS":
            fast = params.get("fast_period", 9)
            slow = params.get("slow_period", 21)
            df.loc[df[f"EMA_{fast}"] > df[f"EMA_{slow}"], "signal"] = 1
            df.loc[df[f"EMA_{fast}"] < df[f"EMA_{slow}"], "signal"] = -1
        elif strategy_name == "RSI":
            oversold = params.get("oversold", 30)
            overbought = params.get("overbought", 70)
            df.loc[df["RSI"] < oversold, "signal"] = 1
            df.loc[df["RSI"] > overbought, "signal"] = -1
        elif strategy_name == "BREAKOUT":
            lookback = params.get("lookback", 20)
            df.loc[df["Close"] > df["High"].shift(1).rolling(lookback).max(), "signal"] = 1
            df.loc[df["Close"] < df["Low"].shift(1).rolling(lookback).min(), "signal"] = -1
        else:
            raise ValueError(f"Unknown strategy: {strategy_name}")

        # 3. Simulate Trades with Indian Charges
        cash = initial_capital
        holding_qty = 0
        entry_price = 0.0
        entry_time = None
        trades = []
        equity_curve = []
        peak_equity = initial_capital
        max_drawdown = 0.0

        for idx, row in df.iterrows():
            curr_price = float(row["Close"])
            t_str = idx.strftime("%Y-%m-%d %H:%M") if hasattr(idx, "strftime") else str(idx)

            sig = row["signal"]

            # Buy Signal (Enter long if flat)
            if sig == 1 and holding_qty == 0:
                # Use 95% of available cash to leave buffer for taxes
                alloc = cash * 0.95
                qty = int(alloc // curr_price)
                if qty > 0:
                    charges = calculate_indian_charges("BUY", qty, curr_price, product_type="CNC")
                    cash -= charges.net_amount
                    holding_qty = qty
                    entry_price = curr_price
                    entry_time = t_str

            # Sell Signal (Exit long if in position)
            elif sig == -1 and holding_qty > 0:
                charges = calculate_indian_charges("SELL", holding_qty, curr_price, product_type="CNC")
                cash += charges.net_amount
                gross_pnl = round((curr_price - entry_price) * holding_qty, 2)
                net_pnl = round(gross_pnl - charges.total_charges, 2)
                pnl_pct = round(((curr_price - entry_price) / entry_price) * 100, 2)

                trades.append({
                    "entry_time": entry_time,
                    "exit_time": t_str,
                    "symbol": symbol.upper(),
                    "quantity": holding_qty,
                    "entry_price": entry_price,
                    "exit_price": curr_price,
                    "gross_pnl": gross_pnl,
                    "net_pnl": net_pnl,
                    "pnl_percentage": pnl_pct,
                    "charges": charges.total_charges,
                    "result": "WIN" if net_pnl > 0 else "LOSS"
                })
                holding_qty = 0
                entry_price = 0.0
                entry_time = None

            # Mark to Market Equity
            curr_equity = cash + (holding_qty * curr_price)
            if curr_equity > peak_equity:
                peak_equity = curr_equity
            dd = round(((peak_equity - curr_equity) / peak_equity) * 100, 2) if peak_equity > 0 else 0.0
            if dd > max_drawdown:
                max_drawdown = dd

            equity_curve.append({
                "time": t_str,
                "equity": round(curr_equity, 2),
                "drawdown": dd
            })

        # Close any lingering open position at the final close bar for fair accounting
        if holding_qty > 0:
            final_price = float(df.iloc[-1]["Close"])
            t_str = df.index[-1].strftime("%Y-%m-%d %H:%M") if hasattr(df.index[-1], "strftime") else str(df.index[-1])
            charges = calculate_indian_charges("SELL", holding_qty, final_price, product_type="CNC")
            cash += charges.net_amount
            gross_pnl = round((final_price - entry_price) * holding_qty, 2)
            net_pnl = round(gross_pnl - charges.total_charges, 2)
            pnl_pct = round(((final_price - entry_price) / entry_price) * 100, 2)
            trades.append({
                "entry_time": entry_time,
                "exit_time": t_str,
                "symbol": symbol.upper(),
                "quantity": holding_qty,
                "entry_price": entry_price,
                "exit_price": final_price,
                "gross_pnl": gross_pnl,
                "net_pnl": net_pnl,
                "pnl_percentage": pnl_pct,
                "charges": charges.total_charges,
                "result": "WIN" if net_pnl > 0 else "LOSS"
            })
            holding_qty = 0

        # 4. Compute Performance Statistics
        final_capital = round(cash, 2)
        total_net_profit = round(final_capital - initial_capital, 2)
        total_return_pct = round((total_net_profit / initial_capital) * 100, 2)

        total_trades = len(trades)
        winning_trades = [t for t in trades if t["net_pnl"] > 0]
        losing_trades = [t for t in trades if t["net_pnl"] <= 0]
        win_rate = round((len(winning_trades) / total_trades) * 100, 2) if total_trades > 0 else 0.0

        gross_profits = sum(t["net_pnl"] for t in winning_trades)
        gross_losses = abs(sum(t["net_pnl"] for t in losing_trades))
        profit_factor = round(gross_profits / gross_losses, 2) if gross_losses > 0 else (99.0 if gross_profits > 0 else 0.0)

        # Sharpe ratio calculation on trade returns
        trade_returns = [t["pnl_percentage"] for t in trades]
        if len(trade_returns) > 1 and np.std(trade_returns) > 0:
            sharpe_ratio = round((np.mean(trade_returns) / np.std(trade_returns)) * math.sqrt(252 / max(1, len(df)/252)), 2)
        else:
            sharpe_ratio = 0.0

        return {
            "symbol": symbol.upper(),
            "strategy": strategy_name,
            "interval": interval,
            "period": period,
            "initial_capital": initial_capital,
            "final_capital": final_capital,
            "total_net_profit": total_net_profit,
            "total_return_pct": total_return_pct,
            "max_drawdown_pct": max_drawdown,
            "total_trades": total_trades,
            "winning_trades": len(winning_trades),
            "losing_trades": len(losing_trades),
            "win_rate": win_rate,
            "profit_factor": profit_factor,
            "sharpe_ratio": sharpe_ratio,
            "equity_curve": equity_curve[-100:] if len(equity_curve) > 100 else equity_curve, # sampled for fast UI render
            "trades": trades
        }

    def _compute_indicators(self, df: pd.DataFrame, strategy: str, params: Dict[str, Any]) -> pd.DataFrame:
        df = df.copy()
        if strategy == "EMA_CROSS":
            fast = params.get("fast_period", 9)
            slow = params.get("slow_period", 21)
            df[f"EMA_{fast}"] = df["Close"].ewm(span=fast, adjust=False).mean()
            df[f"EMA_{slow}"] = df["Close"].ewm(span=slow, adjust=False).mean()
        elif strategy == "RSI":
            period = params.get("rsi_period", 14)
            delta = df["Close"].diff()
            gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
            loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
            rs = gain / (loss + 1e-9)
            df["RSI"] = 100 - (100 / (1 + rs))
        return df

backtester = BacktestEngine()
