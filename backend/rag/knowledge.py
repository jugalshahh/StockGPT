"""
Built-in knowledge base: how StockGPT works + core trading concepts.

Parts that mirror code (charge rates, Strategy Lab functions/presets, index list) are generated from the
code itself so the Copilot's help answers can never drift out of date.
"""
from typing import Dict, List

HELP_DOCS: List[Dict[str, str]] = [
    {"title": "What StockGPT is",
     "text": "StockGPT is a paper-trading platform for Indian markets (NSE). Every account starts with ₹10,00,000 of "
             "virtual cash. You can chart stocks and indices, place simulated orders with real Indian charges, keep a "
             "trading journal, backtest strategies in the Strategy Lab, read a live market-news screener and ask the AI "
             "Copilot about charts, news, your trades and how the app works. No real money is ever used."},
    {"title": "How to place a buy or sell order (order types SL-M, GTT, AMO, modify)",
     "text": "Pick a stock with the search box (top left) or the watchlist, then press BUY or SELL next to the timeframe "
             "buttons. In the order window choose quantity, product (CNC delivery or MIS intraday), variety and order type. "
             "MARKET fills at the live price; LIMIT fills only at your price or better; SL is a stop-loss LIMIT order "
             "(trigger price + limit price); SL-M is a stop-loss MARKET order (fills at market once the trigger is hit). "
             "Variety REGULAR is a normal day order; AMO (after-market order) can be placed when the market is closed and "
             "is sent at the next open (09:15) - a regular order placed outside market hours automatically becomes an "
             "AMO. GTT (good till triggered) waits up to one year for a trigger price, then places a limit order. "
             "Open orders can be modified (price, trigger, quantity) or cancelled from the Orders tab with Modify. You can "
             "attach a stop-loss and target to a buy (bracket style); when one leg fills the other is cancelled. Unfilled "
             "DAY orders are cancelled after 15:30. Orders are refused when no live price is available."},
    {"title": "CNC vs MIS product types",
     "text": "CNC (Cash and Carry) is delivery: you hold the shares overnight, zero brokerage, STT 0.1% on buy and sell. "
             "MIS (Margin Intraday Square-off) is intraday: brokerage 0.03% or ₹20 per order (lower of the two), STT "
             "0.025% on the sell side only. Use CNC for swing/positional trades and MIS for same-day trades."},
    {"title": "Indices can't be traded",
     "text": "Indices such as NIFTY 50, BANK NIFTY, FIN NIFTY, SENSEX and India VIX are view-only in StockGPT. You can "
             "search them, open their chart, add them to your watchlist, backtest strategies on them and ask the Copilot "
             "about them, but BUY/SELL is disabled because an index is a calculated number, not a share. To get index "
             "exposure, trade its constituent stocks. Indices have no traded volume, so VWAP and volume readings don't apply."},
    {"title": "Reset account and lifetime trade history",
     "text": "The Reset button (circular-arrow icon in the top bar, next to your cash balance) restores your virtual cash to ₹10,00,000, cancels pending orders and "
             "closes positions. Your trades and journal entries are never deleted: the Trade Book has a Lifetime / "
             "Since reset toggle so you can review every trade you ever took."},
    {"title": "Adding paper cash (top up virtual money)",
     "text": "Click the small green + next to CASH in the top bar to add paper cash: pick 1L, 5L, 10L, 25L or 50L or type "
             "any amount from ₹1,000 to ₹1 crore per top-up. Your trades, open positions, orders and journal are never "
             "touched. The top-up is added to your account capital as well, so it is never counted as profit; every "
             "deposit is logged and shown in the same window."},
    {"title": "Chart history and timeframes",
     "text": "Charts load the longest history available per timeframe: 1m shows 7 days from Yahoo plus every 1-minute "
             "candle StockGPT has stored since the chart was first opened (kept 180 days), 5m and 15m show 60 days plus "
             "stored history (kept 3 years), 1h about 2-3 years and 1D 5 years. History keeps growing each trading day."},
    {"title": "What the Copilot can look up",
     "text": "The Copilot can fetch: live price and technicals for any stock or index (whatever chart is open), the exact "
             "OHLC of a candle at a time (e.g. 'JPL 1 minute candle at 2:34 pm'), a time range or a day, top News "
             "Screener stories, the earnings calendar, market and sector moves, watchlist movers, your portfolio, a "
             "trade report for any period, a review of your last trade(s), backtests of preset strategies and a "
             "position-size calculator. Figures in AI answers are automatically fact-checked against this data."},
    {"title": "Strategy alerts (TradingView-style scripts and buy/sell alerts)",
     "text": "Build a strategy in Strategy Lab (a preset, your own rules like crossover(ema(close,9), ema(close,21)), or an "
             "uploaded Python generate_signals script), backtest it, then press Create alert. Pick the timeframe (1m, 5m, "
             "15m, 30m, 1h or 1d), choose Notify me or Notify + paper trade (places the order on your paper terminal, long "
             "side, with the strategy's stop-loss/target as bracket orders) and optionally a webhook URL that receives each "
             "alert as JSON (the TradingView-style bridge to your own broker tools - StockGPT never places real-money "
             "orders). Alerts use exactly the same engine as the backtester, evaluate only closed candles (no repainting) "
             "and never trade on old signals. Manage alerts and read the alert log from the bell icon in the top bar; use "
             "'Show signals on chart' to see BUY/SELL arrows on the chart. Up to 25 active alerts."},
    {"title": "Going from paper trading to live trading",
     "text": "Recommended path: backtest the strategy in Strategy Lab over several years and timeframes, then run it as an "
             "alert with Notify + paper trade for a few weeks and compare live results with the backtest (Trade report and "
             "Journal). Only then send alerts to your own broker bridge through the alert webhook, starting with small size. "
             "Intraday alerts run during market hours; on the free Render plan keep the site open or add an uptime monitor "
             "pinging /api/health so the server doesn't sleep."},
    {"title": "Trading journal",
     "text": "Every trade in the Trade Book has an Add/Edit journal button. Record the setup (e.g. Breakout, Pullback), "
             "your thesis (why you took it), emotion (Calm, Confident, FOMO, Fear, Greed, Revenge), a 1-5 execution "
             "rating, whether you followed your plan, mistakes, lessons, tags and notes. The Journal tab shows P&L by "
             "setup, by emotion and by plan discipline so you can see which habits make or lose money. Ask the Copilot "
             "things like 'what mistakes do I repeat?' and it will read your journal."},
    {"title": "Watchlist",
     "text": "The watchlist on the right streams live prices for stocks and indices. Add symbols with its search box, drag "
             "rows to reorder, click a row to open its chart. Symbols showing N/A have no live price (often delisted or "
             "renamed tickers)."},
    {"title": "News screener",
     "text": "The News Screener (top bar) aggregates about 17 sources in parallel - NSE announcements, RBI, the Fed, ECB, "
             "Economic Times, Business Standard, Mint, BusinessLine, commodities and macro feeds. Stories are tagged with "
             "sector, sentiment (bullish/bearish/neutral), impact and the companies they mention, and ranked by "
             "significance with a recency decay. Tabs cover Indian market intelligence, global macro, a live feed, "
             "stock-specific news search and upcoming earnings. It refreshes every 10 minutes."},
    {"title": "AI Copilot",
     "text": "The Copilot sits next to the chart (floating or docked below it). It reads the live chart (EMAs, RSI, VWAP, "
             "ATR, supports/resistances, higher-timeframe trend, recent candles) and a local knowledge base: recent news, "
             "company profiles, upcoming earnings, your trades, positions, orders, watchlist, journal and saved "
             "strategies, plus this help guide. Answers cite their sources. If the AI model is unavailable it still "
             "answers instantly from the same data. It gives technical analysis, not investment advice."},
    {"title": "Login, sessions and guest accounts",
     "text": "Sign up with a username (3-32 letters, digits, _ . -) and a password of at least 6 characters. Usernames are "
             "not case sensitive. You stay logged in for 30 days. Guest accounts need no password and expire after 48 "
             "hours of inactivity; converting a guest to a full account keeps its trades."},
    {"title": "Market hours and live prices",
     "text": "NSE trades Monday to Friday, 09:15 to 15:30 IST. Outside these hours the chart and prices freeze at the last "
             "close and the header shows MARKET CLOSED. Prices come from Yahoo Finance and can be delayed by a few minutes."},
    {"title": "Chart tools and indicators",
     "text": "The chart supports timeframes 1m, 5m, 15m, 1h, 2h, 4h and 1D, drawing tools (trend lines, Fibonacci) and "
             "indicators: EMA 9/21/50, VWAP (intraday only), RSI, Supertrend, Bollinger Bands and MACD in its own pane. "
             "Press the gear icon next to the indicator chips to edit periods (EMA lengths, RSI length, Supertrend ATR "
             "length and multiplier, Bollinger length and std-dev, MACD fast/slow/signal); settings are remembered. "
             "Calculations match TradingView (SMA-seeded EMA, Wilder/RMA ATR and RSI). The Copilot can highlight chart "
             "patterns it detects (double tops/bottoms) when you ask."},
    {"title": "Broker rules: MIS auto square-off, holdings vs positions, T+1 settlement",
     "text": "StockGPT follows Zerodha-style broker rules. Intraday (MIS) positions still open at 15:20 IST are squared "
             "off automatically at the market price with a ₹59 (₹50 + GST) auto square-off fee, and new MIS orders are "
             "blocked after 15:20. Delivery (CNC) shares bought today show under Positions with a T1 badge; on the next "
             "trading day (T+1) they settle and move to the Holdings tab. Selling delivery shares charges a ₹15.34 DP "
             "(depository) fee per scrip per day. Money for open buy orders is blocked, so available cash = cash minus "
             "blocked margin (including F&O margin). Short selling equity is not allowed; use options to express a "
             "bearish view. Weekends are modelled but an exchange holiday calendar is not."},
    {"title": "F&O options paper trading (option chain, Greeks, payoff)",
     "text": "Press F&O in the header. Pick NIFTY, BANKNIFTY, FINNIFTY or an F&O stock and an expiry (NSE expiries are "
             "Tuesdays; NIFTY has weekly expiries). The option chain shows bid/ask, IV, delta, gamma, theta (per day) and "
             "vega (per 1 IV point) for each strike, priced with Black-Scholes using India VIX (indices) or 30-day "
             "realised volatility (stocks) with a volatility smile - premiums are model prices, not an NSE feed. Buy or "
             "sell any strike, or use presets (straddle, strangle, bull call spread, iron condor) to build a basket; the "
             "payoff chart shows profit/loss at expiry and today, breakevens, max profit/loss and estimated margin. "
             "Selling options blocks SPAN-style margin (hedged spreads need much less). Orders fill at bid/ask with real "
             "option charges (₹20/order, 0.1% STT on sell premium). Expired contracts cash-settle at intrinsic value "
             "(0.125% STT on exercised ITM longs). F&O orders are accepted only in market hours."},
    {"title": "Fundamentals and stock screener",
     "text": "Press Screener in the header (or Tools > Screener on a phone). The Screener tab filters the Nifty 500 by "
             "market cap, P/E, forward P/E, P/B, PEG, EV/EBITDA, dividend yield, ROE, ROA, ROCE, net and operating margin, "
             "revenue and earnings growth, debt/equity, current ratio, beta, promoter and institutional holding and "
             "distance from the 52-week high, with presets such as Quality compounders and Value picks; click a column to "
             "sort. Click a stock for its Company page: key ratios, sales and profit CAGR, quarterly results, annual P&L, "
             "balance sheet, cash flow and shareholding (promoters, institutions, public). Data comes from Yahoo Finance "
             "(company filings) and refreshes daily; stocks missing a filtered value are excluded."},
    {"title": "Portfolio analytics: XIRR, time-weighted return, NIFTY comparison, sectors",
     "text": "Open the Analytics tab in the bottom panel. It shows account value, return on the capital you put in "
             "(top-ups are not counted as profit), XIRR (annualised money-weighted return; unreliable under 30 days), "
             "time-weighted return (your decisions, independent of when cash was added), NIFTY 50 over the same period "
             "and your outperformance, max drawdown, annualised volatility, beta vs NIFTY, a growth-of-100 chart against "
             "NIFTY and the sector split of current holdings with the largest holding and weighted P/E. Daily values use "
             "NSE closing prices; open options are marked to market for today only. A leaderboard ranks registered "
             "traders by return since their last reset (guests are not ranked)."},
    {"title": "Price alerts and notifications (Telegram, browser)",
     "text": "Press the bell-plus icon next to the price (or Alt+A) to create a price alert: crosses above, crosses below, "
             "at or above, at or below, or day change up/down by a percentage. Crossing alerts can fire every time. Alerts "
             "are checked on the server every few seconds during market hours, so they fire even with the app closed, and "
             "appear in the bell, as a toast with a sound and as a browser notification. In Alerts > Notifications you can "
             "enable browser notifications and connect Telegram (press Connect Telegram, then Start in the bot chat) to "
             "receive price alerts, strategy signals and order fills on your phone. Telegram needs the site owner to set "
             "TELEGRAM_BOT_TOKEN on the server."},
    {"title": "Bar replay (practice trading on past candles)",
     "text": "Press Replay next to the timeframe buttons. Drag the slider to choose a starting candle - everything after "
             "it is hidden - then press Start replay and play (1-20 bars per second) or step one bar at a time (Shift+Right "
             "arrow; Shift+Space to play/pause). Buy and sell in a separate ₹10 lakh practice account that never touches "
             "your paper portfolio: orders fill at the close of the newest bar with real Indian charges, intraday (MIS) "
             "allows 5x leverage and shorting and is auto squared off at 15:20 with the ₹59 fee, delivery (CNC) needs full "
             "cash. The bar shows position, realised and unrealised P&L, charges, win rate and max drawdown."},
    {"title": "Using StockGPT on a phone (installable app)",
     "text": "On a phone the layout switches to one screen at a time with a bottom bar: Chart, Watchlist, Portfolio and "
             "Tools (AI Copilot, F&O, Screener, Strategy Lab, Alerts, News, Analytics). Tapping a stock in the watchlist "
             "opens its chart. You can install StockGPT as an app: in Chrome on Android use the menu > Install app or Add "
             "to Home screen; on iPhone Safari use Share > Add to Home Screen. Laptops keep the full desktop layout."},
]

