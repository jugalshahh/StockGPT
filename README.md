# StockGPT — Indian Equity (NSE) Paper Trading & Technical Analysis Platform

StockGPT is a real-time, interactive paper trading simulator and technical charting platform designed specifically for the **National Stock Exchange of India (NSE)**. It features TradingView-style financial charting, Zerodha-modeled order execution with Stoploss/Target (OCO bracket protection), and an Indian statutory tax and brokerage audit ledger.

---

## Key Highlights

- **Real-Time Interactive Charting (TradingView Style):**
  - High-performance canvas powered by **Lightweight Charts v5.2.1**.
  - Crosshair navigation with unconstrained price hover across candles.
  - Multi-timeframe switching: `1m`, `5m`, `15m`, `1h`, `2h`, `4h`, `1d`.
  - Floating **Candle OHLC Inspector** displaying exact Open, High, Low, Close, and % Change.
  - All candle timestamps and crosshair axes localized strictly to **Indian Standard Time (IST / Asia/Kolkata)**.
  - Technical Overlay Indicators: **EMA 9**, **EMA 21**, **EMA 50**, **VWAP**, and **RSI (14)** sub-panel.
- **Drawing Tools & Geometry:**
  - Trendline, Horizontal Line, Ray, Rectangle (Demand / Supply zones), and Fibonacci Retracement.
  - Draggable edge handles to extend or resize drawings after placement.
  - Dynamic panning safety: chart drag pauses while drawing or stretching shapes.
  - Undo (`Ctrl+Z`), Redo (`Ctrl+Y`), and persistent storage (`localStorage`).
- **Zerodha-Modeled Order Ticket:**
  - Support for **CNC (Delivery)** and **MIS (Intraday)** product types.
  - **Market** and **Limit** order categories.
  - User-controlled **Stoploss (SL)** and **Target (Profit)** prices with real-time ₹ Risk/Reward calculations.
  - Automatic bracket order execution: triggers exit leg when market LTP touches Stoploss or Target price.
  - **OCO (One-Cancels-Other)**: automatically cancels the alternate protective leg upon fill.
- **Indian Tax & Brokerage Ledger (Trade Book Audit):**
  - Zerodha Equity Delivery Brokerage (flat ₹0 for CNC) and Intraday (0.03% or ₹20 max for MIS).
  - Accurate statutory tax deductions: **STT / CTT (0.1%)**, **Exchange Transaction Charges**, **SEBI Turnover Charges**, **Stamp Duty**, and **18% GST**.
  - Detailed Trade Audit Modal with per-trade PnL, turnover, and statutory cost breakdowns.
- **Live Portfolio & Dynamic MTM:**
  - Mark-to-Market (MTM) calculations recalculated on every tick.
  - Live ticking Indian Standard Time (IST) clock on the top header.
  - Seamless position exit and order cancellation controls.

---

## System Architecture

```
stockgpt/
├── backend/
│   ├── main.py              # FastAPI application, REST endpoints & WebSocket streamer
│   ├── engine.py            # Paper trading matching engine, MTM, tax math & OCO execution
│   ├── market_data.py       # Live quotes & historical multi-hour candle aggregator (yfinance)
│   ├── models.py            # SQLModel database schemas (User, Order, Position, Trade, Watchlist)
│   ├── streamer.py          # WebSocket tick broadcaster & bracket trigger monitor
│   ├── backtester.py        # Algorithmic strategy backtesting engine
│   ├── paper_trading.db     # SQLite database
│   └── requirements.txt     # Python dependencies
│
└── frontend/
    ├── src/
    │   ├── components/
    │   │   ├── InteractiveChartStation.jsx  # TradingView-style chart, IST format & drawing engine
    │   │   ├── OrderModal.jsx               # Zerodha-style order ticket with custom SL / Target
    │   │   ├── PositionsPanel.jsx           # Live positions, Orders (with Cancel action) & Trade Book
    │   │   ├── Watchlist.jsx                # NSE equity watchlist sidebar with search
    │   │   └── StrategyLab.jsx              # Backtesting lab for technical trading strategies
    │   ├── utils/
    │   │   ├── indicators.js                # EMA, VWAP, RSI mathematical calculations
    │   │   └── taxCalculator.js             # Zerodha brokerage & statutory tax equations
    │   ├── App.jsx                          # Main workspace layout, WebSocket hub & IST live clock
    │   └── main.jsx                         # React 19 root
    ├── package.json                         # Frontend dependencies (React 19, Tailwind v4, Vite)
    └── vite.config.js                       # Vite build configuration
```

