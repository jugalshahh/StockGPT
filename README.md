<div align="center">

# 📈 StockGPT

**Paper-trade Indian stocks and options with real NSE prices, real Zerodha charges and a TradingView-style chart, without risking a rupee.**

![React](https://img.shields.io/badge/React_19-20232a?logo=react&logoColor=61dafb)
![Vite](https://img.shields.io/badge/Vite-646cff?logo=vite&logoColor=white)
![Tailwind](https://img.shields.io/badge/Tailwind_4-0f172a?logo=tailwindcss&logoColor=38bdf8)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Postgres](https://img.shields.io/badge/Postgres-336791?logo=postgresql&logoColor=white)
![License](https://img.shields.io/badge/license-MIT-green)
[![CI](https://github.com/jugalshahh/StockGPT/actions/workflows/ci.yml/badge.svg)](https://github.com/jugalshahh/StockGPT/actions/workflows/ci.yml)

<img src="docs/screenshots/chart.jpg" alt="StockGPT trading terminal" width="100%">

</div>

## ✨ Features

**📊 Charting**
- Candles from 1m to 1D (IST) with EMA, VWAP, RSI, Bollinger, Supertrend and MACD, each with its own settings
- Trendline, horizontal line, rectangle and Fibonacci tools: drag to move, resize from the corners, undo/redo
- Drawings stay on the same dates and prices when you switch timeframe
- Bar replay to practise on past sessions

**🧾 Orders, like a real broker**
- Market, Limit, SL, SL-M, GTT and AMO orders, editable while pending, plus stop-loss/target brackets
- CNC (delivery) and MIS (intraday) with Zerodha's actual brokerage, STT, exchange, SEBI, stamp duty and GST
- Real market rules: orders fill only from 09:15 to 15:30, MIS positions are squared off at 15:20, holdings settle T+1, and blocked margin is shown next to your cash

**🎯 F&O options**
- NIFTY, BANKNIFTY, FINNIFTY and stock option chains with Greeks, a strategy builder with presets, a payoff chart and SPAN-style margin
- Expired options are cash-settled automatically

**🧪 Strategy Lab**
- Backtest presets, rules written in plain text, or your own Python script, with no look-ahead and Indian charges included
- TradingView-style strategy alerts that can paper-trade the signals, call webhooks and draw markers on the chart

**🔔 Alerts and research**
- Price alerts, with Telegram and browser notifications
- Fundamentals and a Nifty 500 screener (P/E, ROE, ROCE, debt/equity, promoter holding…)
- Portfolio analytics (XIRR, time-weighted return, drawdown), a trade journal and a news feed
- AI Copilot (Gemini plus retrieval over live market data) that answers questions about your chart and portfolio

**📱 Anywhere**
- Light and dark mode, and an installable mobile app (PWA) with a phone layout

<table>
  <tr>
    <td><img src="docs/screenshots/fno.jpg" alt="F&O option chain and strategy builder"></td>
    <td><img src="docs/screenshots/strategy.jpg" alt="Strategy Lab backtest"></td>
  </tr>
  <tr>
    <td align="center"><sub>F&O chain, strategy builder and payoff</sub></td>
    <td align="center"><sub>Strategy Lab backtest</sub></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/screener.jpg" alt="Fundamentals screener"></td>
    <td align="center"><img src="docs/screenshots/mobile.jpg" alt="Mobile layout" height="330"></td>
  </tr>
  <tr>
    <td align="center"><sub>Fundamentals and screener</sub></td>
    <td align="center"><sub>Phone layout (PWA)</sub></td>
  </tr>
</table>

## 🛠 Tech stack

| Layer | Tools |
|---|---|
| Frontend | React 19, Vite, Tailwind CSS 4, lightweight-charts 5 |
| Backend | FastAPI, SQLModel, WebSockets, pandas |
| Data | yfinance (NSE quotes and candles), SQLite locally / Postgres (Neon) in production |
| AI | Google Gemini with a BM25 retrieval layer |
| Hosting | Render (API), Vercel (web) |

## 🚀 Quick start

**Windows:** double-click `start-local.bat`. It sets up both apps and opens http://localhost:5173.

**Manual setup:**

```bash
# Backend: http://127.0.0.1:8000  (API docs at /docs)
cd backend
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # optional: add keys
python -m uvicorn main:app --reload --port 8000

# Frontend: http://localhost:5173
cd frontend
npm install
npm run dev
```

No keys are needed to start: you get live prices, paper trading, charts and backtests out of the box.

## 🔑 Environment variables

See [`backend/.env.example`](backend/.env.example) and [`frontend/.env.example`](frontend/.env.example).

| Variable | Needed for |
|---|---|
| `DATABASE_URL` | Postgres in production (defaults to local SQLite) |
| `SECRET_KEY` | Signing login tokens (generated automatically if missing) |
| `GEMINI_API_KEY` | AI Copilot |
| `TELEGRAM_BOT_TOKEN` | Telegram alerts |
| `ALLOWED_ORIGINS` | CORS: your frontend URL(s) |
| `VITE_API_URL` | Frontend → backend URL (defaults to localhost in dev, the Render API in production) |

## ☁️ Deploy

- **Backend → Render:** [`backend/render.yaml`](backend/render.yaml) is a ready-made blueprint. Set `DATABASE_URL` to a free [Neon](https://neon.tech) Postgres so accounts survive restarts.
- **Frontend → Vercel:** set the root directory to `frontend` and set `VITE_API_URL` to your Render URL if it differs.

## ✅ Tests

```bash
cd backend
python -m unittest test_broker      # run each test_*.py suite in its own process
```

Every push runs the backend tests and a frontend build on GitHub Actions.

## ⚠️ Disclaimer

StockGPT is a **simulator** for learning and practice. No real orders are placed and nothing here is investment advice. Market data comes from Yahoo Finance and may be delayed.

## 📄 License

[MIT](LICENSE)