CONCEPT_DOCS: List[Dict[str, str]] = [
    {"title": "RSI (Relative Strength Index)",
     "text": "RSI(14) measures momentum on a 0-100 scale. Above 70 is overbought, below 30 oversold; 40-60 is neutral. "
             "Divergence (price makes a new high while RSI makes a lower high) warns that momentum is fading. In strong "
             "trends RSI can stay overbought/oversold for a long time, so use it with trend context."},
    {"title": "EMA and moving-average crossovers",
     "text": "An exponential moving average (EMA) weights recent prices more. A bullish stack is price > EMA9 > EMA21 > "
             "EMA50; bearish is the reverse. A fast EMA crossing above a slow EMA (e.g. 9 over 21) is a bullish crossover. "
             "The golden cross is SMA50 crossing above SMA200; the death cross is the opposite."},
    {"title": "VWAP (Volume Weighted Average Price)",
     "text": "VWAP is the average price weighted by volume since the session began. Intraday traders treat price above "
             "VWAP as buyers in control and below as sellers in control; institutions often benchmark fills against it. "
             "VWAP needs volume, so it does not exist for indices."},
    {"title": "ATR and stop-loss placement",
     "text": "ATR(14), the Average True Range, measures typical bar size. A common stop is beyond the swing low/high plus "
             "0.5-1x ATR so normal noise does not stop you out. Position size = risk per trade / (entry - stop)."},
    {"title": "Risk management and position sizing",
     "text": "Risk a fixed small fraction of capital per trade, commonly 0.5-2%. Decide the stop before entry, size the "
             "position from the stop distance, and only take trades with reward:risk of at least 1.5-2. A 40% win rate "
             "is profitable if winners are twice the size of losers."},
    {"title": "Support and resistance",
     "text": "Support is a price zone where buying has repeatedly stopped declines; resistance is where selling has capped "
             "rallies. Broken resistance often becomes support (and vice versa). Levels are zones, not exact prices."},
    {"title": "Win rate, profit factor and drawdown",
     "text": "Win rate is the share of profitable trades. Profit factor = gross profit / gross loss (above 1.5 is good). "
             "Max drawdown is the largest peak-to-trough fall in equity. Sharpe ratio is return per unit of volatility."},
    {"title": "Indian trading charges explained",
     "text": "STT is Securities Transaction Tax. Exchange transaction charges are 0.00297% of turnover on NSE. SEBI charges "
             "₹10 per crore. Stamp duty is 0.015% on delivery buys and 0.003% on intraday buys. GST is 18% on brokerage "
             "plus exchange and SEBI charges. StockGPT applies all of these to every simulated fill."},
    {"title": "What an index is (NIFTY 50, SENSEX, BANK NIFTY)",
     "text": "An index tracks a basket of stocks. NIFTY 50 is the 50 largest NSE companies by free-float market cap; SENSEX "
             "is 30 BSE blue chips; BANK NIFTY tracks the most liquid banking stocks; India VIX measures expected "
             "30-day volatility of NIFTY options (higher VIX = more fear). Indices are traded through futures, options or "
             "ETFs, not directly."},
    {"title": "Supertrend indicator",
     "text": "Supertrend plots a trailing line from ATR bands around the bar midpoint (default ATR length 10, multiplier 3). "
             "Price above a green line = uptrend; it flips red (downtrend) when price closes below the lower band. Traders "
             "use flips as entries/exits and the line as a trailing stop. It lags in sideways markets and whipsaws in chop."},
    {"title": "MACD (Moving Average Convergence Divergence)",
     "text": "MACD = EMA(12) - EMA(26); the signal line is a 9-period EMA of MACD; the histogram is MACD minus signal. "
             "MACD crossing above the signal (histogram turning positive) is bullish momentum, below is bearish; crosses "
             "of the zero line confirm trend changes. Divergence between price and MACD can warn of exhaustion."},
    {"title": "Bollinger Bands",
     "text": "Bollinger Bands are a 20-period SMA with bands 2 standard deviations above and below. Narrow bands (a squeeze) "
             "often precede big moves; touching the upper band in a strong trend is normal, not automatically a sell. "
             "Mean-reversion traders fade band touches in ranges; breakout traders buy closes outside a squeeze."},
    {"title": "Option Greeks (delta, gamma, theta, vega) and implied volatility",
     "text": "Delta: how much the option moves per ₹1 move in the underlying (calls 0 to 1, puts 0 to -1; ATM about 0.5). "
             "Gamma: how fast delta changes - highest ATM near expiry. Theta: premium lost per day from time decay (option "
             "sellers earn it). Vega: premium change per 1-point change in implied volatility. IV is the volatility the "
             "market prices in; India VIX is NIFTY's 30-day IV. Buying options needs a big, fast move; selling them "
             "profits from time decay but carries large risk, which is why brokers block margin."},
    {"title": "Fundamental ratios: P/E, P/B, ROE, ROCE, debt/equity, PEG",
     "text": "P/E = price / earnings per share (what you pay per ₹1 of profit; compare within a sector). P/B = price / "
             "book value per share (useful for banks). ROE = net profit / shareholders' equity; ROCE = EBIT / capital "
             "employed (total assets - current liabilities) - consistently above 15% suggests a quality business. "
             "Debt/equity below 0.5 is conservative (banks are judged differently). PEG = P/E divided by earnings growth; "
             "below 1 can mean growth is cheap. Promoter holding is the founders' stake; a falling promoter stake or high "
             "pledging is a red flag."},
    {"title": "Trading psychology: FOMO, revenge trading and overtrading",
     "text": "FOMO is entering late because price is running. Revenge trading is forcing a trade to win back a loss. "
             "Overtrading is taking low-quality setups out of boredom. Journaling emotion per trade and reviewing P&L by "
             "emotion is the most reliable way to catch these habits."},
]