---

## Getting Started

### Prerequisites
- **Node.js**: v18 or higher (`npm` included)
- **Python**: v3.10 or higher

---

### Backend Setup (FastAPI)

> **Quick start (Windows):** double-click `start-local.bat` in the project root. It creates/updates the
> backend virtualenv, installs frontend packages if needed, starts both servers and opens the site.
> Always start the backend with the virtualenv's Python (`backend\.venv\Scripts\python.exe -m uvicorn ...`):
> a plain `python` on PATH may be a different install without the project's packages.

1. Open a terminal and navigate to `backend/`:
   ```bash
   cd backend
   ```

2. Create and activate a Python virtual environment:
   - **Windows:**
     ```powershell
     python -m venv .venv
     .\.venv\Scripts\activate
     ```
   - **Linux / macOS:**
     ```bash
     python3 -m venv .venv
     source .venv/bin/activate
     ```

3. Install requirements:
   ```bash
   pip install -r requirements.txt
   ```

4. Start the backend server:
   ```bash
   .\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8000
   ```
   The backend will start at `http://127.0.0.1:8000`. Interactive API documentation is available at `http://127.0.0.1:8000/docs`.

---

### Frontend Setup (React + Vite)

1. Open a new terminal and navigate to `frontend/`:
   ```bash
   cd frontend
   ```

2. Install dependencies:
   ```bash
   npm install
   ```

3. Start the Vite development server:
   ```bash
   npm run dev
   ```
   Open your browser at `http://localhost:5173`.

---

## Trading Workflow & Rules

1. **Watchlist Selection:**
   - Search and select any NSE stock (e.g., `RELIANCE`, `TCS`, `INFY`, `HDFCBANK`).
   - The chart will update and center directly on that stock's price range.
2. **Placing an Order:**
   - Click **BUY** or **SELL** from the top header or watchlist.
   - Choose **CNC** (Delivery) or **MIS** (Intraday).
   - Choose **Market** or **Limit** price.
   - **Stoploss & Target (Optional):** Check the boxes and type your custom SL Trigger Price and Target Price. The modal displays real-time ₹ Risk and ₹ Reward amounts.
3. **Automatic Exit Leg Execution:**
   - When market ticks touch your **Target Price**, the system automatically executes a SELL order at that price, locks in your profit, logs the trade with taxes deducted, and cancels the Stoploss leg.
   - Conversely, if market ticks touch your **Stoploss Trigger Price**, the position is squared off and the Target leg is cancelled.
4. **Inspecting Orders & Reports:**
   - Check the **Orders** tab to monitor pending bracket orders or click **Cancel** to abort a pending trigger.
   - Switch to **Trade Book & Tax Ledger** and click any completed trade to view the complete tax invoice (Brokerage, STT, Exchange Turnover, SEBI charges, Stamp Duty, GST).

---

## Technology Stack

- **Frontend:** React 19, Vite, Tailwind CSS v4, Lightweight Charts v5.2.1, Lucide Icons.
- **Backend:** FastAPI, Python 3.12, SQLModel (SQLAlchemy 2.0 + Pydantic), SQLite.
- **Market Data:** `yfinance` with NSE ticker normalization, multi-hour resampling, and tick simulation for off-market hours.
- **Networking:** Asynchronous WebSockets (`/ws/market-data`) for tick broadcast and bracket triggers.

---

## License
MIT License. Built for paper trading, simulation, and educational research on Indian equities.
