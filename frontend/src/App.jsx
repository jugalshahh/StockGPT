import React, { useState, useEffect, useRef, useMemo, useCallback, Suspense, lazy } from 'react';
import {
  Wallet,
  TrendingUp,
  TrendingDown,
  RefreshCw,
  Clock,
  ArrowUpRight,
  ArrowDownRight,
  Layers,
  Filter,
  BellPlus,
  History,
  Activity,
  ReceiptText,
  User as UserIcon,
  LogOut,
  Sparkles,
  Bot,
  Plus,
  Bell,
  Sun,
  Moon
} from 'lucide-react';
import AddFundsModal from './components/AddFundsModal';
import AlertsCenter from './components/alerts/AlertsCenter';
import useAlertFeed from './hooks/useAlertFeed';
import useIsMobile from './hooks/useIsMobile';
import MobileNav from './components/mobile/MobileNav';
import InteractiveChartStation from './components/InteractiveChartStation';
import Watchlist from './components/Watchlist';
import OrderModal from './components/OrderModal';
import PositionsPanel from './components/PositionsPanel';
import StockSearchAutocomplete from './components/StockSearchAutocomplete';
import AuthModal from './components/AuthModal';
import CriticalNewsMarquee from './components/CriticalNewsMarquee';
import NewsDetailModal from './components/NewsDetailModal';
import ServerStatusBanner from './components/ServerStatusBanner';
import { Newspaper } from 'lucide-react';
import { API_BASE_URL, WS_BASE_URL } from './config';
import { apiFetch, loadStoredUser, storeUser } from './api';
import { useTheme, toggleTheme } from './theme';

// Lazy-load modal/drawer components to reduce initial bundle footprint
const StrategyLab = lazy(() => import('./components/StrategyLab'));
const FnoTerminal = lazy(() => import('./components/fno/FnoTerminal'));
const ScreenerTerminal = lazy(() => import('./components/fundamentals/ScreenerTerminal'));
const ReplayBar = lazy(() => import('./components/replay/ReplayBar'));
const AICopilotDrawer = lazy(() => import('./components/AICopilotDrawer'));
const NewsScreenerStation = lazy(() => import('./components/NewsScreenerStation'));

