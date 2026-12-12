# PROJECT ARCHITECTURE, STATUS & RESTORATION JOURNAL (PROJECT_FLOW.md)
> **CRITICAL DIRECTIVE FOR AGENT SESSIONS**:
> When a new agent session starts or resumes in any terminal, **READ THIS FILE FIRST**. It contains the single source of truth regarding system architecture, active features, database schemas, removed features, live deployments, and ongoing tasks. Whenever any feature, API, or component is added, modified, or removed, **UPDATE THIS DOCUMENT IMMEDIATELY**.

---

## 1. System Overview & Tech Stack
- **Project Name**: StockGPT (Indian Stock Screener & AI Financial Intelligence Platform)
- **Repository**: `https://github.com/jugalshahh/StockGPT.git` (`main` branch)
- **Live Production URL**: `https://jns-qwerty567-stockgpt-api.hf.space` (Migrated from Render)
- **Frontend Stack**: React 18, Vite, Tailwind CSS, Lucide Icons, Recharts
- **Backend Stack**: FastAPI (Python 3.11+), SQLModel / SQLAlchemy, **PostgreSQL in production via `DATABASE_URL`** (SQLite only for local dev), Uvicorn
- **External Data Connectors**: Official NSE/BSE RSS, RBI, SEBI, PIB, Federal Reserve, ECB, GDELT DOC API, Business Standard, Economic Times.

---

## 2. Global Architecture & Project Flow

```mermaid
flowchart TD
    subgraph Ingestion["News Ingestion Engine (backend/news_ingestion.py)"]
        A1[Official Feeds: NSE/BSE/RBI/SEBI] --> B[Normalization & Language Filter: English Only]
        A2[Global Macro: Fed/ECB/GDELT] --> B
        A3[Financial Press: Business Standard/ET] --> B
        B --> C[Deduplication: URL, Fingerprint, RapidFuzz]
        C --> D[Priority & Sentiment Scoring: P0-P3, Bullish/Bearish]
        D --> E[(SQLite DB: WAL Mode)]
    end

    subgraph StockMaster["Company Master & News Finder"]
        M1[(CompanyMetadata Master: 2,600+ Equities)] --> M2[stock_master_service.py: Prefix & Alias Autocomplete]
        M2 --> M3[stock_news_finder.py: Targeted Single-Company Regex]
        E --> M3
        M3 -->|Strict Hierarchy| F1{Level 1: Exact Stock?}
        F1 -->|>=1 Match| R1[Badge: EXACT STOCK NEWS]
        F1 -->|0 Match| F2{Level 2: Sector News?}
        F2 -->|>=1 Match| R2[Badge: SECTOR-RELATED NEWS]
        F2 -->|0 Match| R3[Badge: NO RELEVANT NEWS FOUND]
    end

    subgraph Presentation["Frontend Station (NewsScreenerStation.jsx)"]
        R1 & R2 & R3 --> UI[Terminal Modal: 5 Active Intelligence Tabs]
    end
```

---

## 3. Active Features & Components

### A. News & Intelligence Center (`NewsScreenerStation.jsx`)
Accessible via top navigation **"News & Screener"**:
1. **Indian Stock Screener (`/api/news/india`)**:
   - Filter by Sector (Banking, IT, Auto, Energy, Pharma, Metals, Defense).
   - Filter by Priority (`P0` Critical, `P1` High, `P2` Normal).
   - Filter by Sentiment (`BULLISH`, `BEARISH`, `NEUTRAL`).
2. **Global Macro & Geopolitics (`/api/news/global`)**:
   - Central bank decisions (RBI, US Fed, ECB), crude oil, gold, tariffs, geopolitical conflicts mapped to Indian market impact.
   - Story clustering by underlying event.
3. **Live News Feed (`/api/news/feed`)**:
   - Real-time wire sorted strictly newest-first.
   - Distinct publication timestamp vs. ingestion timestamp in `Asia/Kolkata` (IST).
   - Auto-refresh toggle (every 30 seconds) and pause controls.
4. **Earnings Watch (`/api/earnings/upcoming`)**:
   - Exchange-verified board meetings and quarterly financial results.
   - Timing breakdown (During Market Hours, Post-Market, Board Meeting).
   - Detail modal with agenda items and revenue/EPS expectations.
