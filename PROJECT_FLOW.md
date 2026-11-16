# PROJECT ARCHITECTURE, STATUS & RESTORATION JOURNAL (PROJECT_FLOW.md)
> **CRITICAL DIRECTIVE FOR AGENT SESSIONS**:
> When a new agent session starts or resumes in any terminal, **READ THIS FILE FIRST**. It contains the single source of truth regarding system architecture, active features, database schemas, removed features, live deployments, and ongoing tasks. Whenever any feature, API, or component is added, modified, or removed, **UPDATE THIS DOCUMENT IMMEDIATELY**.

---

## 1. System Overview & Tech Stack
- **Project Name**: StockGPT (Indian Stock Screener & AI Financial Intelligence Platform)
- **Repository**: `https://github.com/jugalshahh/StockGPT.git` (`main` branch)
- **Live Production URL**: `https://stockgpt-wd1p.onrender.com`
- **Frontend Stack**: React 18, Vite, Tailwind CSS, Lucide Icons, Recharts
- **Backend Stack**: FastAPI (Python 3.11+), SQLModel / SQLAlchemy, SQLite WAL mode, Uvicorn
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

### C. Reliability
- `GET /api/health`: ultra-light liveness ping. `ServerStatusBanner.jsx` uses it to show a "waking up the server" banner on Render cold starts and refetches data once online.
- News DB is warmed by a background thread on startup and refreshed every 10 min (`unified_news_pipeline.start_background_refresh`); disable with env `DISABLE_NEWS_REFRESH=1`.
- Frontend keeps **one** persistent WebSocket with exponential backoff and updates subscriptions in place.
- Watchlist falls back to last close prices when the market is closed.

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

### Testing Suite:
```powershell
cd backend
.venv\Scripts\python.exe -m unittest test_stock_news_finder.py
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
| **2026-11-17** | Current | AI Copilot overhaul: fixed production 503 "high demand" errors with model fallback + retry + instant offline analysis; chat memory; richer snapshot; faster replies (thinking budget cap); shared hook + safe Markdown renderer; Stop/Retry/Copy/Clear UX. Fixed undefined `logger` in main.py, slow first news request (background refresh + `.first()` checks), WebSocket connection leak/stale closures, watchlist `₹---` when market closed. Added `/api/health` + server wake-up banner. |

---

## 8. Current State & Where to Resume
- **Current State (2026-11-17)**: Copilot answers reliably even when Gemini is overloaded. Known data issue: Yahoo returns 404 for `TATAMOTORS.NS` (Tata Motors demerged in 2025) — the default watchlist symbol should be updated.
- **Previous State**: Simulator is fully turned down when market is closed. When closed, backend does not drift prices or broadcast synthetic ticks, and frontend displays `MARKET CLOSED` with charts completely frozen to authentic closing levels. All 10 unit tests and 7 integration tests pass. Frontend builds cleanly.
- **Rule for Future Sessions**: Before touching any code, read `PROJECT_FLOW.md`. After making any changes or removing features, log the update in Section 7 of `PROJECT_FLOW.md`.