def _strategy_lab_docs() -> List[Dict[str, str]]:
    docs = []
    try:
        from strategy.indicators import CATALOGUE
        from strategy.rules import PRESETS
        from strategy.sandbox import ALLOWED_IMPORTS
        fns = ", ".join(sig for _, sig in CATALOGUE.values())
        presets = "; ".join(f"{p['label']} (entry: {p['entry']})" for p in PRESETS.values())
        docs.append({"title": "Strategy Lab: writing rule strategies",
                     "text": "Open Strategy Lab from the top bar. In Rules mode type an entry rule and an exit rule using "
                             "price series open, high, low, close, volume and these functions: " + fns + ". Combine with "
                             "and / or / not and comparisons, e.g. crossover(ema(close,20), ema(close,50)) and "
                             "rsi(close,14) < 70. Signals fill at the next bar's open (no look-ahead)."})
        docs.append({"title": "Strategy Lab: preset strategies", "text": "Built-in presets: " + presets + "."})
        docs.append({"title": "Strategy Lab: uploading a Python strategy",
                     "text": "In Python mode write or upload a .py file defining generate_signals(df). df has columns "
                             "open, high, low, close, volume. Return a Series of target positions (1 long, -1 short, 0 flat) "
                             "or a DataFrame with boolean entry/exit columns. Helpers are available as ta (ta.ema, ta.rsi, "
                             "ta.atr, ta.crossover, ta.supertrend). Allowed imports: " + ", ".join(sorted(ALLOWED_IMPORTS)) +
                             ". Code runs in a sandbox with no file, network or OS access and a 20 second limit."})
        docs.append({"title": "Strategy Lab: settings and results",
                     "text": "Settings: initial capital, position size % of equity, direction (long, short or both), "
                             "stop-loss %, take-profit %, trailing stop %, slippage (default 5 bps), max bars in trade and "
                             "intraday square-off. Indian charges are applied to every fill. Results show total return, "
                             "CAGR, win rate, profit factor, max drawdown, Sharpe, an equity and drawdown chart, a monthly "
                             "returns heatmap and the trade list (CSV export). Strategies can be saved to your account. "
                             "You can backtest on indices like NIFTY 50 too."})
    except Exception:
        pass
    return docs


def _indices_doc() -> List[Dict[str, str]]:
    try:
        from indices import INDICES
        names = ", ".join(f"{m['name']} ({s})" for s, m in INDICES.items())
        return [{"title": "Supported Indian indices",
                 "text": "Searchable, chartable (view-only) indices: " + names + "."}]
    except Exception:
        return []


def knowledge_documents() -> List[Dict[str, str]]:
    out = []
    for d in HELP_DOCS + _strategy_lab_docs() + _indices_doc():
        out.append({**d, "kind": "help"})
    for d in CONCEPT_DOCS:
        out.append({**d, "kind": "concept"})
    return out