5. **Stock-Centric News Finder (`/api/news/stock-search`)**:
   - Search by **NSE symbol** (e.g. `TCS`), **BSE scrip code** (e.g. `532540`), **Company Name**, or **Verified Aliases** (e.g. `RIL`, `TaMo`).
   - Autocomplete dropdown (`/api/news/stock-autocomplete`) powered by master equities database.
   - **Strict 3-Tier Hierarchy**:
     - **Level 1 (`EXACT STOCK NEWS`)**: Genuine company mentions (`PRIMARY` / `SECONDARY`). Incidental or competitor mentions are strictly filtered out.
     - **Level 2 (`SECTOR-RELATED NEWS`)**: Automatic fallback to sector developments if zero company-specific news exists.
     - **Level 3 (`NO RELEVANT NEWS FOUND`)**: Clean zero-match fallback displaying `"No recent relevant news found for this stock or its sector."`
   - Fast single-company regex indexing (`_build_matcher_for_single_company`) executing in under **50ms** (prevents Render 504 timeouts).

### B. Core Screener & AI Copilot
- **Live Market Dashboard**: Real-time ticker prices, indices (NIFTY 50, SENSEX, BANK NIFTY).
- **AI Copilot (floating `AICopilotDrawer.jsx` + docked `BottomAICopilotTab.jsx`)**: both share `hooks/useCopilotChat.js` and `components/copilot/CopilotChatView.jsx` / `CopilotMarkdown.jsx` (safe React Markdown, no innerHTML).
  - Multi-turn memory: last 8 turns sent as `history` to `POST /api/ai/copilot`; chat persisted per symbol in `sessionStorage`.
  - Backend `ai_service.py`: model fallback chain `gemini-2.5-flash → gemini-3.5-flash → gemini-flash-lite-latest → gemini-3.1-flash-lite` (override with env `GEMINI_MODELS`), retry on 503/429, 60s cooldown for overloaded models, 6h for 404/retired ones. If every model fails, returns a deterministic **Instant analysis** computed from indicators (`source: "offline"`) instead of a raw error.
  - Snapshot (`ai_context.py`) now includes ATR(14), RSI 5-bar change, range position, deduped S/R levels and a 20-candle IST tape.
  - UI: Enter to send / Shift+Enter newline, Stop, Retry, Copy, Clear, model badge, starter prompts, "server waking up" hint, Esc to close, full-screen on phones.
- **Strategy Lab & Backtester**: Rule-based backtesting and algorithmic setups.

---

### C. Accounts, Persistence & Trading Journal (`auth.py`, `routers/account.py`)
- **Persistence**: production MUST set `DATABASE_URL` (Neon / Supabase / Render Postgres). Render's free disk is wiped on restart/redeploy — this is what previously deleted users and trades. `models.create_db_and_tables()` auto-adds missing columns on any DB.
- **Auth**: signed Bearer tokens (`Authorization: Bearer v1.…`, 30 days; guests 2 days). Secret from `SECRET_KEY` or auto-generated and stored in `AppSetting`. Passwords: PBKDF2-SHA256; legacy sha256 hashes upgrade on login. Usernames are case-insensitive. No endpoint auto-creates users anymore.
- **Guests**: real accounts flagged `is_guest`, purged server-side after 48h inactivity (not on tab close). Signing up while a guest carries trades over.
- **Lifetime trades**: "Reset account" bumps `User.account_cycle`, cancels pending orders and clears positions — trades, orders and journal are never deleted. `GET /api/trades?scope=all|current`.
- **Trading journal**: `TradeJournal` (setup, thesis, emotion, rating, followed_plan, mistakes, lessons, tags, notes) per trade. `GET/PUT/DELETE /api/journal/{trade_id}`, `GET /api/journal-stats` (P&L by setup / emotion / plan discipline). UI: Journal tab + Add/Edit button on every trade row.
- **Safety**: market orders always fill at the live LTP; quotes Yahoo can't serve are flagged `price_unavailable` and orders/stop triggers refuse them.