export default function App() {
  // Restored from storage only if it carries a session token; validated against /api/auth/me below
  const theme = useTheme();
  const [currentUser, setCurrentUser] = useState(() => loadStoredUser());

  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false);
  const [convertingGuest, setConvertingGuest] = useState(null);

  const [activeSymbol, setActiveSymbol] = useState('RELIANCE');
  const [isStrategyLabOpen, setIsStrategyLabOpen] = useState(false);
  const [isAICopilotOpen, setIsAICopilotOpen] = useState(false);
  const [isNewsScreenerOpen, setIsNewsScreenerOpen] = useState(false);
  const [selectedNewsArticle, setSelectedNewsArticle] = useState(null);
  const [bottomActiveTab, setBottomActiveTab] = useState('positions');
  const [highlightRequest, setHighlightRequest] = useState(null);
  const [timeframe, setTimeframe] = useState('5m');
  const [candles, setCandles] = useState([]);
  const [watchlist, setWatchlist] = useState([]);
  const [ticks, setTicks] = useState({});
  const [portfolio, setPortfolio] = useState({
    cash_balance: 1000000.0,
    invested_value: 0.0,
    current_value: 0.0,
    total_portfolio_value: 1000000.0,
    realized_pnl: 0.0,
    unrealized_pnl: 0.0,
    total_pnl: 0.0,
    total_charges_paid: 0.0,
    positions: [],
  });
  const [orders, setOrders] = useState([]);
  const [trades, setTrades] = useState([]);
  const [marketStatus, setMarketStatus] = useState({ is_open: false, ist_time: '' });
  const [liveIstTime, setLiveIstTime] = useState('');

  // Dynamic layout dimensions (TradingView-style resizable chart height and watchlist width)
  const [watchlistWidth, setWatchlistWidth] = useState(() => {
    try {
      const saved = localStorage.getItem('layout_watchlist_width');
      if (saved) return Number(saved);
    } catch (e) {}
    return 320;
  });

  const [bottomPanelHeight, setBottomPanelHeight] = useState(() => {
    try {
      const saved = localStorage.getItem('layout_bottom_panel_height');
      if (saved) return Number(saved);
    } catch (e) {}
    return 240;
  });

  const isResizingWidthRef = useRef(false);
  const isResizingHeightRef = useRef(false);

  // Resize handlers
  const handleStartResizeWidth = (e) => {
    e.preventDefault();
    isResizingWidthRef.current = true;
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';

    const onMouseMove = (moveEvent) => {
      if (!isResizingWidthRef.current) return;
      const newWidth = window.innerWidth - moveEvent.clientX;
      if (newWidth >= 220 && newWidth <= 600) {
        setWatchlistWidth(newWidth);
        try {
          localStorage.setItem('layout_watchlist_width', String(newWidth));
        } catch (err) {}
      }
    };

    const onMouseUp = () => {
      isResizingWidthRef.current = false;
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('mouseup', onMouseUp);
    };

    window.addEventListener('mousemove', onMouseMove);
    window.addEventListener('mouseup', onMouseUp);
  };

  const handleStartResizeHeight = (e) => {
    e.preventDefault();
    isResizingHeightRef.current = true;
    document.body.style.cursor = 'row-resize';
    document.body.style.userSelect = 'none';

    const onMouseMove = (moveEvent) => {
      if (!isResizingHeightRef.current) return;
      const newHeight = window.innerHeight - moveEvent.clientY;
      if (newHeight >= 100 && newHeight <= window.innerHeight * 0.75) {
        setBottomPanelHeight(newHeight);
        try {
          localStorage.setItem('layout_bottom_panel_height', String(newHeight));
        } catch (err) {}
      }
    };

    const onMouseUp = () => {
      isResizingHeightRef.current = false;
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('mouseup', onMouseUp);
    };

    window.addEventListener('mousemove', onMouseMove);
    window.addEventListener('mouseup', onMouseUp);
  };

  // Live ticking IST clock (Asia/Kolkata)
  useEffect(() => {
    const updateTime = () => {
      const now = new Date();
      const istString = now.toLocaleTimeString('en-IN', {
        timeZone: 'Asia/Kolkata',
        hour12: false,
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
      });
      const dateString = now.toLocaleDateString('en-IN', {
        timeZone: 'Asia/Kolkata',
        day: '2-digit',
        month: 'short',
        year: 'numeric',
      });
      setLiveIstTime(`${istString} IST (${dateString})`);
    };
    updateTime();
    const interval = setInterval(updateTime, 1000);
    return () => clearInterval(interval);
  }, []);

  // Indian indices (NIFTY 50, BANK NIFTY, SENSEX ...) can be charted but never traded
  const [indexSymbols, setIndexSymbols] = useState(() => new Set(['NIFTY50', 'BANKNIFTY', 'SENSEX', 'FINNIFTY', 'INDIAVIX']));
  useEffect(() => {
    apiFetch('/api/market/indices', { auth: false })
      .then((list) => Array.isArray(list) && setIndexSymbols(new Set(list.map((i) => i.symbol))))
      .catch(() => {});
  }, []);

  // Strategy alerts: feed (toasts + bell), manager modal and chart signal markers
  const [isAlertsOpen, setIsAlertsOpen] = useState(false); // false | 'alerts' | 'price' | 'log' | 'notify'
  const [signalMarkers, setSignalMarkers] = useState(null);
  const refreshAfterAlertOrderRef = useRef(null);
  const alertFeed = useAlertFeed(currentUser, () => refreshAfterAlertOrderRef.current?.());
  const showSignalsOnChart = (prev) => {
    if (!prev) return;
    setSignalMarkers(prev);
    setActiveSymbol(prev.symbol);
    if (['1m', '5m', '15m', '1h', '1d'].includes(prev.interval)) setTimeframe(prev.interval);
  };

  // Modal State
  const [isFnoOpen, setIsFnoOpen] = useState(false);
  const [screenerFor, setScreenerFor] = useState(null); // null closed, '' screener, 'SYM' company page
  // Bar replay: snapshot of the loaded candles, revealed up to idx (phase 'select' = choosing the start)
  const isMobile = useIsMobile();
  const [mobileView, setMobileView] = useState('chart'); // phones only: chart | watchlist | positions
  const [mobileMenu, setMobileMenu] = useState(false);
  const cbMobileSelect = useCallback((sym) => { setActiveSymbol(sym); setMobileView('chart'); }, []);
  const [replay, setReplay] = useState(null);
  const startReplay = useCallback(() => {
    if (!candles || candles.length < 60) return;
    const full = [...candles].sort((a, b) => a.time - b.time);
    setReplay({ full, idx: Math.floor(full.length * 0.6), phase: 'select', key: Date.now() });
  }, [candles]);
  useEffect(() => { setReplay(null); }, [activeSymbol, timeframe]);
  const replayCandles = useMemo(() => (replay ? replay.full.slice(0, replay.idx + 1) : null), [replay]);
  useEffect(() => {
    const onKey = (e) => {
      if (e.altKey && (e.key === 'a' || e.key === 'A') && !/INPUT|TEXTAREA|SELECT/.test(e.target?.tagName || '')) {
        e.preventDefault();
        setIsAlertsOpen('price');
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
  const [isAddFundsOpen, setIsAddFundsOpen] = useState(false);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [modalAction, setModalAction] = useState('BUY');
  const [modalProductType, setModalProductType] = useState('CNC');
  const [modalQuantity, setModalQuantity] = useState(10);

  const wsRef = useRef(null);

  // Auth success handler
  const handleAuthSuccess = (userData) => {
    storeUser(userData);
    setCurrentUser(userData);
    setIsAuthModalOpen(false);
    setConvertingGuest(null);
  };

  // Logout handler
  const handleLogout = () => {
    storeUser(null);
    setCurrentUser(null);
    setTrades([]);
    setOrders([]);
    setIsAuthModalOpen(true);
  };

  // Expired / revoked session anywhere in the app → back to the login screen
  useEffect(() => {
    const onUnauthorized = () => {
      storeUser(null);
      setCurrentUser(null);
    };
    window.addEventListener('stockgpt:unauthorized', onUnauthorized);
    return () => window.removeEventListener('stockgpt:unauthorized', onUnauthorized);
  }, []);

  // Validate the stored session once on load and refresh the profile
  useEffect(() => {
    if (!currentUser?.token) return;
    apiFetch('/api/auth/me')
      .then((d) => {
        const merged = { ...currentUser, ...d.user, token: currentUser.token };
        storeUser(merged);
        setCurrentUser(merged);
      })
      .catch(() => { /* 401 handled globally; network errors keep the session */ });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 1. Fetch Initial Data (all user data is scoped by the session token)
  const fetchWatchlist = async () => {
    if (!currentUser) return;
    try {
      setWatchlist(await apiFetch('/api/watchlist'));
    } catch (e) {
      console.error('Failed to fetch watchlist:', e.message);
    }
  };

  const fetchPortfolio = async () => {
    if (!currentUser) return;
    try {
      setPortfolio(await apiFetch('/api/portfolio'));
    } catch (e) {
      console.error('Failed to fetch portfolio:', e.message);
    }
  };

  const fetchOrders = async () => {
    if (!currentUser) return;
    try {
      setOrders(await apiFetch('/api/orders'));
    } catch (e) {
      console.error('Failed to fetch orders:', e.message);
    }
  };

  const fetchTrades = async () => {
    if (!currentUser) return;
    try {
      setTrades(await apiFetch('/api/trades?scope=all'));
    } catch (e) {
      console.error('Failed to fetch trades:', e.message);
    }
  };

  const fetchMarketStatus = async () => {
    try {
      const res = await fetch(`${API_BASE_URL}/api/market/status`);
      const data = await res.json();
      setMarketStatus(data);
    } catch (e) {
      console.error('Failed to fetch market status:', e);
    }
  };

  // Candles: per symbol+timeframe client cache, so switching timeframe paints instantly from memory while a fresh
  // copy loads in the background. A sequence number drops responses for a symbol/timeframe you've left
  // (otherwise a slow 1m reply could land after you switched to 5m and overwrite the chart).
  const CANDLE_PERIOD = { '1m': '7d', '5m': '60d', '15m': '60d', '1h': '730d', '2h': '730d', '4h': '730d', '1d': '5y' };
  const candleCacheRef = useRef(new Map());          // `${sym}|${tf}` -> { candles, at }
  const candleReqRef = useRef(0);
  const viewRef = useRef({ sym: activeSymbol, tf: timeframe });
  viewRef.current = { sym: activeSymbol, tf: timeframe };

  const loadCandles = useCallback(async (sym, tf) => {
    const res = await fetch(`${API_BASE_URL}/api/market/candles/${sym}?interval=${tf}&period=${CANDLE_PERIOD[tf] || '5d'}`);
    const data = await res.json();
    if (!data?.candles?.length) return null;
    const cache = candleCacheRef.current;
    cache.set(`${sym}|${tf}`, { candles: data.candles, at: Date.now() });
    if (cache.size > 40) cache.delete(cache.keys().next().value);   // bound memory (oldest first)
    return data.candles;
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const fetchCandles = useCallback(async (sym, tf, { background = false } = {}) => {
    const seq = ++candleReqRef.current;
    const hit = candleCacheRef.current.get(`${sym}|${tf}`);
    if (hit && !background) setCandles(hit.candles);              // instant paint from memory
    try {
      const fresh = await loadCandles(sym, tf);
      // Ignore if the user has moved on, or a newer request for this view already answered
      if (!fresh || seq !== candleReqRef.current) return;
      if (viewRef.current.sym !== sym || viewRef.current.tf !== tf) return;
      setCandles((prev) => {
        if (prev.length === fresh.length && prev.length && prev[prev.length - 1].time === fresh[fresh.length - 1].time
            && prev[prev.length - 1].close === fresh[fresh.length - 1].close) return prev;   // unchanged: no re-render
        return fresh;
      });
    } catch (e) {
      console.error('Failed to fetch candles:', e);
    }
  }, [loadCandles]);

  useEffect(() => {
    fetchWatchlist();
    fetchPortfolio();
    fetchOrders();
    fetchTrades();
    fetchMarketStatus();
    // eslint-disable-next-line react-hooks/exhaustive-deps

    // Periodically sync market status so open/closed transitions reflect immediately
    const statusInterval = setInterval(fetchMarketStatus, 15000);
    return () => clearInterval(statusInterval);
  }, [currentUser?.id, currentUser?.token]);

  useEffect(() => {
    fetchCandles(activeSymbol, timeframe);
  }, [activeSymbol, timeframe, fetchCandles]);

  // Preload the other timeframes for this symbol once the chart is up, one at a time when the browser is idle,
  // so the next timeframe switch shows candles immediately.
  useEffect(() => {
    let cancelled = false;
    const order = ['5m', '1m', '15m', '1d', '1h', '4h', '2h'].filter((t) => t !== timeframe);
    const idle = window.requestIdleCallback || ((fn) => setTimeout(fn, 400));
    const run = async () => {
      for (const tf of order) {
        if (cancelled) return;
        const hit = candleCacheRef.current.get(`${activeSymbol}|${tf}`);
        if (hit && Date.now() - hit.at < 60000) continue;
        try { await loadCandles(activeSymbol, tf); } catch { /* best effort */ }
        await new Promise((r) => idle(r));
      }
    };
    const t = setTimeout(run, 1500);
    return () => { cancelled = true; clearTimeout(t); };
  }, [activeSymbol, timeframe, loadCandles]);

  // While the market is open, quietly refresh the visible candles so closed bars and indicators stay exact
  useEffect(() => {
    if (!marketStatus.is_open) return undefined;
    const id = setInterval(() => {
      if (document.visibilityState === 'visible') fetchCandles(activeSymbol, timeframe, { background: true });
    }, 30000);
    return () => clearInterval(id);
  }, [marketStatus.is_open, activeSymbol, timeframe, fetchCandles]);

  // 2. WebSocket Real-Time Stream
  // One persistent socket with exponential-backoff reconnect; subscriptions are updated in place.
  const marketStatusRef = useRef(marketStatus);
  marketStatusRef.current = marketStatus;
  const subscribedSymbols = useMemo(() => {
    const syms = new Set(watchlist.map((w) => w.symbol));
    syms.add(activeSymbol);
    (portfolio.positions || []).forEach((pos) => syms.add(pos.symbol));
    return Array.from(syms).sort();
  }, [watchlist, activeSymbol, portfolio.positions]);
  const subscribedRef = useRef(subscribedSymbols);
  subscribedRef.current = subscribedSymbols;
  const subsKey = subscribedSymbols.join(',');
  const lastSentSubsRef = useRef([]);
  // Always call the latest fetchers (they close over the current user)
  const refreshTradingRef = useRef(null);
  refreshTradingRef.current = () => {
    fetchPortfolio();
    fetchOrders();
    fetchTrades();
  };

  // Tick batching: incoming quotes are buffered and applied together on a 250 ms cadence
  const tickBufferRef = useRef({});
  const tickFlushTimerRef = useRef(null);
  const scheduleTickFlush = () => {
    if (tickFlushTimerRef.current) return;
    tickFlushTimerRef.current = setTimeout(() => {
      tickFlushTimerRef.current = null;
      const buf = tickBufferRef.current;
      tickBufferRef.current = {};
      const syms = Object.keys(buf);
      if (!syms.length) return;
      // When the market is closed keep prices frozen, but accept the first snapshot of a newly opened symbol
      const closed = marketStatusRef.current && marketStatusRef.current.is_open === false;
      setTicks((prev) => {
        let next = null;
        for (const sym of syms) {
          if (closed && prev[sym]) continue;
          const t = buf[sym];
          const p = prev[sym];
          if (p && p.ltp === t.ltp && p.change === t.change && p.volume === t.volume) continue;  // nothing changed
          if (!next) next = { ...prev };
          next[sym] = t;
        }
        return next || prev;
      });
    }, 250);
  };

  useEffect(() => {
    let ws;
    let disposed = false;
    let retryTimer = null;
    let attempts = 0;

    const connectWs = () => {
      if (disposed) return;
      ws = new WebSocket(`${WS_BASE_URL}/ws/market-data`);
      wsRef.current = ws;

      ws.onopen = () => {
        attempts = 0;
        lastSentSubsRef.current = subscribedRef.current;
        ws.send(JSON.stringify({ action: 'SUBSCRIBE', symbols: subscribedRef.current }));
      };

      ws.onmessage = (event) => {
        try {
          const payload = JSON.parse(event.data);
          if (payload.type === 'MARKET_STATUS' && payload.data) {
            setMarketStatus((prev) => ({
              ...prev,
              is_open: payload.data.is_open,
              status: payload.data.status,
            }));
          } else if ((payload.type === 'TICK' || payload.type === 'TICKS') && payload.data) {
            // Buffer ticks and flush at most ~4x/second: one React update for many symbols instead of one per tick
            const list = payload.type === 'TICKS' ? payload.data : [payload.data];
            list.forEach((t) => { if (t && t.symbol) tickBufferRef.current[t.symbol] = t; });
            scheduleTickFlush();
          } else if (payload.type === 'ORDERS_TRIGGERED') {
            // A bracket Stoploss or Target price was hit in the market and auto-executed!
            refreshTradingRef.current?.();
          }
        } catch (err) {
          console.error('WebSocket parse error:', err);
        }
      };

      ws.onclose = () => {
        if (disposed) return;
        attempts += 1;
        const delay = Math.min(30000, 1500 * 2 ** Math.min(attempts, 5));
        retryTimer = setTimeout(connectWs, delay);
      };
    };

    connectWs();

    return () => {
      disposed = true;
      clearTimeout(retryTimer);
      if (ws) ws.close();
    };
  }, []);

  // Keep the live socket's subscriptions in sync without reconnecting
  useEffect(() => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    const prev = lastSentSubsRef.current;
    const removed = prev.filter((s) => !subscribedSymbols.includes(s));
    if (removed.length) ws.send(JSON.stringify({ action: 'UNSUBSCRIBE', symbols: removed }));
    ws.send(JSON.stringify({ action: 'SUBSCRIBE', symbols: subscribedSymbols }));
    lastSentSubsRef.current = subscribedSymbols;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [subsKey]);

  // Active Symbol quote & tick
  const activeTick = ticks[activeSymbol] || watchlist.find((w) => w.symbol === activeSymbol) || {
    ltp: 1000.0,
    change: 0.0,
    change_percent: 0.0,
    high: 1000.0,
    low: 1000.0,
    open: 1000.0,
  };
  const isActiveIndex = indexSymbols.has(activeSymbol) || Boolean(activeTick.is_index);
  const priceUnit = isActiveIndex ? '' : '₹';

  // Dynamic Real-Time Position & Portfolio MTM Computation
  // Recalculates dynamically every time a candle/tick moves for any holding!
  const livePositions = useMemo(() => {
    return (portfolio.positions || []).map((pos) => {
      const liveTick = ticks[pos.symbol];
      const liveLtp = liveTick ? liveTick.ltp : pos.ltp;
      const prevClose = pos.prev_close || liveTick?.prev_close;
      const dayChange = prevClose ? Math.round((liveLtp - prevClose) * pos.quantity * 100) / 100 : pos.day_change;
      const currentValue = liveLtp * pos.quantity;
      const unrealizedPnl = currentValue - pos.invested_value;
      const pnlPercentage = pos.invested_value > 0
        ? parseFloat(((unrealizedPnl / pos.invested_value) * 100).toFixed(2))
        : 0.0;

      return {
        ...pos,
        day_change: dayChange,
        ltp: liveLtp,
        current_value: currentValue,
        unrealized_pnl: unrealizedPnl,
        pnl_percentage: pnlPercentage,
      };
    });
  }, [portfolio.positions, ticks]);

  const livePortfolio = useMemo(() => {
    let totalInvested = 0;
    let totalCurrent = 0;
    let totalUnrealized = 0;

    livePositions.forEach((pos) => {
      totalInvested += pos.invested_value;
      totalCurrent += pos.current_value;
      totalUnrealized += pos.unrealized_pnl;
    });

    const totalPortfolioValue = portfolio.cash_balance + totalCurrent;
    const totalPnl = (portfolio.realized_pnl || 0) + totalUnrealized;

    return {
      ...portfolio,
      invested_value: totalInvested,
      current_value: totalCurrent,
      unrealized_pnl: totalUnrealized,
      total_portfolio_value: totalPortfolioValue,
      total_pnl: totalPnl,
      positions: livePositions,
    };
  }, [portfolio, livePositions]);

  const handleAddSymbol = async (sym) => {
    try {
      await apiFetch('/api/watchlist', { method: 'POST', body: { symbol: sym, name: sym } });
      fetchWatchlist();
    } catch (e) {
      alert(e.message || `Failed to add ${sym}`);
    }
  };

  const handleRemoveSymbol = async (id) => {
    try {
      await apiFetch(`/api/watchlist/${id}`, { method: 'DELETE' });
      fetchWatchlist();
    } catch (e) {
      console.error(e.message);
    }
  };

  const [notice, setNotice] = useState(null);
  const showNotice = (msg) => {
    if (!msg) return;
    setNotice({ msg, id: Date.now() });
    setTimeout(() => setNotice((n) => (n && Date.now() - n.id >= 6500 ? null : n)), 7000);
  };
  const handleOrderPlaced = (order, message) => {
    fetchPortfolio();
    fetchOrders();
    fetchTrades();
    showNotice(message);
  };

  const handleResetPortfolio = async () => {
    if (window.confirm('Reset your virtual cash and close all positions? Your trade history and journal are kept.')) {
      try {
        await apiFetch('/api/portfolio/reset', { method: 'POST' });
      } catch (e) {
        alert(e.message);
        return;
      }
      fetchPortfolio();
      fetchOrders();
      fetchTrades();
    }
  };

  // An alert placed a paper order: refresh portfolio, orders and trades
  refreshAfterAlertOrderRef.current = () => { fetchPortfolio(); fetchOrders(); fetchTrades(); };

  const isProfit = livePortfolio.total_pnl >= 0;

  // Stable callbacks (identity never changes) so memoised panels skip re-rendering on every price tick
  const latestRef = useRef({});
  latestRef.current = { fetchOrders, fetchPortfolio, fetchTrades, showNotice };
  const cbHighlight = useCallback((pattern) => setHighlightRequest({ pattern, timestamp: Date.now() }), []);
  const cbOrderChanged = useCallback(() => { latestRef.current.fetchOrders(); latestRef.current.fetchPortfolio(); }, []);
  const cbJournalSaved = useCallback(() => latestRef.current.fetchTrades(), []);
  const cbNotice = useCallback((m) => latestRef.current.showNotice(m), []);
  const cbTabChange = useCallback((tab) => setBottomActiveTab(tab), []);
  const cbSelectSymbol = useCallback((sym) => setActiveSymbol(sym), []);
  const cbCloseNews = useCallback(() => setIsNewsScreenerOpen(false), []);
  const cbOpenArticle = useCallback((article) => setSelectedNewsArticle(article), []);
  const cbExitPosition = useCallback((pos) => {
    setActiveSymbol(pos.symbol);
    setModalAction('SELL');
    setModalProductType(pos.product_type);
    setModalQuantity(pos.quantity);
    setIsModalOpen(true);
  }, []);


  return (
    <div className="flex flex-col h-screen w-screen overflow-hidden bg-dark-900 select-none">
      {/* Top Navigation Bar */}
      <ServerStatusBanner
        onReady={() => {
          fetchWatchlist();
          fetchPortfolio();
          fetchOrders();
          fetchTrades();
          fetchMarketStatus();
          fetchCandles(activeSymbol, timeframe);
        }}
      />
      <header className="phone-header h-14 bg-dark-800 border-b border-slate-800 px-4 flex items-center justify-between shrink-0">
        <div className="flex items-center gap-4">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-lg bg-blue-600 flex items-center justify-center font-black text-white text-base shadow-lg shadow-blue-900/50">
              S
            </div>
            <div>
              <span className="font-bold text-sm tracking-tight text-white">STOCKGPT</span>
              <span className="hide-on-phone text-[10px] text-blue-400 font-mono ml-1.5 uppercase font-semibold">NSE Paper Trading</span>
            </div>
          </div>

          <div className="hide-on-phone h-5 w-px bg-slate-800" />

          {/* Market Status & Live IST Time Indicator */}
          <div className="flex items-center gap-2">
            <span
              className={`w-2 h-2 rounded-full ${
                marketStatus.is_open ? 'bg-emerald-500 animate-pulse' : 'bg-rose-500'
              }`}
            />
            <span className={`text-xs font-mono font-semibold ${
              marketStatus.is_open ? 'text-emerald-400' : 'text-rose-400'
            }`}>
              {marketStatus.is_open ? 'NSE OPEN' : 'MARKET CLOSED'}
            </span>
            <div className="hide-on-phone flex items-center gap-1.5 bg-dark-900 border border-slate-700/80 px-2 py-0.5 rounded text-[11px] font-mono text-cyan-300">
              <Clock size={12} className="text-cyan-400" />
              <span>{liveIstTime || marketStatus.ist_time || 'IST'}</span>
            </div>
          </div>
        </div>

        {/* Right Section: Portfolio Metrics + Action Controls + User Profile */}
        <div className="flex items-center gap-3">
          {/* Subtle Institutional Portfolio Metrics Strip */}
          <div className="hidden sm:flex items-center bg-dark-900/90 border border-slate-800/80 rounded-lg px-3 py-1 gap-3.5 shadow-sm">
            {/* Cash Balance + top-up */}
            <div className="flex items-center gap-1.5">
              <div
                className="text-right"
                title={`Cash ₹${(portfolio.cash_balance || 0).toLocaleString('en-IN', { minimumFractionDigits: 2 })}\nBlocked ₹${(portfolio.blocked_margin || 0).toLocaleString('en-IN', { minimumFractionDigits: 2 })} (open buy orders + F&O margin)\nAvailable to trade ₹${(portfolio.available_cash ?? portfolio.cash_balance ?? 0).toLocaleString('en-IN', { minimumFractionDigits: 2 })}`}
              >
                <div className="text-[9px] text-slate-400 uppercase tracking-wider font-medium">Cash</div>
                <div className="font-mono text-xs font-semibold text-slate-200">
                  ₹{livePortfolio.cash_balance.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                </div>
                {(portfolio.blocked_margin || 0) > 0 && (
                  <div className="font-mono text-[9px] leading-tight text-amber-300">
                    ₹{portfolio.blocked_margin.toLocaleString('en-IN', { maximumFractionDigits: 0 })} blocked
                  </div>
                )}
              </div>
              <button
                onClick={() => setIsAddFundsOpen(true)}
                title="Add paper cash (keeps all trades)"
                aria-label="Add paper cash"
                className="w-5 h-5 rounded-md bg-emerald-600/20 hover:bg-emerald-600/40 border border-emerald-500/40 text-emerald-300 flex items-center justify-center transition-colors"
              >
                <Plus size={12} />
              </button>
            </div>

            {/* Invested */}
            <div className="text-right hidden md:block">
              <div className="text-[9px] text-slate-400 uppercase tracking-wider font-medium">Invested</div>
              <div className="font-mono text-xs font-medium text-slate-400">
                ₹{livePortfolio.invested_value.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
              </div>
            </div>

            {/* Portfolio MTM */}
            <div className="text-right">
              <div className="text-[9px] text-slate-400 uppercase tracking-wider font-medium">Portfolio</div>
              <div className="font-mono text-xs font-semibold text-white">
                ₹{livePortfolio.total_portfolio_value.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
              </div>
            </div>

            {/* Subtle Divider */}
            <div className="h-5 w-px bg-slate-800" />

            {/* Total PnL Badge - Sleek, subtle, high-contrast dark chip */}
            <div className={`flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs font-mono font-semibold transition-all ${
              isProfit
                ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 shadow-sm shadow-emerald-950/20'
                : 'bg-rose-500/10 text-rose-400 border border-rose-500/20 shadow-sm shadow-rose-950/20'
            }`}>
              {isProfit ? <TrendingUp size={13} className="text-emerald-400 shrink-0" /> : <TrendingDown size={13} className="text-rose-400 shrink-0" />}
              <div className="flex items-center gap-1">
                <span className="text-[10px] uppercase font-sans font-medium text-slate-400 mr-0.5">PnL</span>
                <span>{isProfit ? '+' : ''}₹{livePortfolio.total_pnl.toFixed(2)}</span>
                {livePortfolio.invested_value > 0 && (
                  <span className="text-[10px] font-normal opacity-85 ml-0.5">
                    ({isProfit ? '+' : ''}{((livePortfolio.total_pnl / livePortfolio.invested_value) * 100).toFixed(2)}%)
                  </span>
                )}
              </div>
            </div>

            {/* Reset Portfolio */}
            <button
              onClick={handleResetPortfolio}
              title="Reset Portfolio Balance"
              className="p-1 text-slate-400 hover:text-slate-200 hover:bg-slate-800 rounded transition-colors"
            >
              <RefreshCw size={12} />
            </button>
          </div>

          {/* Action Tools Cluster: AI Copilot, Strategy Lab, News Screener */}
          <div className="flex items-center gap-2">
            {/* Light / dark theme toggle */}
            <button
              onClick={toggleTheme}
              className="p-2 bg-dark-900/90 hover:bg-slate-800 text-slate-300 hover:text-amber-300 border border-slate-700/70 hover:border-amber-500/40 rounded-lg transition-all"
              title={theme === 'light' ? 'Switch to dark mode' : 'Switch to light mode'}
              aria-label={theme === 'light' ? 'Switch to dark mode' : 'Switch to light mode'}
            >
              {theme === 'light' ? <Moon size={14} /> : <Sun size={14} />}
            </button>
            {/* Strategy alerts bell */}
            <button
              onClick={() => setIsAlertsOpen(true)}
              className="relative p-2 bg-dark-900/90 hover:bg-slate-800 text-slate-300 hover:text-amber-300 border border-slate-700/70 hover:border-amber-500/40 rounded-lg transition-all"
              title="Strategy alerts"
              aria-label={`Strategy alerts${alertFeed.unread ? `, ${alertFeed.unread} unread` : ''}`}
            >
              <Bell size={14} />
              {alertFeed.unread > 0 && (
                <span className="absolute -top-1.5 -right-1.5 min-w-[16px] h-4 px-1 rounded-full bg-amber-500 text-amber-950 text-[9px] font-black flex items-center justify-center">
                  {alertFeed.unread > 99 ? '99+' : alertFeed.unread}
                </span>
              )}
            </button>
            <button
              onClick={() => setIsAICopilotOpen((prev) => !prev)}
              className={`hide-on-phone flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all ${
                isAICopilotOpen
                  ? 'bg-indigo-600/20 text-indigo-300 border border-indigo-500/50 shadow-sm ring-1 ring-indigo-500/40 font-semibold'
                  : 'bg-dark-900/90 hover:bg-slate-800 text-slate-300 hover:text-white border border-slate-700/70 hover:border-indigo-500/40'
              }`}
              title="Toggle AI Quantitative Copilot (Gemini)"
            >
              <Sparkles size={13} className={isAICopilotOpen ? 'text-indigo-400 animate-spin' : 'text-indigo-400'} />
              <span className="font-sans">AI Copilot</span>
            </button>

            <button
              onClick={() => setIsFnoOpen(true)}
              className="hide-on-phone flex items-center gap-1.5 px-3 py-1.5 bg-dark-900/90 hover:bg-slate-800 text-slate-300 hover:text-white border border-slate-700/70 hover:border-violet-500/40 rounded-lg text-xs font-medium transition-all"
              title="F&O: option chain, Greeks, strategy payoff and options paper trading"
            >
              <Layers size={13} className="text-violet-400" />
              <span className="font-sans">F&amp;O</span>
            </button>

            <button
              onClick={() => setScreenerFor('')}
              className="hide-on-phone flex items-center gap-1.5 px-3 py-1.5 bg-dark-900/90 hover:bg-slate-800 text-slate-300 hover:text-white border border-slate-700/70 hover:border-emerald-500/40 rounded-lg text-xs font-medium transition-all"
              title="Fundamentals and stock screener: P/E, ROE, ROCE, financials, shareholding"
            >
              <Filter size={13} className="text-emerald-400" />
              <span className="hidden lg:inline font-sans">Screener</span>
            </button>

            <button
              onClick={() => setIsStrategyLabOpen(true)}
              className="hide-on-phone flex items-center gap-1.5 px-3 py-1.5 bg-dark-900/90 hover:bg-slate-800 text-slate-300 hover:text-white border border-slate-700/70 hover:border-sky-500/40 rounded-lg text-xs font-medium transition-all"
              title="Open Strategy Backtesting Lab"
            >
              <Activity size={13} className="text-sky-400" />
              <span className="hidden lg:inline">Strategy Lab</span>
            </button>

            <button
              onClick={() => setIsNewsScreenerOpen(true)}
              className="hide-on-phone flex items-center gap-1.5 px-3 py-1.5 bg-dark-900/90 hover:bg-slate-800 text-slate-300 hover:text-white border border-slate-700/70 hover:border-cyan-500/40 rounded-lg text-xs font-medium transition-all relative group"
              title="Open Real-Time Financial News, Global Macro & Corporate Watch"
            >
              <Newspaper size={13} className="text-cyan-400" />
              <span className="hidden md:inline">News Screener</span>
              <span className="w-1.5 h-1.5 rounded-full bg-cyan-400/80 animate-pulse ml-0.5" />
            </button>
          </div>

          <div className="h-5 w-px bg-slate-800 hidden sm:block" />

          {/* User Profile & Auth Trigger */}
          {currentUser ? (
            <div className="flex items-center gap-2">
              <div className="flex items-center gap-2 bg-dark-900 border border-slate-700/80 px-2.5 py-1 rounded-lg">
                <div className={`w-6 h-6 rounded-full flex items-center justify-center font-bold text-[11px] text-white ${
                  currentUser.is_guest ? 'bg-amber-600' : 'bg-emerald-600'
                }`}>
                  {currentUser.username.substring(0, 2).toUpperCase()}
                </div>
                <div className="hidden sm:block text-left">
                  <div className="text-xs font-semibold text-white leading-none">
                    {currentUser.username}
                  </div>
                  <div className="text-[9px] font-mono leading-none mt-0.5 text-slate-400">
                    {currentUser.is_guest ? 'Guest Session' : 'Registered Trader'}
                  </div>
                </div>
              </div>

              {currentUser.is_guest && (
                <button
                  onClick={() => {
                    setConvertingGuest(currentUser.username);
                    setIsAuthModalOpen(true);
                  }}
                  className="hidden md:flex items-center gap-1 px-2.5 py-1 bg-amber-500/10 hover:bg-amber-500/20 text-amber-400 border border-amber-500/30 rounded-lg text-[11px] font-semibold transition-colors"
                  title="Save current progress and create permanent account"
                >
                  <Sparkles size={12} />
                  <span>Save Progress</span>
                </button>
              )}

              <button
                onClick={handleLogout}
                className="p-1.5 text-slate-400 hover:text-rose-400 hover:bg-slate-800 rounded-lg transition-colors"
                title="Log out or switch account"
              >
                <LogOut size={15} />
              </button>
            </div>
          ) : (
            <button
              onClick={() => setIsAuthModalOpen(true)}
              className="flex items-center gap-1.5 px-3 py-1.5 bg-blue-600 hover:bg-blue-500 text-white rounded-lg text-xs font-semibold shadow-md shadow-blue-900/40 transition-all"
            >
              <UserIcon size={14} />
              <span>Sign In / Sign Up</span>
            </button>
          )}
        </div>
      </header>

      {/* Top Critical Breaking News Marquee */}
      <CriticalNewsMarquee
        onSelectNews={(article) => setSelectedNewsArticle(article)}
        onSelectSymbol={cbSelectSymbol}
      />

      {/* Main Workspace */}
      <div className="flex-1 flex overflow-hidden">
        {/* Left / Center Trading Station */}
        <div className={`flex-1 flex flex-col overflow-hidden min-w-0 ${isMobile && mobileView === 'watchlist' ? 'hidden' : ''}`}>
          {/* Active Stock Details & Controls Header */}
          <div className={`phone-wrap h-12 bg-dark-800 border-b border-slate-800 px-4 flex items-center justify-between shrink-0 ${isMobile && mobileView === 'positions' ? 'hidden' : ''}`}>
            <div className="flex items-center gap-4">
              {/* Quick Symbol Switcher with Autocomplete */}
              <div className="w-52">
                <StockSearchAutocomplete
                  value={activeSymbol}
                  onChange={(sym) => {}}
                  onSelect={(item) => setActiveSymbol(item.symbol)}
                  placeholder="Switch stock..."
                />
              </div>

              <div>
                {isActiveIndex ? (
                  <span className="text-[10px] font-mono text-amber-400 bg-amber-500/10 border border-amber-500/30 px-1.5 py-0.5 rounded" title="Indices can be charted, watched, backtested and analysed, but not traded">
                    INDEX · VIEW ONLY
                  </span>
                ) : (
                  <span className="text-[10px] text-slate-500 font-mono">NSE EQ</span>
                )}
              </div>

              <div className="flex items-center gap-2">
                <span className="font-mono font-bold text-lg text-white">
                  {priceUnit}{activeTick.ltp?.toFixed(2)}
                </span>
                <span className={`text-xs font-mono font-semibold flex items-center ${
                  activeTick.change >= 0 ? 'text-trade-green' : 'text-trade-red'
                }`}>
                  {activeTick.change >= 0 ? '+' : ''}{activeTick.change?.toFixed(2)} ({activeTick.change >= 0 ? '+' : ''}{activeTick.change_percent?.toFixed(2)}%)
                </span>
                {currentUser && (
                  <button onClick={() => setIsAlertsOpen('price')} title="Add price alert (Alt+A)" aria-label="Add price alert"
                    className="p-1 rounded text-slate-500 hover:text-amber-300 hover:bg-slate-800 transition-colors">
                    <BellPlus size={14} />
                  </button>
                )}
              </div>

              {/* Day High / Low / Open */}
              <div className="hidden xl:flex items-center gap-4 text-xs font-mono text-slate-400 ml-4 border-l border-slate-800 pl-4">
                <span>O: <strong className="text-slate-200">{priceUnit}{activeTick.open?.toFixed(2)}</strong></span>
                <span>H: <strong className="text-slate-200">{priceUnit}{activeTick.high?.toFixed(2)}</strong></span>
                <span>L: <strong className="text-slate-200">{priceUnit}{activeTick.low?.toFixed(2)}</strong></span>
              </div>
            </div>

            {/* Timeframe Switcher & Buy/Sell Action Buttons */}
            <div className="flex items-center gap-3">
              {/* Timeframe Buttons */}
              <div className="flex bg-dark-900 p-0.5 rounded-lg border border-slate-700">
                {['1m', '5m', '15m', '1h', '2h', '4h', '1d'].map((tf) => (
                  <button
                    key={tf}
                    onClick={() => setTimeframe(tf)}
                    className={`px-2.5 py-1 text-xs font-mono rounded font-medium transition-colors ${
                      timeframe === tf ? 'bg-blue-600 text-white' : 'text-slate-400 hover:text-white'
                    }`}
                  >
                    {tf.toUpperCase()}
                  </button>
                ))}
              </div>
              <button
                onClick={() => (replay ? setReplay(null) : startReplay())}
                disabled={!replay && (!candles || candles.length < 60)}
                title="Bar replay: hide the future, step through past candles and practice trading"
                className={`flex items-center gap-1 px-2 py-1.5 rounded-lg border text-xs font-medium transition-colors disabled:opacity-40 ${replay ? 'border-sky-500/60 bg-sky-600/20 text-sky-300' : 'border-slate-700 bg-dark-900 text-slate-300 hover:text-white hover:border-sky-500/40'}`}
              >
                <History size={13} className="text-sky-400" />
                <span className="hidden xl:inline">Replay</span>
              </button>

              {/* Quick Trade Triggers */}
              <div className="flex gap-2" title={isActiveIndex ? `${activeSymbol} is an index — it can't be bought or sold. Trade its constituent stocks instead.` : undefined}>
                <button
                  disabled={isActiveIndex}
                  onClick={() => {
                    if (isActiveIndex) return;
                    setModalAction('BUY');
                    setModalProductType('CNC');
                    setModalQuantity(10);
                    setIsModalOpen(true);
                  }}
                  className="bg-trade-green hover:bg-emerald-600 text-white font-bold text-xs px-4 py-1.5 rounded-lg shadow-md shadow-emerald-950/40 flex items-center gap-1 transition-all disabled:opacity-35 disabled:cursor-not-allowed disabled:hover:bg-trade-green"
                >
                  <ArrowUpRight size={14} /> BUY
                </button>
                <button
                  disabled={isActiveIndex}
                  onClick={() => {
                    if (isActiveIndex) return;
                    setModalAction('SELL');
                    // Check if user has an open position in activeSymbol to default to its product and quantity
                    const existingPos = (portfolio.positions || []).find((p) => p.symbol === activeSymbol);
                    if (existingPos) {
                      setModalProductType(existingPos.product_type);
                      setModalQuantity(existingPos.quantity);
                    } else {
                      setModalProductType('CNC');
                      setModalQuantity(10);
                    }
                    setIsModalOpen(true);
                  }}
                  className="bg-trade-red hover:bg-rose-600 text-white font-bold text-xs px-4 py-1.5 rounded-lg shadow-md shadow-rose-950/40 flex items-center gap-1 transition-all disabled:opacity-35 disabled:cursor-not-allowed disabled:hover:bg-trade-red"
                >
                  <ArrowDownRight size={14} /> SELL
                </button>
              </div>
            </div>
          </div>

          {/* Interactive Dynamic Chart Station */}
          <div className={`flex-1 w-full bg-dark-800 relative min-h-[200px] overflow-hidden ${isMobile && mobileView === 'positions' ? 'hidden' : ''}`}>
            <InteractiveChartStation
              symbol={activeSymbol}
              candles={replayCandles || candles}
              currentTick={replay ? null : activeTick}
              isMarketOpen={replay ? false : marketStatus.is_open}
              fitKey={replay?.key ?? null}
              timeframe={timeframe}
              onTimeframeChange={setTimeframe}
              highlightRequest={highlightRequest}
              signalMarkers={signalMarkers}
            />

            {replay && (
              <Suspense fallback={null}>
                <ReplayBar replay={replay} setReplay={setReplay} timeframe={timeframe} symbol={activeSymbol} />
              </Suspense>
            )}

            {/* Strategy signals overlay chip */}
            {signalMarkers && signalMarkers.symbol === activeSymbol && (
              <div className="absolute top-12 left-14 z-20 flex items-center gap-2 bg-dark-900/90 border border-amber-500/40 rounded-lg px-2.5 py-1 text-[11px] text-amber-200 shadow-lg">
                <Bell size={11} />
                <span className="font-semibold">{signalMarkers.strategy}</span>
                <span className="text-slate-400 font-mono">{signalMarkers.interval} · {signalMarkers.signals?.length || 0} signals</span>
                <button onClick={() => setSignalMarkers(null)} className="text-slate-400 hover:text-white ml-1" aria-label="Hide signals">✕</button>
              </div>
            )}

            {/* AI Copilot Resizable Floating Window */}
            {isAICopilotOpen && (
              <Suspense fallback={null}>
                <AICopilotDrawer
                  symbol={activeSymbol}
                  timeframe={timeframe}
                  candles={candles}
                  isOpen={isAICopilotOpen}
                  onClose={() => setIsAICopilotOpen(false)}
                  onHighlightPattern={(pattern) => {
                    setHighlightRequest({ pattern, timestamp: Date.now() });
                  }}
                  onDockToBottom={() => {
                    setIsAICopilotOpen(false);
                    setBottomActiveTab('copilot');
                    if (bottomPanelHeight < 280) {
                      setBottomPanelHeight(320);
                    }
                  }}
                />
              </Suspense>
            )}
          </div>

          {/* Horizontal Drag Resize Bar between Chart & Positions (TradingView-style) */}
          <div
            onMouseDown={handleStartResizeHeight}
            className="hide-on-phone h-1.5 bg-slate-800/80 hover:bg-blue-500 cursor-row-resize shrink-0 transition-colors flex items-center justify-center group"
            title="Drag to resize Chart and Positions"
          >
            <div className="w-10 h-0.5 bg-slate-600 group-hover:bg-white rounded-full transition-colors" />
          </div>

          {/* Bottom Positions & Orders Panel with dynamic height */}
          <div
            style={isMobile ? undefined : { height: `${bottomPanelHeight}px` }}
            className={isMobile ? (mobileView === 'positions' ? 'flex-1 min-h-0 overflow-hidden' : 'hidden') : 'shrink-0 overflow-hidden'}
          >
            <PositionsPanel
              positions={livePositions}
              orders={orders}
              trades={trades}
              activeTabOverride={bottomActiveTab}
              onTabChange={cbTabChange}
              symbol={activeSymbol}
              timeframe={timeframe}
              candles={candles}
              onHighlightPattern={cbHighlight}
              onOrderCancelled={cbOrderChanged}
              onJournalSaved={cbJournalSaved}
              onNotice={cbNotice}
              onExitPosition={cbExitPosition}
            />
          </div>
        </div>

        {/* Vertical Drag Resize Bar between Trading Station & Watchlist (TradingView-style) */}
        <div
          onMouseDown={handleStartResizeWidth}
          className="hide-on-phone w-1.5 bg-slate-800/80 hover:bg-blue-500 cursor-col-resize shrink-0 transition-colors flex items-center justify-center group"
          title="Drag left/right to resize Watchlist"
        >
          <div className="h-10 w-0.5 bg-slate-600 group-hover:bg-white rounded-full transition-colors" />
        </div>

        {/* Right Watchlist Sidebar (Dynamic Width, shifted to Right like TradingView) */}
        <div
          style={isMobile ? undefined : { width: `${watchlistWidth}px` }}
          className={isMobile ? (mobileView === 'watchlist' ? 'flex-1 w-full h-full bg-dark-800 overflow-hidden' : 'hidden') : 'shrink-0 h-full border-l border-slate-800 bg-dark-800 overflow-hidden'}
        >
          <Watchlist
            activeSymbol={activeSymbol}
            onSelectSymbol={isMobile ? cbMobileSelect : setActiveSymbol}
            ticks={ticks}
            backendWatchlist={watchlist}
          />
        </div>
      </div>

      {isMobile && (
        <MobileNav
          view={mobileView}
          setView={setMobileView}
          menuOpen={mobileMenu}
          setMenuOpen={setMobileMenu}
          positionsCount={livePositions.length}
          actions={{
            copilot: () => setIsAICopilotOpen(true),
            fno: () => setIsFnoOpen(true),
            screener: () => setScreenerFor(''),
            strategy: () => setIsStrategyLabOpen(true),
            alerts: () => setIsAlertsOpen('price'),
            news: () => setIsNewsScreenerOpen(true),
            analytics: () => { setMobileView('positions'); cbTabChange('analytics'); },
          }}
        />
      )}

      {/* Order Execution Modal */}
      <OrderModal
        isOpen={isModalOpen && !isActiveIndex}
        onClose={() => setIsModalOpen(false)}
        symbol={activeSymbol}
        currentPrice={activeTick.ltp || 1000}
        cashBalance={portfolio.available_cash ?? portfolio.cash_balance}
        marketOpen={marketStatus.is_open !== false}
        misCutoffPassed={!!portfolio.mis_cutoff_passed}
        defaultAction={modalAction}
        initialProductType={modalProductType}
        initialQuantity={modalQuantity}
        userPositions={portfolio.positions || []}
        onOrderPlaced={handleOrderPlaced}
      />

      {/* Add paper cash (keeps every trade, position and journal entry) */}
      <AddFundsModal
        isOpen={isAddFundsOpen && !!currentUser}
        onClose={() => setIsAddFundsOpen(false)}
        cashBalance={portfolio.cash_balance}
        onAdded={() => fetchPortfolio()}
      />

      {/* Auth Modal (Login / Sign Up / Continue as Guest) */}
      <AuthModal
        isOpen={!currentUser || isAuthModalOpen}
        onAuthSuccess={handleAuthSuccess}
        guestUsernameToConvert={convertingGuest}
        onClose={currentUser ? () => {
          setIsAuthModalOpen(false);
          setConvertingGuest(null);
        } : null}
      />

      {/* Strategy Backtesting Lab Modal */}
      {isStrategyLabOpen && (
        <Suspense fallback={null}>
          <StrategyLab
            activeSymbol={activeSymbol}
            onClose={() => setIsStrategyLabOpen(false)}
            onShowSignals={(prev) => { showSignalsOnChart(prev); setIsStrategyLabOpen(false); }}
            onAlertCreated={() => {}}
          />
        </Suspense>
      )}

      {/* F&O options terminal */}
      {isFnoOpen && (
        <Suspense fallback={null}>
          <FnoTerminal
            onClose={() => setIsFnoOpen(false)}
            isLoggedIn={!!currentUser}
            marketOpen={marketStatus.is_open !== false}
            onTraded={() => { fetchPortfolio(); }}
          />
        </Suspense>
      )}

      {/* Fundamentals + screener */}
      {screenerFor !== null && (
        <Suspense fallback={null}>
          <ScreenerTerminal
            initialSymbol={screenerFor || undefined}
            onClose={() => setScreenerFor(null)}
            onOpenChart={(sym) => { setActiveSymbol(sym); setScreenerFor(null); }}
          />
        </Suspense>
      )}

      {/* Strategy alerts manager + log */}
      {isAlertsOpen && (
        <AlertsCenter
          initialTab={typeof isAlertsOpen === 'string' ? isAlertsOpen : 'alerts'}
          symbol={activeSymbol}
          ltp={activeTick?.ltp}
          onClose={() => setIsAlertsOpen(false)}
          events={alertFeed.events}
          onMarkRead={alertFeed.markRead}
          onShowOnChart={showSignalsOnChart}
          onOpenStrategyLab={() => { setIsAlertsOpen(false); setIsStrategyLabOpen(true); }}
        />
      )}

      {/* Order / broker confirmation */}
      {notice && (
        <div className="fixed bottom-4 left-1/2 -translate-x-1/2 z-[80] max-w-md w-[calc(100vw-2rem)] bg-dark-800 border border-blue-500/50 text-slate-100 text-xs rounded-xl shadow-2xl px-4 py-3 flex items-start gap-2" role="status">
          <span className="text-blue-400 font-bold">✓</span>
          <span className="flex-1 leading-relaxed">{notice.msg}</span>
          <button onClick={() => setNotice(null)} className="text-slate-400 hover:text-white" aria-label="Dismiss">✕</button>
        </div>
      )}

      {/* Live alert toasts */}
      <div className="fixed bottom-4 right-4 z-[80] flex flex-col gap-2 w-80 max-w-[calc(100vw-2rem)] pointer-events-none" aria-live="assertive">
        {alertFeed.toasts.map((t) => {
          const up = t.action === 'BUY' || t.action === 'BUY_TO_COVER' || t.action === 'CROSS_UP';
          return (
            <div key={t.id} className={`pointer-events-auto rounded-xl border p-3 shadow-2xl backdrop-blur-md ${up ? 'bg-emerald-950/95 border-emerald-500/60' : 'bg-rose-950/95 border-rose-500/60'}`}>
              <div className="flex items-center gap-2">
                <Bell size={13} className={up ? 'text-emerald-300' : 'text-rose-300'} />
                <span className={`text-xs font-black ${up ? 'text-emerald-200' : 'text-rose-200'}`}>{t.price_alert_id ? 'PRICE ALERT' : t.action.replace(/_/g, ' ')} {t.symbol}</span>
                <span className="text-xs font-mono text-white">@ {t.price}</span>
                <button onClick={() => alertFeed.dismiss(t.id)} className="ml-auto text-slate-400 hover:text-white text-xs" aria-label="Dismiss">✕</button>
              </div>
              <div className="mt-1 text-[11px] text-slate-200 leading-snug">{t.message}</div>
              {t.order_status && <div className="mt-1 text-[10px] font-mono text-amber-200">Paper: {t.order_status}</div>}
              <button onClick={() => { setActiveSymbol(t.symbol); alertFeed.dismiss(t.id); }} className="mt-1.5 text-[10px] text-sky-300 hover:text-sky-200 underline">Open {t.symbol} chart</button>
            </div>
          );
        })}
      </div>

      {/* Real-Time Financial News & Intelligence Screener Station */}
      {isNewsScreenerOpen && (
        <Suspense fallback={null}>
          <NewsScreenerStation
            isOpen={isNewsScreenerOpen}
            onClose={cbCloseNews}
            onSelectSymbol={cbSelectSymbol}
            onOpenArticleDetail={cbOpenArticle}
          />
        </Suspense>
      )}

      {/* Deep News Article Insight Modal */}
      <NewsDetailModal
        article={selectedNewsArticle}
        onClose={() => setSelectedNewsArticle(null)}
        onSelectSymbol={cbSelectSymbol}
      />
    </div>
  );
}