### D. Strategy Lab (`strategy/`, `routers/strategy.py`, `components/StrategyLab.jsx`)
- Modes: 8 presets, a text **rule language** (`crossover(ema(close,20), ema(close,50)) and rsi(close,14) < 70`, parsed with `ast` + whitelist, no eval), and **uploaded Python** (`generate_signals(df)`), run in a sandboxed subprocess (import whitelist, AST checks, restricted builtins, 20s timeout, rlimits on Linux).
- Engine: no look-ahead (signal at close → fill next open), long/short/both, SL / target / trailing / time exits, intraday square-off, slippage, Indian charges. Metrics: CAGR, Sharpe/Sortino (bar returns), max DD, profit factor, expectancy, exposure, buy & hold, monthly heatmap, trade CSV.
- `POST /api/backtest/run`, `POST /api/backtest/validate`, `GET /api/backtest/catalogue`, saved strategies `GET/POST/DELETE /api/strategies`.

### E. News Intelligence v2 (`news_connectors.py`, `news_intel.py`)
- 17 sources fetched in parallel (~7s): NSE announcements, RBI, Fed, ECB, ET (markets/stocks/economy), Business Standard (markets/companies/economy), Mint (markets/companies), BusinessLine (markets/companies), Google News macro, OilPrice, Investing.com. Removed: BSE (bot-blocked), SEBI (empty feed), PIB (undated Hindi), NDTV Profit (lifestyle noise).
- Word-boundary classification (old substring rules tagged "said"/"rail" as AI and "award" as WAR), phrase-aware sentiment, India + market relevance filter, entity extraction across the whole company master, NSE Nifty 500 industries pulled daily into `CompanyMetadata.sector`. Ranking applies live recency decay; articles older than 45 days are pruned. Stored articles are re-tagged once per `CLASSIFIER_VERSION`.
- `GET /api/news/sectors` feeds the UI filter list (old hardcoded labels didn't match and returned nothing).

### F. Reliability
- `GET /api/health`: ultra-light liveness ping. `ServerStatusBanner.jsx` uses it to show a "waking up the server" banner on Render cold starts and refetches data once online.
- News DB is warmed by a background thread on startup and refreshed every 10 min (`unified_news_pipeline.start_background_refresh`); disable with env `DISABLE_NEWS_REFRESH=1`.
- Frontend keeps **one** persistent WebSocket with exponential backoff and updates subscriptions in place.
- Watchlist falls back to last close prices when the market is closed; unavailable symbols show N/A.
- Candle cache per timeframe (20s–15min) and a 2-minute copilot answer cache.

### G. Indian Indices — view only (`indices.py`)
- 38 NSE/BSE indices (NIFTY 50, BANK NIFTY, FIN NIFTY, SENSEX, NIFTY IT/AUTO/PHARMA…, midcap/smallcap, thematic, INDIA VIX), each mapped to a verified Yahoo ticker. Aliases: "nifty 50", "bank nifty", "^NSEI", "sensex"…
- Searchable (ranked first), chartable, watchlist-able, backtestable and Copilot-aware. `GET /api/market/indices`.
- **Never tradable**: `POST /api/orders` returns 400 for any index alias, `PaperTradingEngine.place_order` refuses them too, and the UI disables BUY/SELL with an "INDEX · VIEW ONLY" badge. Indices have no volume, so VWAP is hidden and the copilot snapshot marks VWAP/volume as n/a.

### H. Copilot local RAG (`rag/`)
- `rag/bm25.py`: dependency-free BM25 with light stemming, domain synonyms and filler-word removal. `rag/knowledge.py`: StockGPT help guide + trading concepts (Strategy Lab functions, presets, index list generated from code).
- `rag/retriever.py`: shared corpora (help/concepts, last 30 days of news with company tags, 2.6k company profiles, upcoming earnings) rebuilt in the background when news changes (<1s); per-user corpus built per request (trades + journal, positions, pending orders, watchlist, saved strategies, computed performance stats).
- Routing → symbol detection → BM25 with recency/symbol boosts → numbered sources. Retrieval takes ~1–10 ms. The prompt gets `[n]`-numbered sources and the model must cite them; offline mode answers straight from the retrieved docs.
- `POST /api/ai/copilot` accepts an optional Bearer token (logged-out still works). Answer cache is keyed per user. `GET /api/ai/rag-status` shows index sizes.
- **Live tools (`rag/live.py`)**, planned per question and run in parallel: live quotes and a technical read for **any** named stock/index (whatever chart is open), market overview (headline indices, VIX mood, sector-index ranking), watchlist / large-cap movers, News Screener top stories (sector + sentiment filters, global macro, live feed), earnings calendar for any period, a detailed **trade report for any period** (`rag/periods.py`: "last week", "in October", "since 1 Nov", "between X and Y"…), live portfolio with mark-to-market, market status, and a position-size calculator. Follow-ups ("what about its RSI?") keep the symbol from the previous turn. Live docs are prepended as numbered sources; when the question isn't about the open chart, the prompt says so.

### I. Charts, paper cash, deep Copilot tools (2026-11-18)
- **Candle history** (`candle_store.py`, table `stored_candle`): every chart load merges Yahoo's window into the DB for 1m/5m/15m, so history grows past Yahoo's 7-day (1m) / 60-day limits. Retention 1m 180 days, 5m/15m 3 years. Intraday requests never fall back to daily candles any more (that bug made the 1m chart show daily bars). Frontend periods: 1m 7d, 5m/15m 60d, 1h/2h/4h 730d, 1D 5y.
- **Paper cash top-ups**: `POST /api/portfolio/add-funds` (₹1,000 to ₹1 crore per top-up), `GET /api/portfolio/ledger`; table `CashLedger` logs deposits and resets. Deposits raise both cash and `starting_balance` (capital), so they're never counted as profit. UI: green + next to CASH.
- **Copilot deep tools** (`rag/deep.py`): exact candle lookup at a time / range / day, AI trade summariser (FIFO round trips, MFE/MAE, chart state at entry, move since exit, journal), backtests of presets from chat.
- **Fact-checking**: `ai_service.verify_figures` checks every price, percentage and amount in Gemini's answer against the data it was given. If more than 25% fail it retries once, restricted to real figures. The UI shows a "✓ N figures verified" badge. Answers end with "Next steps" guidance.
- **News**: very bullish/bearish (sentiment + HIGH/CRITICAL impact or P0/P1) cards are green/red. Sentiment v5 weights headlines double and scores price-move phrases ("2-year low", "jumps 9%").
- Dropdown options forced dark (`index.css`); full NSE company list seeded on startup.

### J. Strategy alerts (TradingView-style) - 2026-11-19
- **Engine** (`alerts.py`): the alert's strategy (preset / rules / Python) runs through `compute_signals -> build_intents -> signal_events`. `signal_events` replays `simulate()`'s exact position logic (stops, targets, trailing stops, time exits, square-off) and stamps signals on the bar whose close produced them. It was verified trade-for-trade against the backtester on 600 real-data runs (5 stocks x 3 timeframes x 8 presets x 5 risk settings).
- **Closed bars only**: the forming candle is dropped, so alerts never repaint. Creating an alert arms it on the latest closed bar without firing history. After downtime, missed signals are logged as "missed" and never auto-traded.
- **Runner**: background thread every 15s. Intraday alerts are checked during market hours plus 15 minutes after the close; daily alerts after 15:35 IST. Disable with `DISABLE_ALERTS=1`.
- **Actions**: notify (toast, sound, browser notification, bell badge); optional paper order (long side, with the strategy's SL/TP as bracket legs; exits cancel pending legs); optional webhook POST with JSON (SSRF-guarded, public http(s) only). StockGPT never places real-money orders.
- **API** (`routers/alerts.py`): `POST /api/alerts/preview`, `GET/POST /api/alerts`, `PATCH/DELETE /api/alerts/{id}`, `GET /api/alerts/{id}/signals`, `GET /api/alert-events?after_id=`, `POST /api/alert-events/read`. Up to 25 active alerts per user. Tables `strategy_alert`, `alert_event`.
- **UI**: "Create alert" in Strategy Lab (`alerts/CreateAlertModal.jsx`), bell plus `alerts/AlertsCenter.jsx`, toasts via `hooks/useAlertFeed.js` (polls every 10s, which also keeps the free server awake while open), BUY/SELL arrows on the chart (`signalMarkers`).
- **Render free plan**: the server sleeps when idle, and so do the alerts. Keep a tab open or ping `/api/health` every 10 minutes with an uptime monitor.

### K. Broker realism, F&O, fundamentals, analytics, alerts, replay, mobile - 2026-11-19
- **Broker clock** (`broker.py`, `market_clock.py`): background thread (3s in market hours, 30s otherwise; `DISABLE_BROKER=1`). Matches LIMIT / SL / SL-M / GTT / bracket legs, runs AMOs at 09:15, squares off MIS from 15:20 with a ₹59 fee (also stale MIS after downtime), cancels unfilled DAY orders after 15:30, expires GTTs after a year, cash-settles expired options, evaluates price alerts and sends Telegram fill notices. No exchange holiday calendar (weekends only).
- **Orders** (`engine.py`, `routers/account.py`): varieties REGULAR / AMO / GTT, types MARKET / LIMIT / SL / SL-M; a regular order placed while the market is closed becomes an AMO. `PATCH /api/orders/{id}` modifies open orders. Holdings vs positions: CNC bought today is T1 (Positions tab), settled from T+1 (Holdings tab, `GET /api/holdings`). DP charge ₹15.34 on delivery sells. Blocked margin (open buy orders + F&O margin) is reserved from available cash. Order types are plain string columns (no Postgres enum migrations).
- **Indicators** (`utils/indicators.js`, `strategy/indicators.py`): Supertrend, MACD (own pane), Bollinger, editable periods via the gear (`chart/IndicatorSettings.jsx`, saved in localStorage). Formulas match TradingView (SMA-seeded EMA, RMA ATR/RSI, Supertrend flips judged against the previous bar's bands); chart and server agree.
- **F&O** (`fno.py`, `options_math.py`, `routers/fno.py`, `components/fno/`): option chain with Black-Scholes prices + Greeks, IV from India VIX (indices) or 30-day realised vol x 1.1 (stocks) with a smile, bid/ask spread, Tuesday expiries, lot sizes in `INDEX_SPECS`. Orders fill at bid/ask with Zerodha option charges; obligation-based SPAN-style margin (hedges reduce it); cash settlement with 0.125% exercise STT. Payoff chart (expiry + T+0), breakevens, max P/L, presets. Premiums are model prices, not an NSE feed. Tables `fno_position`, `fno_trade`.
- **Fundamentals & screener** (`fundamentals.py`, `routers/fundamentals.py`, `components/fundamentals/ScreenerTerminal.jsx`): table `fundamentals`, one row per stock, refreshed at most daily from Yahoo (`.info`; statements cached in `detail_json`). Background refresh of the Nifty 500 (4 workers, ~3 min; `DISABLE_FUNDAMENTALS=1`). `GET /api/screener?filters={"pe":{"max":25}}&sector=&sort=&order=`, `GET /api/fundamentals/{symbol}` (ratios, ROCE, CAGR, quarterly/annual P&L, balance sheet, cash flow, shareholding). Units: % as percent, money in ₹ crore, D/E as a ratio.
- **Portfolio analytics** (`analytics.py`, `GET /api/portfolio/analytics`, Analytics tab): XIRR (bisection), daily time-weighted return vs NIFTY 50 (cash rebuilt backwards from today's real balance; `reconstruction_drift` should be 0), max drawdown, volatility, beta, sector split, weighted P/E. `GET /api/leaderboard` ranks registered traders (5-minute cache).
- **Price alerts & notifications** (`price_alerts.py`, `notify.py`, `routers/notifications.py`, `alerts/PriceAlertsTab.jsx`, `alerts/NotificationsTab.jsx`): crossing up/down, above/below, day-change %; fired alerts become `alert_event` rows (`price_alert_id` set, `alert_id` now nullable) so they share the bell, toasts and browser notifications. Telegram: set `TELEGRAM_BOT_TOKEN`; users link with a one-time `/start <code>` deep link (long polling, no webhook; `DISABLE_TELEGRAM=1`). Strategy signals, price alerts and order fills are sent. Tables `price_alert`, `telegram_link`.
- **Bar replay** (`components/replay/`): reveals loaded candles one at a time; separate ₹10 lakh practice account (`replayAccount.js`, pure functions), fills at the newest close with charges from `POST /api/charges/estimate`, MIS 5x leverage + shorting + 15:20 square-off, CNC full cash.
- **Copilot**: streaming replies (`/api/ai/copilot/stream`, SSE), repeat-question cache, "Data used" panel, live `fundamentals` tool, help docs for every feature above.
- **Speed**: chart/news/watchlist/positions are `React.memo` with stable callbacks; ticks are buffered (250 ms) client-side and batched server-side (`TICKS`).
- **Phones** (< 768px only, `hooks/useIsMobile.js`, `components/mobile/MobileNav.jsx`, `.hide-on-phone` / `.phone-wrap` in `index.css`): one pane at a time (Chart / Watchlist / Portfolio) plus a Tools sheet. Desktop layout unchanged. PWA: `public/manifest.webmanifest`, icons, `public/sw.js` (registered in production only; never caches `/api`).

## 4. Permanently Removed Features (DO NOT RE-ADD)
- **IPO Section**: Removed entirely from both frontend and backend upon explicit user directive. Do not recreate IPO tables, IPO navigation tabs, or IPO endpoints.

---

## 5. Database Schema & Data Models (`backend/models.py`)
- `CompanyMetadata`: Master table of Indian equities (`symbol`, `company_name`, `bse_code`, `sector`, `industry`, `aliases`).
- `NewsArticle`: Normalised articles (`title`, `summary`, `url`, `source`, `category`, `published_at`, `ingested_at`, `priority`, `sentiment`, `impact`, `story_id`).
- `NewsArticleEntity`: Relational mapping of articles to companies (`article_id`, `company_id`, `symbol`, `mention_type` [PRIMARY, SECONDARY, COMPETITOR, INCIDENTAL], `relevance_score`).
- `NewsStoryCluster`: Clustered events linking related cross-source articles.
- `EarningsEvent`: Verified quarterly earnings schedule and board announcements.

---

## 6. Local & Remote Run Commands

### Starting Backend (Local):
```powershell
cd backend
.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

### Starting Frontend (Local):
```powershell
cd frontend
npm run dev
```

### Testing Suite (each file in its own process; they use throwaway SQLite DBs):
```powershell
cd backend
.venv\Scripts\python.exe -m unittest test_account_flow
.venv\Scripts\python.exe -m unittest test_alerts
.venv\Scripts\python.exe -m unittest test_broker
.venv\Scripts\python.exe -m unittest test_fno
.venv\Scripts\python.exe -m unittest test_fundamentals
.venv\Scripts\python.exe -m unittest test_analytics
.venv\Scripts\python.exe -m unittest test_notifications
.venv\Scripts\python.exe -m unittest test_copilot_rag test_strategy_engine test_news_intel test_stock_news_finder
.venv\Scripts\python.exe -m pytest -q test_layer1.py test_layer2.py
```

### Building for Production:
```powershell
cd frontend
npm run build
```

---

## 7. Change Log & Journal of Progress

| Date (IST) | Commit / Task | Description & Status |
| :--- | :--- | :--- |
| **2026-11-08** | Complete | Removed IPO section completely across frontend and backend. |
| **2026-11-09** | Complete | Upgraded News Intelligence System: 3 independent sections, RSS ingestion connectors, English language filter, WAL deduplication. |
| **2026-11-10** | `d9aef69` | Implemented Stock-Centric News Finder with 3-tier strict relevance hierarchy, BSE codes, aliases, and autocomplete. |
| **2026-11-10** | `739b13b` | Replaced full-database scan in `stock_news_finder.py` with targeted company matcher, fixing Render 504 proxy timeouts. |
| **2026-11-10** | `334b69a` | Added dedicated in-tab search bar, quick chips (`TCS`, `RELIANCE`, `HDFCBANK`, `ESDS`, etc.), and refined empty/fallback states. |
| **2026-11-10** | Complete | Created dynamic documentation `PROJECT_FLOW.md` and committed to repository root. |
| **2026-11-11** | Complete | Disabled simulator completely outside market hours: froze charts, stopped websocket tick drifting, updated status badge from 'SIMULATOR ACTIVE' to 'MARKET CLOSED'. |
| **2026-11-17** | Complete | AI Copilot overhaul: fixed production 503 "high demand" errors with model fallback + retry + instant offline analysis; chat memory; richer snapshot; faster replies (thinking budget cap); shared hook + safe Markdown renderer; Stop/Retry/Copy/Clear UX. Fixed undefined `logger` in main.py, slow first news request (background refresh + `.first()` checks), WebSocket connection leak/stale closures, watchlist `₹---` when market closed. Added `/api/health` + server wake-up banner. |
| **2026-11-17** | Current | 38 Indian indices (search/chart/watch/backtest, never tradable), Copilot local RAG over news, companies, earnings, user trades/journal and help guide with cited sources; first-snapshot prices when market closed; search dropdown no longer pops open on its own. |
| **2026-11-17** | `435eeb2` | Postgres persistence + token auth (fixes lost logins/trades), lifetime trades, trading journal, Strategy Lab rebuild (rules + sandboxed Python, realistic engine), News v2 (17 parallel sources, accurate classifier, full-market entities), candle/copilot caching, fake-price trading guard, IPO code removed, hooks-order bugs fixed in AuthModal/OrderModal. |
| **2026-11-19** | Uncommitted | Broker rules (MIS 15:20 square-off, T+1 holdings, DP charge, AMO/GTT/SL-M, modify), TradingView-accurate Supertrend/MACD/Bollinger with settings, F&O paper trading (chain, Greeks, payoff, SPAN-style margin, settlement), fundamentals + Nifty 500 screener, portfolio analytics (XIRR, TWR vs NIFTY, sectors) + leaderboard, price alerts + Telegram, bar replay, copilot streaming/cache/fundamentals, tick batching + memoised panels, phone layout + PWA. |

---

## 8. Current State & Where to Resume
- **Current State (2026-11-19)**: Sections J and K implemented and tested. Optional deployment settings: `TELEGRAM_BOT_TOKEN` (Telegram alerts). Not built yet: multi-chart layouts, a drag-and-drop no-code strategy builder (Strategy Lab's rule mode covers typed rules), exchange holiday calendar, real NSE option-chain feed.
- **Current State (2026-11-17)**: All features above implemented and tested (47 tests). **Deployment action required:** set `DATABASE_URL` on Render to a persistent Postgres, otherwise accounts are still wiped on restart. Existing users must log in once (old sessions had no token). `TATAMOTORS` replaced by `MARUTI` in default lists (Yahoo no longer serves it).
- **Previous State**: Simulator is fully turned down when market is closed. When closed, backend does not drift prices or broadcast synthetic ticks, and frontend displays `MARKET CLOSED` with charts completely frozen to authentic closing levels. All 10 unit tests and 7 integration tests pass. Frontend builds cleanly.
- **Rule for Future Sessions**: Before touching any code, read `PROJECT_FLOW.md`. After making any changes or removing features, log the update in Section 7 of `PROJECT_FLOW.md`.

## Strategy Lab · Backtest history (2026-12-13)
- **What**: saved backtest runs, so the Autopilot bot's night-lab PDF can be verified in Strategy Lab.
- **Backend**: `backtest_history.py` (run IDs like `BT-7F3K2Q9X`, save, 30-day pruning); new table `backtest_run` (model `BacktestRun`, auto-created). `POST /api/backtest/run` accepts optional `save_history`, `batch`, `source`; a run is saved only when `save_history` is true and the request is logged in (normal web runs are not saved). New: `GET /api/backtest/history/batches`, `GET /api/backtest/history` (own runs), `GET /api/backtest/history/{run_id}` (public by ID).
- **Frontend**: Strategy Lab header **History** button (`strategy-lab/BacktestHistory.jsx`): batches, runs, open by ID; an opened run can be re-run with the same inputs and shows saved vs live side by side.
- **Storage**: full result kept except the equity curve, thinned to 250 points.
