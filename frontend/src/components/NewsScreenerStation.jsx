import React, { useState, useEffect } from 'react';
import {
  X,
  Newspaper,
  Globe,
  Calendar,
  Flame,
  Search,
  Filter,
  ExternalLink,
  ChevronRight,
  TrendingUp,
  TrendingDown,
  RefreshCw,
  Clock,
  Layers,
  Zap,
  CheckCircle2,
  AlertCircle
} from 'lucide-react';
import { API_BASE_URL } from '../config';

/**
 * Colour theme by sentiment strength.
 * Very bullish / very bearish = bullish/bearish story with HIGH/CRITICAL impact or P0/P1 priority -> full green/red card.
 * Plain bullish / bearish -> neutral card with a coloured left edge. Neutral / mixed -> unchanged.
 */
export function newsTone(item) {
  const strong = ['CRITICAL', 'HIGH'].includes(item?.impact) || ['P0', 'P1'].includes(item?.priority);
  const s = item?.sentiment;
  if (s === 'BULLISH' && strong) {
    return {
      card: 'bg-gradient-to-br from-emerald-950/90 via-emerald-950/50 to-dark-800/90 border-emerald-500/70 hover:border-emerald-300 shadow-lg shadow-emerald-950/50 ring-1 ring-emerald-500/20',
      title: 'text-emerald-50 group-hover:text-emerald-200',
      badge: 'bg-emerald-500 text-emerald-950',
      label: 'VERY BULLISH',
    };
  }
  if (s === 'BEARISH' && strong) {
    return {
      card: 'bg-gradient-to-br from-rose-950/90 via-rose-950/50 to-dark-800/90 border-rose-500/70 hover:border-rose-300 shadow-lg shadow-rose-950/50 ring-1 ring-rose-500/20',
      title: 'text-rose-50 group-hover:text-rose-200',
      badge: 'bg-rose-500 text-rose-950',
      label: 'VERY BEARISH',
    };
  }
  if (s === 'BULLISH') {
    return { card: 'bg-dark-800/90 border-slate-700/70 border-l-4 border-l-emerald-500/80 hover:border-emerald-500/50', title: 'text-white group-hover:text-emerald-300', badge: null, label: null };
  }
  if (s === 'BEARISH') {
    return { card: 'bg-dark-800/90 border-slate-700/70 border-l-4 border-l-rose-500/80 hover:border-rose-500/50', title: 'text-white group-hover:text-rose-300', badge: null, label: null };
  }
  return { card: 'bg-dark-800/90 border-slate-700/70 hover:border-cyan-500/50', title: 'text-white group-hover:text-cyan-300', badge: null, label: null };
}

function ToneBadge({ tone }) {
  if (!tone.label) return null;
  return (
    <span className={`px-1.5 py-0.5 rounded text-[9px] font-black tracking-wider ${tone.badge} animate-pulse`}>
      {tone.label === 'VERY BULLISH' ? '▲▲' : '▼▼'} {tone.label}
    </span>
  );
}

export default function NewsScreenerStation({ isOpen, onClose, onSelectSymbol, onOpenArticleDetail }) {
  const [sectorOptions, setSectorOptions] = useState([
    'ALL', 'Banking & Financials', 'Information Technology', 'Automobile', 'Energy, Oil & Gas',
    'Pharmaceuticals & Healthcare', 'Metals & Mining', 'Geopolitics & Commodities', 'Broad Market'
  ]);
  useEffect(() => {
    // Keep filters in sync with the classifier's labels (a mismatch previously made filters return nothing)
    fetch(`${API_BASE_URL}/api/news/sectors`)
      .then((r) => (r.ok ? r.json() : null))
      .then((list) => { if (Array.isArray(list) && list.length) setSectorOptions(list); })
      .catch(() => {});
  }, []);
  const [activeTab, setActiveTab] = useState('india'); // 'india', 'global', 'feed', 'earnings', 'stock'
  const [indiaNews, setIndiaNews] = useState([]);
  const [globalNews, setGlobalNews] = useState([]);
  const [liveFeed, setLiveFeed] = useState([]);
  const [earnings, setEarnings] = useState([]);

  // Stock News Finder states
  const [stockSearchQuery, setStockSearchQuery] = useState('');
  const [stockSuggestions, setStockSuggestions] = useState([]);
  const [isStockSuggestionsOpen, setIsStockSuggestionsOpen] = useState(false);
  const [selectedStockData, setSelectedStockData] = useState(null); // Stock search response payload
  const [isStockNewsLoading, setIsStockNewsLoading] = useState(false);
  const [stockNewsError, setStockNewsError] = useState(null);
  const [stockDateFilter, setStockDateFilter] = useState('ALL'); // ALL, 24H, 7D, 30D
  const [stockPriorityFilter, setStockPriorityFilter] = useState('ALL'); // ALL, P0, P1, P2
  const [stockSentimentFilter, setStockSentimentFilter] = useState('ALL'); // ALL, BULLISH, BEARISH, NEUTRAL
  const [stockPage, setStockPage] = useState(1);

  // Filters for Market Intelligence
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedSector, setSelectedSector] = useState('ALL');
  const [selectedPriority, setSelectedPriority] = useState('ALL'); // ALL, P0, P1, P2
  const [selectedSentiment, setSelectedSentiment] = useState('ALL'); // ALL, BULLISH, BEARISH, NEUTRAL

  // Live Feed Controls
  const [isFeedAutoRefreshing, setIsFeedAutoRefreshing] = useState(true);
  const [feedCategoryFilter, setFeedCategoryFilter] = useState('ALL');

  const [selectedEarningsEvent, setSelectedEarningsEvent] = useState(null);
  const [isLoading, setIsLoading] = useState(false);

  const handleStockAutocomplete = async (text) => {
    setStockSearchQuery(text);
    if (!text || text.trim().length === 0) {
      setStockSuggestions([]);
      setIsStockSuggestionsOpen(false);
      return;
    }
    try {
      const res = await fetch(`${API_BASE_URL}/api/news/stock-autocomplete?query=${encodeURIComponent(text)}&limit=8`);
      if (res.ok) {
        const data = await res.json();
        setStockSuggestions(data);
        setIsStockSuggestionsOpen(true);
      }
    } catch (e) {
      console.error('Autocomplete error:', e);
    }
  };

  const executeStockSearch = async (queryText, page = 1) => {
    const q = queryText || stockSearchQuery;
    if (!q || !q.trim()) return;
    setIsStockNewsLoading(true);
    setStockNewsError(null);
    setIsStockSuggestionsOpen(false);
    setActiveTab('stock');
    setStockPage(page);

    let fromDate = null;
    const now = new Date();
    if (stockDateFilter === '24H') {
      const d = new Date(now.getTime() - 24 * 60 * 60 * 1000);
      fromDate = d.toISOString().split('T')[0];
    } else if (stockDateFilter === '7D') {
      const d = new Date(now.getTime() - 7 * 24 * 60 * 60 * 1000);
      fromDate = d.toISOString().split('T')[0];
    } else if (stockDateFilter === '30D') {
      const d = new Date(now.getTime() - 30 * 24 * 60 * 60 * 1000);
      fromDate = d.toISOString().split('T')[0];
    }

    let url = `${API_BASE_URL}/api/news/stock-search?symbol=${encodeURIComponent(q.trim())}&page=${page}&limit=20`;
    if (fromDate) url += `&from_date=${fromDate}`;
    if (stockPriorityFilter !== 'ALL') url += `&priority=${stockPriorityFilter}`;
    if (stockSentimentFilter !== 'ALL') url += `&sentiment=${stockSentimentFilter}`;

    try {
      const res = await fetch(url);
      const data = await res.json();
      if (!res.ok) {
        setStockNewsError(data.detail || data.error || 'Failed to search stock news');
        setSelectedStockData(null);
      } else {
        setSelectedStockData(data);
      }
    } catch (e) {
      setStockNewsError('Network error while searching stock news');
    } finally {
      setIsStockNewsLoading(false);
    }
  };

  const fetchAllData = async () => {
    setIsLoading(true);
    try {
      const [resIndia, resGlobal, resFeed, resEarnings] = await Promise.all([
        fetch(`${API_BASE_URL}/api/news/india`),
        fetch(`${API_BASE_URL}/api/news/global`),
        fetch(`${API_BASE_URL}/api/news/feed?limit=60`),
        fetch(`${API_BASE_URL}/api/earnings/upcoming`)
      ]);

      if (resIndia.ok) setIndiaNews(await resIndia.json());
      if (resGlobal.ok) setGlobalNews(await resGlobal.json());
      if (resFeed.ok) setLiveFeed(await resFeed.json());
      if (resEarnings.ok) setEarnings(await resEarnings.json());
    } catch (e) {
      console.error('Failed to fetch news data:', e);
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    if (isOpen) {
      fetchAllData();
    }
  }, [isOpen]);

  // Live feed auto-refresh polling every 30 seconds if active
  useEffect(() => {
    if (!isOpen || !isFeedAutoRefreshing) return;
    const interval = setInterval(async () => {
      try {
        const res = await fetch(`${API_BASE_URL}/api/news/feed?limit=60`);
        if (res.ok) setLiveFeed(await res.json());
      } catch (e) {
        // silent background polling
      }
    }, 30000);
    return () => clearInterval(interval);
  }, [isOpen, isFeedAutoRefreshing]);

  if (!isOpen) return null;

  // Filtered Market Intelligence news
  const filteredIndiaNews = indiaNews.filter((item) => {
    const matchesSearch =
      item.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
      item.summary.toLowerCase().includes(searchQuery.toLowerCase()) ||
      (item.sector && item.sector.toLowerCase().includes(searchQuery.toLowerCase())) ||
      (item.symbols && item.symbols.some(s => s.toLowerCase().includes(searchQuery.toLowerCase())));
    const matchesSector = selectedSector === 'ALL' || item.sector === selectedSector;
    const matchesPriority = selectedPriority === 'ALL' || item.priority === selectedPriority;
    const matchesSentiment = selectedSentiment === 'ALL' || item.sentiment === selectedSentiment;
    return matchesSearch && matchesSector && matchesPriority && matchesSentiment;
  });

  // Filtered Global news
  const filteredGlobalNews = globalNews.filter((item) => {
    return (
      item.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
      item.summary.toLowerCase().includes(searchQuery.toLowerCase()) ||
      (item.affected_assets && item.affected_assets.toLowerCase().includes(searchQuery.toLowerCase()))
    );
  });

  // Filtered Live Feed news
  const filteredLiveFeed = liveFeed.filter((item) => {
    const matchesSearch =
      item.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
      item.summary.toLowerCase().includes(searchQuery.toLowerCase()) ||
      item.source.toLowerCase().includes(searchQuery.toLowerCase());
    const matchesCategory = feedCategoryFilter === 'ALL' || item.section === feedCategoryFilter;
    return matchesSearch && matchesCategory;
  });

  const sectorsList = sectorOptions;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-md p-2 sm:p-6">
      <div className="bg-dark-900 border border-slate-700/80 rounded-2xl w-full max-w-6xl h-[92vh] shadow-2xl flex flex-col overflow-hidden">
        {/* Terminal Header */}
        <div className="h-14 bg-dark-800 border-b border-slate-800 px-5 flex items-center justify-between shrink-0">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 rounded-lg bg-gradient-to-tr from-cyan-600 to-blue-600 flex items-center justify-center text-white shadow-lg shadow-cyan-900/40">
              <Newspaper size={18} />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="font-bold text-sm text-white tracking-wide">Live Financial News & Intelligence</h1>
                <span className="text-[10px] bg-cyan-500/20 text-cyan-400 px-1.5 py-0.2 rounded font-mono font-semibold uppercase">
                  Real-Time Wire
                </span>
              </div>
              <div className="text-[10px] font-mono text-slate-400">
                Institutional Screener • Indian Equities • Macro War & Central Banks • Corporate Watch
              </div>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <button
              onClick={fetchAllData}
              disabled={isLoading}
              className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 hover:text-white transition-colors flex items-center gap-1 text-xs"
              title="Refresh live feeds"
            >
              <RefreshCw size={14} className={isLoading ? 'animate-spin' : ''} />
              <span className="hidden sm:inline">Refresh</span>
            </button>

            <button
              onClick={onClose}
              className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition-colors"
            >
              <X size={18} />
            </button>
          </div>
        </div>

        {/* Tab Selection Navigation */}
        <div className="bg-dark-950/70 border-b border-slate-800 px-5 flex items-center justify-between shrink-0">
          <div className="flex gap-2">
            <button
              onClick={() => setActiveTab('india')}
              className={`py-3 px-3.5 text-xs font-semibold flex items-center gap-2 border-b-2 transition-colors ${
                activeTab === 'india'
                  ? 'border-cyan-500 text-cyan-400 bg-cyan-500/10'
                  : 'border-transparent text-slate-400 hover:text-slate-200'
              }`}
            >
              <span className="text-base leading-none">🇮🇳</span>
              <span>Indian Stock Screener ({indiaNews.length})</span>
            </button>

            <button
              onClick={() => setActiveTab('global')}
              className={`py-3 px-3.5 text-xs font-semibold flex items-center gap-2 border-b-2 transition-colors ${
                activeTab === 'global'
                  ? 'border-cyan-500 text-cyan-400 bg-cyan-500/10'
                  : 'border-transparent text-slate-400 hover:text-slate-200'
              }`}
            >
              <Globe size={15} />
              <span>Global Macro & Geopolitics ({globalNews.length})</span>
            </button>

            <button
              onClick={() => setActiveTab('feed')}
              className={`py-3 px-3.5 text-xs font-semibold flex items-center gap-2 border-b-2 transition-colors ${
                activeTab === 'feed'
                  ? 'border-cyan-500 text-cyan-400 bg-cyan-500/10'
                  : 'border-transparent text-slate-400 hover:text-slate-200'
              }`}
            >
              <Zap size={15} className="text-amber-400" />
              <span>Live News Feed ({liveFeed.length})</span>
            </button>

            <button
              onClick={() => setActiveTab('earnings')}
              className={`py-3 px-3.5 text-xs font-semibold flex items-center gap-2 border-b-2 transition-colors ${
                activeTab === 'earnings'
                  ? 'border-cyan-500 text-cyan-400 bg-cyan-500/10'
                  : 'border-transparent text-slate-400 hover:text-slate-200'
              }`}
            >
              <Calendar size={15} />
              <span>Earnings Watch ({earnings.length})</span>
            </button>

            <button
              onClick={() => setActiveTab('stock')}
              className={`py-3 px-3.5 text-xs font-semibold flex items-center gap-2 border-b-2 transition-colors ${
                activeTab === 'stock'
                  ? 'border-cyan-500 text-cyan-400 bg-cyan-500/10'
                  : 'border-transparent text-slate-400 hover:text-slate-200'
              }`}
            >
              <Search size={15} className="text-cyan-400" />
              <span>Stock News Finder</span>
              {selectedStockData && selectedStockData.company && (
                <span className="px-1.5 py-0.2 rounded text-[10px] bg-cyan-950 text-cyan-300 font-mono border border-cyan-800/60">
                  {selectedStockData.company.symbol}
                </span>
              )}
            </button>
          </div>

          {/* Stock Search Input with Autocomplete Dropdown */}
          <div className="relative w-72 md:w-80">
            <div className="relative flex items-center">
              <Search size={14} className="absolute left-2.5 text-slate-400 pointer-events-none" />
              <input
                type="text"
                value={stockSearchQuery}
                onChange={(e) => handleStockAutocomplete(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    executeStockSearch(stockSearchQuery, 1);
                  }
                }}
                onFocus={() => {
                  if (stockSuggestions.length > 0) setIsStockSuggestionsOpen(true);
                }}
                placeholder="Search stock (e.g. TCS, 532540, Infosys)..."
                className="w-full bg-dark-900 border border-slate-700/80 rounded-lg pl-8 pr-16 py-1.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-cyan-500 shadow-inner"
              />
              {stockSearchQuery && (
                <button
                  onClick={() => {
                    setStockSearchQuery('');
                    setStockSuggestions([]);
                    setIsStockSuggestionsOpen(false);
                  }}
                  className="absolute right-14 text-slate-500 hover:text-white p-0.5"
                  title="Clear search"
                >
                  <X size={12} />
                </button>
              )}
              <button
                onClick={() => executeStockSearch(stockSearchQuery, 1)}
                className="absolute right-1 px-2 py-0.5 rounded bg-cyan-600 hover:bg-cyan-500 text-white text-[11px] font-semibold transition-colors"
              >
                Search
              </button>
            </div>

            {/* Autocomplete Dropdown Menu */}
            {isStockSuggestionsOpen && stockSuggestions.length > 0 && (
              <div className="absolute left-0 right-0 top-full mt-1.5 bg-dark-900 border border-slate-700 rounded-xl shadow-2xl z-50 overflow-hidden divide-y divide-slate-800/80">
                <div className="px-3 py-1.5 text-[10px] uppercase font-mono text-slate-400 bg-dark-950/80 flex items-center justify-between">
                  <span>Matching Companies</span>
                  <span>Select to search news</span>
                </div>
                <div className="max-h-60 overflow-y-auto">
                  {stockSuggestions.map((sug) => (
                    <button
                      key={sug.symbol}
                      onClick={() => {
                        setStockSearchQuery(sug.symbol);
                        executeStockSearch(sug.symbol, 1);
                      }}
                      className="w-full px-3 py-2 text-left hover:bg-slate-800/90 flex items-center justify-between transition-colors group"
                    >
                      <div className="min-w-0 pr-2">
                        <div className="flex items-center gap-1.5">
                          <span className="font-mono text-xs font-bold text-white group-hover:text-cyan-400">
                            {sug.symbol}
                          </span>
                          {sug.bse_code && (
                            <span className="text-[10px] font-mono px-1.5 py-0.2 rounded bg-slate-800 text-slate-400">
                              BSE: {sug.bse_code}
                            </span>
                          )}
                        </div>
                        <div className="text-[11px] text-slate-300 truncate mt-0.5">
                          {sug.company_name}
                        </div>
                      </div>
                      <div className="shrink-0 text-right">
                        <span className="text-[10px] px-2 py-0.5 rounded-full bg-cyan-950/60 text-cyan-300 border border-cyan-800/50">
                          {sug.sector}
                        </span>
                      </div>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Content Tabs Area */}
        <div className="flex-1 overflow-y-auto p-4 sm:p-5">
          {/* 1. Indian Markets News Tab */}
          {activeTab === 'india' && (
            <div className="space-y-4">
              {/* Sector, Priority & Sentiment Filter Chips */}
              <div className="space-y-2">
                <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar pb-1">
                  <span className="text-[10px] text-slate-500 font-mono mr-1">Sector:</span>
                  {sectorsList.map((sec) => (
                    <button
                      key={sec}
                      onClick={() => setSelectedSector(sec)}
                      className={`whitespace-nowrap px-2.5 py-1 rounded-lg text-[11px] font-medium transition-colors ${
                        selectedSector === sec
                          ? 'bg-cyan-600 text-white font-semibold shadow-md shadow-cyan-900/40'
                          : 'bg-dark-800 text-slate-400 hover:text-white border border-slate-700'
                      }`}
                    >
                      {sec}
                    </button>
                  ))}
                </div>

                <div className="flex items-center justify-between text-xs font-mono">
                  <div className="flex items-center gap-1.5">
                    <span className="text-[10px] text-slate-500 mr-1">Priority:</span>
                    {['ALL', 'P0', 'P1', 'P2'].map((p) => (
                      <button
                        key={p}
                        onClick={() => setSelectedPriority(p)}
                        className={`px-2 py-0.5 rounded text-[10px] font-bold transition-colors ${
                          selectedPriority === p
                            ? 'bg-rose-600 text-white'
                            : 'bg-dark-800 text-slate-400 hover:text-white border border-slate-700'
                        }`}
                      >
                        {p}
                      </button>
                    ))}
                  </div>

                  <div className="flex items-center gap-1.5">
                    <span className="text-[10px] text-slate-500 mr-1">Sentiment:</span>
                    {['ALL', 'BULLISH', 'BEARISH', 'NEUTRAL'].map((s) => (
                      <button
                        key={s}
                        onClick={() => setSelectedSentiment(s)}
                        className={`px-2 py-0.5 rounded text-[10px] font-bold transition-colors ${
                          selectedSentiment === s
                            ? 'bg-cyan-600 text-white'
                            : 'bg-dark-800 text-slate-400 hover:text-white border border-slate-700'
                        }`}
                      >
                        {s}
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              {/* News Grid */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
                {filteredIndiaNews.map((item) => { const tone = newsTone(item); return (
                  <div
                    key={item.id}
                    onClick={() => onOpenArticleDetail && onOpenArticleDetail(item)}
                    className={`${tone.card} hover:brightness-110 border rounded-xl p-4 cursor-pointer transition-all flex flex-col justify-between group shadow-md`}
                  >
                    <div>
                      {/* Top Badges */}
                      <div className="flex items-center justify-between mb-2">
                        <div className="flex items-center gap-1.5">
                          <span
                            className={`px-2 py-0.5 rounded text-[10px] font-mono font-bold uppercase ${
                              item.impact === 'CRITICAL'
                                ? 'bg-rose-950 text-rose-300 border border-rose-700/60'
                                : 'bg-amber-950 text-amber-300 border border-amber-700/60'
                            }`}
                          >
                            {item.impact}
                          </span>
                          <span className="text-[10px] font-mono text-cyan-400 bg-cyan-950/60 border border-cyan-800/60 px-2 py-0.5 rounded">
                            {item.sector}
                          </span>
                          <ToneBadge tone={tone} />
                        </div>

                        <div className="flex items-center gap-1 text-[10px] font-mono">
                          {item.sentiment === 'BULLISH' ? (
                            <span className="text-emerald-400 flex items-center gap-0.5">
                              <TrendingUp size={11} /> Bullish
                            </span>
                          ) : item.sentiment === 'BEARISH' ? (
                            <span className="text-rose-400 flex items-center gap-0.5">
                              <TrendingDown size={11} /> Bearish
                            </span>
                          ) : (
                            <span className="text-slate-400">Neutral</span>
                          )}
                        </div>
                      </div>

                      {/* Title */}
                      <h3 className={`text-sm font-bold ${tone.title} transition-colors leading-snug`}>
                        {item.title}
                      </h3>

                      {/* Summary */}
                      <p className="text-xs text-slate-300 mt-2 line-clamp-2 leading-relaxed">
                        {item.summary}
                      </p>
                    </div>

                    {/* Bottom Metadata & Tickers */}
                    <div className="mt-3 pt-2.5 border-t border-slate-700/60 flex items-center justify-between text-[11px] font-mono">
                      <div className="flex items-center gap-1">
                        {item.tickers && item.tickers.length > 0 ? (
                          item.tickers.slice(0, 3).map((sym) => (
                            <button
                              key={sym}
                              onClick={(e) => {
                                e.stopPropagation();
                                onSelectSymbol && onSelectSymbol(sym);
                                onClose();
                              }}
                              className="bg-blue-950/80 hover:bg-blue-600 text-blue-300 hover:text-white border border-blue-700/60 px-1.5 py-0.2 rounded font-bold transition-colors"
                              title={`View chart for ${sym}`}
                            >
                              ${sym}
                            </button>
                          ))
                        ) : (
                          <span className="text-slate-500">{item.source}</span>
                        )}
                      </div>

                      <div className="flex items-center gap-1 text-slate-400 group-hover:text-cyan-400 transition-colors">
                        <span>Deep Analysis</span>
                        <ChevronRight size={13} />
                      </div>
                    </div>
                  </div>
                ); })}
              </div>
            </div>
          )}

          {/* 2. Global Macro & Geopolitics Tab */}
          {activeTab === 'global' && (
            <div className="space-y-4">
              <div className="flex items-center justify-between bg-dark-950/60 p-3 rounded-xl border border-slate-800 text-xs">
                <span className="text-slate-300">
                  Global Central Banks (Fed/ECB/RBI), Geopolitics, Tariffs, Crude Oil & Gold Macro Wires.
                </span>
                <span className="font-mono text-cyan-400">Cross-Asset Impact</span>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
                {filteredGlobalNews.map((item) => { const tone = newsTone(item); return (
                  <div
                    key={item.id}
                    onClick={() => onOpenArticleDetail && onOpenArticleDetail(item)}
                    className={`${tone.card} hover:brightness-110 border rounded-xl p-4 cursor-pointer transition-all flex flex-col justify-between group shadow-md`}
                  >
                    <div>
                      <div className="flex items-center justify-between mb-2">
                        <div className="flex items-center gap-1.5">
                          <span
                            className={`px-2 py-0.5 rounded text-[10px] font-mono font-bold uppercase ${
                              item.impact === 'CRITICAL'
                                ? 'bg-rose-950 text-rose-300 border border-rose-700/60'
                                : 'bg-indigo-950 text-indigo-300 border border-indigo-700/60'
                            }`}
                          >
                            {item.impact} MACRO
                          </span>
                          <span className="text-[10px] font-mono text-indigo-300 bg-indigo-950/60 border border-indigo-800/60 px-2 py-0.5 rounded">
                            {item.affected_assets || 'Global Assets'}
                          </span>
                          <ToneBadge tone={tone} />
                        </div>
                        <span className="text-[10px] font-mono text-slate-400">{item.published_at}</span>
                      </div>

                      <h3 className={`text-sm font-bold ${tone.title} transition-colors leading-snug`}>
                        {item.title}
                      </h3>

                      <p className="text-xs text-slate-300 mt-2 line-clamp-2 leading-relaxed">
                        {item.summary}
                      </p>
                    </div>

                    <div className="mt-3 pt-2.5 border-t border-slate-700/60 flex items-center justify-between text-[11px] font-mono">
                      <span className="text-slate-400">{item.source}</span>
                      <div className="flex items-center gap-1 text-slate-400 group-hover:text-indigo-400 transition-colors">
                        <span>Macro Insights</span>
                        <ChevronRight size={13} />
                      </div>
                    </div>
                  </div>
                ); })}
              </div>
            </div>
          )}

          {/* 3. Live News Feed (Continuous chronological stream) */}
          {activeTab === 'feed' && (
            <div className="space-y-4">
              {/* Controls strip */}
              <div className="flex flex-col sm:flex-row sm:items-center justify-between bg-dark-950/60 p-3 rounded-xl border border-slate-800 text-xs gap-3 font-mono">
                <div className="flex items-center gap-2">
                  <span className={`w-2 h-2 rounded-full ${isFeedAutoRefreshing ? 'bg-emerald-400 animate-pulse' : 'bg-amber-400'}`}></span>
                  <span className="text-slate-300">
                    Chronological Wire • Strict Publication Order ({filteredLiveFeed.length} items)
                  </span>
                </div>

                <div className="flex items-center gap-3">
                  <div className="flex items-center gap-1">
                    <span className="text-slate-500 text-[10px]">Filter:</span>
                    {['ALL', 'MARKET_INTELLIGENCE', 'GLOBAL_MACRO'].map((c) => (
                      <button
                        key={c}
                        onClick={() => setFeedCategoryFilter(c)}
                        className={`px-2 py-0.5 rounded text-[10px] ${
                          feedCategoryFilter === c ? 'bg-cyan-600 text-white' : 'bg-slate-800 text-slate-400 border border-slate-700'
                        }`}
                      >
                        {c === 'MARKET_INTELLIGENCE' ? 'India' : c === 'GLOBAL_MACRO' ? 'Global' : 'All'}
                      </button>
                    ))}
                  </div>

                  <button
                    onClick={() => setIsFeedAutoRefreshing(!isFeedAutoRefreshing)}
                    className={`px-2.5 py-1 rounded text-[11px] font-semibold border ${
                      isFeedAutoRefreshing
                        ? 'bg-emerald-950 text-emerald-400 border-emerald-700/60'
                        : 'bg-amber-950 text-amber-300 border-amber-700/60'
                    }`}
                  >
                    {isFeedAutoRefreshing ? '● Auto-Refresh ON' : '❚❚ Paused'}
                  </button>
                </div>
              </div>

              {/* Live Timeline List */}
              <div className="space-y-2">
                {filteredLiveFeed.map((item) => { const tone = newsTone(item); return (
                  <div
                    key={item.id}
                    onClick={() => onOpenArticleDetail && onOpenArticleDetail(item)}
                    className={`p-3 rounded-xl ${tone.card} hover:brightness-110 border cursor-pointer transition-all flex flex-col sm:flex-row sm:items-center justify-between gap-3 group`}
                  >
                    <div className="space-y-1 flex-1">
                      <div className="flex items-center gap-2 text-[10px] font-mono">
                        <span className="text-cyan-400 font-semibold">{item.source}</span>
                        <span className="text-slate-500">•</span>
                        <span className="text-slate-400">Published: {item.published_at}</span>
                        {item.is_official && (
                          <span className="bg-emerald-950 text-emerald-400 border border-emerald-800/60 px-1 rounded text-[9px]">
                            OFFICIAL
                          </span>
                        )}
                        <span className={`px-1.5 py-0.2 rounded text-[9px] font-bold ${
                          item.priority === 'P0' ? 'bg-rose-950 text-rose-300 border border-rose-700' :
                          item.priority === 'P1' ? 'bg-amber-950 text-amber-300 border border-amber-700' :
                          'bg-slate-800 text-slate-400'
                        }`}>
                          {item.priority}
                        </span>
                        <ToneBadge tone={tone} />
                      </div>

                      <h4 className={`text-xs font-semibold ${tone.title} leading-snug`}>
                        {item.title}
                      </h4>

                      <p className="text-[11px] text-slate-400 line-clamp-1">
                        {item.summary}
                      </p>
                    </div>

                    <div className="shrink-0 flex items-center gap-2">
                      <a
                        href={item.link}
                        target="_blank"
                        rel="noopener noreferrer"
                        onClick={(e) => e.stopPropagation()}
                        className="p-1.5 rounded-lg bg-dark-900 hover:bg-cyan-600 text-slate-400 hover:text-white transition-colors"
                        title="Open Original Source Article"
                      >
                        <ExternalLink size={13} />
                      </a>
                    </div>
                  </div>
                ); })}
              </div>
            </div>
          )}

          {/* 3. Upcoming Earnings Calendar Tab */}
          {activeTab === 'earnings' && (
            <div className="space-y-4">
              <div className="flex flex-col md:flex-row md:items-center justify-between bg-dark-950/60 p-3 rounded-xl border border-slate-800 text-xs gap-2">
                <div className="flex items-center gap-2">
                  <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse"></span>
                  <span className="text-slate-300">
                    Official Corporate Financial Results & Scheduled Board Meetings (NSE / BSE).
                  </span>
                </div>
                <div className="flex items-center gap-2 font-mono">
                  <span className="bg-emerald-950/60 text-emerald-400 border border-emerald-800/60 px-2 py-0.5 rounded text-[10px]">
                    100% Exchange Verified
                  </span>
                  <span className="text-cyan-400 text-[11px]">Quarterly Watch</span>
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs font-sans">
                  <thead className="bg-dark-950/80 text-slate-400 uppercase font-mono text-[11px] tracking-wider">
                    <tr>
                      <th className="py-2.5 px-4">Company & Symbol</th>
                      <th className="py-2.5 px-4">Schedule / Board Meeting</th>
                      <th className="py-2.5 px-4">Market Timing</th>
                      <th className="py-2.5 px-4">Sector</th>
                      <th className="py-2.5 px-4 text-right">Exp. Rev Growth</th>
                      <th className="py-2.5 px-4 text-right">Exp. EPS</th>
                      <th className="py-2.5 px-4">Key Focus / Agenda</th>
                      <th className="py-2.5 px-4 text-center">Intelligence</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70 font-mono">
                    {earnings.map((e, idx) => (
                      <tr key={idx} className="hover:bg-slate-800/40 transition-colors">
                        <td className="py-3 px-4 font-sans font-bold text-white">
                          <div className="flex items-center gap-1.5">
                            <span>{e.company_name}</span>
                            {e.verification_status === 'VERIFIED' && (
                              <span className="text-[9px] bg-emerald-950/80 text-emerald-400 border border-emerald-800/60 px-1 py-0.2 rounded font-mono font-normal">
                                VERIFIED
                              </span>
                            )}
                          </div>
                          <div className="text-[10px] text-cyan-400 font-mono">${e.symbol}</div>
                        </td>
                        <td className="py-3 px-4">
                          <div className="text-amber-300 font-semibold">{e.tentative_date}</div>
                          <div className="text-[10px] text-slate-500 font-sans">{e.event_type || 'Board Meeting'}</div>
                        </td>
                        <td className="py-3 px-4">
                          <span className={`text-[11px] ${e.timing_confirmed ? 'text-emerald-400 font-semibold' : 'text-slate-400'}`}>
                            {e.timing || 'Time not disclosed'}
                          </span>
                        </td>
                        <td className="py-3 px-4 text-slate-400 font-sans">{e.sector}</td>
                        <td className="py-3 px-4 text-right font-bold">
                          {e.expected_revenue_growth !== 'Unavailable' ? (
                            <span className="text-emerald-400">{e.expected_revenue_growth}</span>
                          ) : (
                            <span className="text-slate-500 font-normal text-[11px]">Unavailable</span>
                          )}
                        </td>
                        <td className="py-3 px-4 text-right font-bold">
                          {e.expected_eps && !e.expected_eps.includes('Unavailable') ? (
                            <span className="text-white">{e.expected_eps}</span>
                          ) : (
                            <span className="text-slate-500 font-normal text-[10px] italic">Unavailable</span>
                          )}
                        </td>
                        <td className="py-3 px-4 text-slate-300 font-sans text-[11px] max-w-xs truncate" title={e.agenda_details || e.key_focus}>
                          {e.key_focus}
                        </td>
                        <td className="py-3 px-4 text-center">
                          <button
                            onClick={() => setSelectedEarningsEvent(e)}
                            className="bg-blue-950/80 hover:bg-blue-600 text-blue-300 hover:text-white border border-blue-700/60 px-2 py-1 rounded text-[10px] font-mono transition-colors"
                          >
                            Open
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* 5. Stock-Centric News Finder Tab */}
          {activeTab === 'stock' && (
            <div className="space-y-4">
              {/* Prominent In-Tab Search Header */}
              <div className="p-4 rounded-xl bg-slate-900/90 border border-slate-800 space-y-3">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div>
                    <h3 className="text-sm font-bold text-white flex items-center gap-2">
                      <Search size={16} className="text-cyan-400" />
                      <span>Stock News Finder</span>
                      <span className="text-[10px] px-2 py-0.5 rounded-full bg-cyan-950 text-cyan-300 border border-cyan-800/60 font-mono">
                        Strict Hierarchy
                      </span>
                    </h3>
                    <p className="text-[11px] text-slate-400 mt-0.5">
                      Priority 1: Exact Stock News ➔ Priority 2: Sector Macro Fallback ➔ Priority 3: Zero Match
                    </p>
                  </div>

                  {/* Search Bar inside Tab */}
                  <div className="relative w-full sm:w-80">
                    <div className="relative flex items-center">
                      <Search size={13} className="absolute left-2.5 text-slate-400 pointer-events-none" />
                      <input
                        type="text"
                        value={stockSearchQuery}
                        onChange={(e) => handleStockAutocomplete(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') {
                            executeStockSearch(stockSearchQuery, 1);
                          }
                        }}
                        placeholder="Enter NSE / BSE code / Company..."
                        className="w-full bg-dark-950 border border-slate-700/80 rounded-lg pl-8 pr-16 py-1.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-cyan-500"
                      />
                      {stockSearchQuery && (
                        <button
                          onClick={() => {
                            setStockSearchQuery('');
                            setStockSuggestions([]);
                            setIsStockSuggestionsOpen(false);
                          }}
                          className="absolute right-14 text-slate-500 hover:text-white p-0.5"
                        >
                          <X size={12} />
                        </button>
                      )}
                      <button
                        onClick={() => executeStockSearch(stockSearchQuery, 1)}
                        className="absolute right-1 px-2.5 py-0.5 rounded bg-cyan-600 hover:bg-cyan-500 text-white text-[11px] font-semibold transition-colors"
                      >
                        Search
                      </button>
                    </div>

                    {/* Autocomplete Dropdown if open */}
                    {isStockSuggestionsOpen && stockSuggestions.length > 0 && (
                      <div className="absolute left-0 right-0 top-full mt-1.5 bg-dark-900 border border-slate-700 rounded-xl shadow-2xl z-50 overflow-hidden divide-y divide-slate-800/80">
                        <div className="px-3 py-1.5 text-[10px] uppercase font-mono text-slate-400 bg-dark-950/80 flex items-center justify-between">
                          <span>Suggestions</span>
                          <span>Click to search</span>
                        </div>
                        <div className="max-h-56 overflow-y-auto">
                          {stockSuggestions.map((sug) => (
                            <button
                              key={sug.symbol}
                              onClick={() => {
                                setStockSearchQuery(sug.symbol);
                                executeStockSearch(sug.symbol, 1);
                              }}
                              className="w-full px-3 py-2 text-left hover:bg-slate-800/90 flex items-center justify-between transition-colors group"
                            >
                              <div className="min-w-0 pr-2">
                                <div className="flex items-center gap-1.5">
                                  <span className="font-mono text-xs font-bold text-white group-hover:text-cyan-400">
                                    {sug.symbol}
                                  </span>
                                  {sug.bse_code && (
                                    <span className="text-[10px] font-mono px-1.5 py-0.2 rounded bg-slate-800 text-slate-400">
                                      BSE: {sug.bse_code}
                                    </span>
                                  )}
                                </div>
                                <div className="text-[11px] text-slate-300 truncate mt-0.5">
                                  {sug.company_name}
                                </div>
                              </div>
                              <div className="shrink-0 text-right">
                                <span className="text-[10px] px-2 py-0.5 rounded-full bg-cyan-950/60 text-cyan-300 border border-cyan-800/50">
                                  {sug.sector}
                                </span>
                              </div>
                            </button>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                </div>

                {/* Popular Quick-Select Chips */}
                <div className="flex items-center gap-1.5 pt-1 overflow-x-auto no-scrollbar text-xs">
                  <span className="text-[10px] text-slate-500 font-mono shrink-0">Quick Search:</span>
                  {['TCS', 'RELIANCE', 'HDFCBANK', 'ESDS', 'MARUTI', '532540'].map((chip) => (
                    <button
                      key={chip}
                      onClick={() => {
                        setStockSearchQuery(chip);
                        executeStockSearch(chip, 1);
                      }}
                      className="px-2 py-0.5 rounded text-[11px] font-mono bg-dark-950 hover:bg-cyan-950/50 text-cyan-400 hover:text-cyan-300 border border-slate-800 transition-colors shrink-0"
                    >
                      {chip}
                    </button>
                  ))}
                </div>
              </div>

              {/* Error Alert if search failed */}
              {stockNewsError && (
                <div className="p-3.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-300 flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <AlertCircle size={16} className="text-rose-400 shrink-0" />
                    <span>{stockNewsError}</span>
                  </div>
                  <button
                    onClick={() => setStockNewsError(null)}
                    className="text-rose-400 hover:text-white text-xs underline ml-2"
                  >
                    Dismiss
                  </button>
                </div>
              )}

              {/* Selected Company Header & Strict Priority Status Banner */}
              {selectedStockData && selectedStockData.company ? (
                <div className="p-4 rounded-xl bg-slate-900/80 border border-slate-800 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex items-center gap-3">
                      <div className="w-10 h-10 rounded-xl bg-cyan-600/20 border border-cyan-500/40 flex items-center justify-center font-mono font-bold text-cyan-400 text-sm shadow-inner">
                        {selectedStockData.company.symbol.substring(0, 3)}
                      </div>
                      <div>
                        <div className="flex items-center gap-2">
                          <h3 className="font-bold text-white text-base font-sans">
                            {selectedStockData.company.company_name}
                          </h3>
                          <span className="px-2 py-0.5 rounded text-[11px] font-mono font-bold bg-slate-800 text-cyan-400 border border-slate-700">
                            NSE: {selectedStockData.company.symbol}
                          </span>
                          {selectedStockData.company.bse_code && (
                            <span className="px-2 py-0.5 rounded text-[11px] font-mono font-medium bg-slate-800 text-slate-300 border border-slate-700">
                              BSE: {selectedStockData.company.bse_code}
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-2 text-xs text-slate-400 mt-1">
                          <span className="font-medium text-slate-300">{selectedStockData.company.sector}</span>
                          {selectedStockData.company.industry && (
                            <>
                              <span>•</span>
                              <span>{selectedStockData.company.industry}</span>
                            </>
                          )}
                        </div>
                      </div>
                    </div>

                    {/* Strict Result Priority Badge */}
                    <div className="flex items-center gap-2">
                      {selectedStockData.result_type === 'EXACT_STOCK' && (
                        <div className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-emerald-400 text-xs font-bold shadow-sm">
                          <CheckCircle2 size={15} />
                          <span>EXACT STOCK NEWS</span>
                          <span className="ml-1 px-1.5 py-0.2 rounded bg-emerald-500/20 text-emerald-300 text-[10px] font-mono">
                            {selectedStockData.total_matches}
                          </span>
                        </div>
                      )}

                      {selectedStockData.result_type === 'SECTOR_FALLBACK' && (
                        <div className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-400 text-xs font-bold shadow-sm">
                          <Layers size={15} />
                          <span>SECTOR-RELATED NEWS</span>
                          <span className="ml-1 px-1.5 py-0.2 rounded bg-amber-500/20 text-amber-300 text-[10px] font-mono">
                            {selectedStockData.total_matches}
                          </span>
                        </div>
                      )}

                      {selectedStockData.result_type === 'NO_MATCH' && (
                        <div className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 border border-slate-700 text-slate-400 text-xs font-bold">
                          <AlertCircle size={15} />
                          <span>NO RELEVANT NEWS FOUND</span>
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Fallback Notice Explanation if Sector Fallback is active */}
                  {selectedStockData.fallback_status && (
                    <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/20 text-xs text-amber-300/90 flex items-start gap-2.5">
                      <AlertCircle size={15} className="text-amber-400 shrink-0 mt-0.5" />
                      <div>
                        <div className="font-semibold text-amber-300">Level 2 Fallback Active: Sector-Wide Intelligence</div>
                        <p className="mt-0.5 text-slate-300 leading-relaxed">
                          Zero exact company-specific disclosures were found for <strong>{selectedStockData.company.symbol}</strong>. Displaying macro developments and regulatory trends for the <strong>{selectedStockData.company.sector}</strong> sector.
                        </p>
                      </div>
                    </div>
                  )}

                  {/* Search Filter Controls: Date, Priority, Sentiment */}
                  <div className="pt-2 border-t border-slate-800 flex flex-wrap items-center justify-between gap-3 text-xs">
                    {/* Date Filters */}
                    <div className="flex items-center gap-1">
                      <span className="text-[10px] text-slate-500 font-mono mr-1">Timeframe:</span>
                      {[
                        { id: 'ALL', label: 'All Time' },
                        { id: '24H', label: '24 Hours' },
                        { id: '7D', label: '7 Days' },
                        { id: '30D', label: '30 Days' }
                      ].map((tf) => (
                        <button
                          key={tf.id}
                          onClick={() => {
                            setStockDateFilter(tf.id);
                            executeStockSearch(selectedStockData.company.symbol, 1);
                          }}
                          className={`px-2 py-0.5 rounded text-[11px] font-medium transition-colors ${
                            stockDateFilter === tf.id
                              ? 'bg-cyan-600 text-white font-semibold'
                              : 'bg-dark-800 text-slate-400 hover:text-white border border-slate-700'
                          }`}
                        >
                          {tf.label}
                        </button>
                      ))}
                    </div>

                    {/* Priority & Sentiment Filters */}
                    <div className="flex items-center gap-3">
                      <div className="flex items-center gap-1">
                        <span className="text-[10px] text-slate-500 font-mono mr-1">Priority:</span>
                        {['ALL', 'P0', 'P1', 'P2'].map((p) => (
                          <button
                            key={p}
                            onClick={() => {
                              setStockPriorityFilter(p);
                              executeStockSearch(selectedStockData.company.symbol, 1);
                            }}
                            className={`px-2 py-0.5 rounded text-[10px] font-bold transition-colors ${
                              stockPriorityFilter === p
                                ? 'bg-rose-600 text-white'
                                : 'bg-dark-800 text-slate-400 hover:text-white border border-slate-700'
                            }`}
                          >
                            {p}
                          </button>
                        ))}
                      </div>

                      <div className="flex items-center gap-1">
                        <span className="text-[10px] text-slate-500 font-mono mr-1">Sentiment:</span>
                        {['ALL', 'BULLISH', 'BEARISH', 'NEUTRAL'].map((s) => (
                          <button
                            key={s}
                            onClick={() => {
                              setStockSentimentFilter(s);
                              executeStockSearch(selectedStockData.company.symbol, 1);
                            }}
                            className={`px-2 py-0.5 rounded text-[10px] font-bold transition-colors ${
                              stockSentimentFilter === s
                                ? 'bg-cyan-600 text-white'
                                : 'bg-dark-800 text-slate-400 hover:text-white border border-slate-700'
                            }`}
                          >
                            {s}
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>
                </div>
              ) : (
                /* Empty / Search Prompt State */
                <div className="p-12 text-center rounded-2xl bg-slate-900/50 border border-slate-800/80 space-y-3">
                  <div className="w-14 h-14 rounded-2xl bg-cyan-950/60 border border-cyan-800/60 mx-auto flex items-center justify-center text-cyan-400">
                    <Search size={24} />
                  </div>
                  <h3 className="text-base font-bold text-white">Stock-Centric News Finder</h3>
                  <p className="text-xs text-slate-400 max-w-md mx-auto leading-relaxed">
                    Search any Indian equity by <strong>NSE symbol</strong>, <strong>BSE code</strong>, or <strong>company name</strong>. The system follows strict relevance hierarchy: exact stock news first, sector macro fallback second, or clean zero-match.
                  </p>
                  <div className="flex items-center justify-center gap-2 pt-2">
                    {['TCS', 'RELIANCE', 'HDFCBANK', 'ESDS', '532540'].map((ex) => (
                      <button
                        key={ex}
                        onClick={() => {
                          setStockSearchQuery(ex);
                          executeStockSearch(ex, 1);
                        }}
                        className="px-2.5 py-1 rounded-lg text-xs font-mono bg-dark-900 hover:bg-slate-800 text-cyan-400 hover:text-cyan-300 border border-slate-700 transition-colors"
                      >
                        {ex}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {/* Articles Grid or Loading/Empty States */}
              {isStockNewsLoading ? (
                <div className="py-20 text-center space-y-3">
                  <RefreshCw size={24} className="animate-spin text-cyan-400 mx-auto" />
                  <div className="text-xs text-slate-400 font-mono">Running strict hierarchy relevance search...</div>
                </div>
              ) : selectedStockData && selectedStockData.articles && selectedStockData.articles.length > 0 ? (
                <div className="space-y-4">
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
                    {selectedStockData.articles.map((item) => (
                      <div
                        key={item.id}
                        onClick={() => onOpenArticleDetail && onOpenArticleDetail(item)}
                        className="p-4 rounded-xl bg-dark-900/90 border border-slate-800 hover:border-slate-700 transition-all flex flex-col justify-between group cursor-pointer shadow-sm hover:shadow-cyan-950/20"
                      >
                        <div>
                          <div className="flex items-center justify-between gap-2 mb-2">
                            <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">
                              {item.source}
                            </span>
                            <div className="flex items-center gap-1.5">
                              {/* Mention Type Badge */}
                              <span className={`text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded ${
                                item.mention_type === 'PRIMARY'
                                  ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/30'
                                  : item.mention_type === 'SECONDARY'
                                  ? 'bg-blue-500/10 text-blue-400 border border-blue-500/30'
                                  : 'bg-amber-500/10 text-amber-400 border border-amber-500/30'
                              }`}>
                                {item.mention_type === 'PRIMARY' ? 'Primary' : item.mention_type === 'SECONDARY' ? 'Secondary' : 'Sector Macro'}
                              </span>

                              {/* Relevance Score */}
                              {item.relevance_score && (
                                <span className="text-[10px] font-mono text-slate-400">
                                  {item.relevance_score}% Rel
                                </span>
                              )}

                              {/* Priority */}
                              <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded ${
                                item.priority === 'P0' ? 'bg-rose-600 text-white' :
                                item.priority === 'P1' ? 'bg-amber-600 text-white' : 'bg-slate-700 text-slate-300'
                              }`}>
                                {item.priority}
                              </span>
                            </div>
                          </div>

                          <h4 className="text-xs font-semibold text-white group-hover:text-cyan-300 transition-colors line-clamp-2 leading-relaxed">
                            {item.title}
                          </h4>

                          <p className="text-[11px] text-slate-400 mt-1.5 line-clamp-2 leading-relaxed font-sans">
                            {item.summary}
                          </p>
                        </div>

                        <div className="mt-3 pt-2.5 border-t border-slate-800/80 flex items-center justify-between text-[11px] text-slate-500">
                          <div className="flex items-center gap-1.5">
                            <Clock size={12} className="text-slate-500" />
                            <span>{item.published_at}</span>
                          </div>

                          <div className="flex items-center gap-2">
                            {item.sentiment && (
                              <span className={`text-[10px] font-bold uppercase ${
                                item.sentiment === 'BULLISH' ? 'text-emerald-400' :
                                item.sentiment === 'BEARISH' ? 'text-rose-400' : 'text-slate-400'
                              }`}>
                                {item.sentiment}
                              </span>
                            )}
                            <a
                              href={item.link}
                              target="_blank"
                              rel="noopener noreferrer"
                              onClick={(e) => e.stopPropagation()}
                              className="text-slate-400 hover:text-cyan-400 transition-colors p-1"
                              title="Open original article"
                            >
                              <ExternalLink size={13} />
                            </a>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>

                  {/* Pagination Controls */}
                  {selectedStockData.total_matches > selectedStockData.limit && (
                    <div className="flex items-center justify-between px-3 py-2 rounded-xl bg-slate-900/60 border border-slate-800 text-xs font-mono">
                      <button
                        disabled={selectedStockData.page <= 1}
                        onClick={() => executeStockSearch(selectedStockData.company.symbol, selectedStockData.page - 1)}
                        className="px-3 py-1.5 rounded-lg bg-dark-900 border border-slate-700 text-slate-300 disabled:opacity-40 hover:text-white"
                      >
                        Previous
                      </button>
                      <span className="text-slate-400">
                        Page {selectedStockData.page} of {Math.ceil(selectedStockData.total_matches / selectedStockData.limit)} ({selectedStockData.total_matches} total)
                      </span>
                      <button
                        disabled={selectedStockData.page >= Math.ceil(selectedStockData.total_matches / selectedStockData.limit)}
                        onClick={() => executeStockSearch(selectedStockData.company.symbol, selectedStockData.page + 1)}
                        className="px-3 py-1.5 rounded-lg bg-dark-900 border border-slate-700 text-slate-300 disabled:opacity-40 hover:text-white"
                      >
                        Next
                      </button>
                    </div>
                  )}
                </div>
              ) : selectedStockData && selectedStockData.result_type === 'NO_MATCH' ? (
                /* Strict Level 3 Zero Match State */
                <div className="py-16 text-center rounded-2xl bg-slate-900/40 border border-slate-800 space-y-2">
                  <div className="w-12 h-12 rounded-full bg-slate-800 flex items-center justify-center text-slate-400 mx-auto">
                    <AlertCircle size={20} />
                  </div>
                  <div className="text-sm font-semibold text-slate-300">
                    No recent relevant news found for this stock or its sector.
                  </div>
                  <p className="text-xs text-slate-500 max-w-sm mx-auto">
                    Neither exact company announcements nor sector-wide intelligence records exist in the current monitoring window.
                  </p>
                </div>
              ) : null}
            </div>
          )}
        </div>
      </div>

      {/* Verified Earnings Intelligence Modal */}
      {selectedEarningsEvent && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-sm animate-in fade-in duration-200">
          <div className="relative w-full max-w-xl bg-dark-900 border border-slate-700/80 rounded-2xl shadow-2xl overflow-hidden text-slate-200">
            {/* Modal Header */}
            <div className="flex items-center justify-between px-6 py-4 border-b border-slate-800 bg-dark-950/70">
              <div className="flex items-center gap-3">
                <span className="p-2 rounded-xl bg-cyan-950/60 border border-cyan-800/60 text-cyan-400">
                  <Calendar className="w-5 h-5" />
                </span>
                <div>
                  <h3 className="text-base font-bold text-white flex items-center gap-2">
                    {selectedEarningsEvent.company_name}
                    <span className="text-xs px-2 py-0.5 rounded bg-cyan-950 border border-cyan-800/60 font-mono text-cyan-300">
                      ${selectedEarningsEvent.symbol}
                    </span>
                  </h3>
                  <div className="text-[11px] text-slate-400 font-sans">
                    {selectedEarningsEvent.sector} • {selectedEarningsEvent.event_type}
                  </div>
                </div>
              </div>
              <button
                onClick={() => setSelectedEarningsEvent(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition-colors"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Modal Body */}
            <div className="p-6 space-y-4 max-h-[75vh] overflow-y-auto text-xs">
              {/* Event Timing & Schedule Card */}
              <div className="p-4 rounded-xl bg-slate-900/60 border border-slate-800 grid grid-cols-2 gap-3">
                <div>
                  <div className="text-slate-400 text-[11px]">Scheduled Event Date</div>
                  <div className="text-base font-bold text-amber-300 font-mono mt-0.5">
                    {selectedEarningsEvent.tentative_date}
                  </div>
                  <div className="text-[10px] text-slate-500 mt-1">Official Exchange Filing</div>
                </div>
                <div>
                  <div className="text-slate-400 text-[11px]">Market Timing</div>
                  <div className={`text-base font-bold font-mono mt-0.5 ${selectedEarningsEvent.timing_confirmed ? 'text-emerald-400' : 'text-slate-300'}`}>
                    {selectedEarningsEvent.timing || 'Time not disclosed'}
                  </div>
                  <div className="text-[10px] text-slate-500 mt-1">
                    {selectedEarningsEvent.timing_confirmed ? 'Confirmed by disclosure' : 'Per Exchange guidelines'}
                  </div>
                </div>
              </div>

              {/* Provenance & Verification Card */}
              <div className="p-4 rounded-xl bg-emerald-950/20 border border-emerald-800/40 space-y-2">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2 text-emerald-400 font-semibold text-xs">
                    <CheckCircle2 className="w-4 h-4" />
                    Field-Level Data Provenance
                  </div>
                  <span className="font-mono text-[10px] bg-emerald-900/40 text-emerald-300 border border-emerald-700/60 px-2 py-0.5 rounded">
                    {selectedEarningsEvent.verification_status || 'VERIFIED'}
                  </span>
                </div>
                <div className="text-slate-300 text-[11px] leading-relaxed">
                  <strong>Source Authority:</strong> {selectedEarningsEvent.source_name || 'NSE Corporate Event Calendar'}
                </div>
                {selectedEarningsEvent.last_verified_at && (
                  <div className="text-slate-400 text-[10px]">
                    Last Verified: <span className="font-mono text-slate-300">{selectedEarningsEvent.last_verified_at}</span>
                  </div>
                )}
                {selectedEarningsEvent.source_url && (
                  <div className="pt-1">
                    <a
                      href={selectedEarningsEvent.source_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1.5 text-cyan-400 hover:text-cyan-300 underline font-mono text-[11px]"
                    >
                      <span>Inspect Official Exchange Circular / Calendar</span>
                      <ExternalLink className="w-3 h-3" />
                    </a>
                  </div>
                )}
              </div>

              {/* Board Agenda & Detailed Focus */}
              <div className="p-4 rounded-xl bg-slate-900/60 border border-slate-800 space-y-1.5">
                <div className="text-slate-400 font-medium text-[11px] uppercase tracking-wider font-mono">
                  Board Meeting Agenda & Market Focus
                </div>
                <p className="text-slate-200 text-xs leading-relaxed font-sans">
                  {selectedEarningsEvent.agenda_details || selectedEarningsEvent.key_focus}
                </p>
              </div>

              {/* Financial Expectations */}
              <div className="grid grid-cols-2 gap-3">
                <div className="p-3 rounded-xl bg-slate-900/60 border border-slate-800">
                  <div className="text-slate-400 text-[10px] uppercase font-mono">Quarterly Revenue Growth</div>
                  <div className="text-sm font-bold text-emerald-400 mt-1 font-mono">
                    {selectedEarningsEvent.expected_revenue_growth}
                  </div>
                  <div className="text-[10px] text-slate-500 mt-0.5">YoY equivalent prior period</div>
                </div>
                <div className="p-3 rounded-xl bg-slate-900/60 border border-slate-800">
                  <div className="text-slate-400 text-[10px] uppercase font-mono">Consensus / Trailing EPS</div>
                  <div className="text-sm font-bold text-white mt-1 font-mono">
                    {selectedEarningsEvent.expected_eps}
                  </div>
                  {selectedEarningsEvent.trailing_eps && (
                    <div className="text-[10px] text-slate-400 mt-0.5">
                      Trailing: <span className="font-mono text-cyan-300">{selectedEarningsEvent.trailing_eps}</span>
                    </div>
                  )}
                </div>
              </div>
            </div>

            {/* Modal Footer */}
            <div className="flex items-center justify-between px-6 py-3.5 bg-dark-950/80 border-t border-slate-800">
              <button
                onClick={() => {
                  onSelectSymbol && onSelectSymbol(selectedEarningsEvent.symbol);
                  setSelectedEarningsEvent(null);
                  onClose();
                }}
                className="flex items-center gap-2 px-4 py-2 rounded-xl bg-cyan-600 hover:bg-cyan-500 text-white font-medium transition-colors shadow-lg shadow-cyan-900/30"
              >
                <span>Launch Interactive Chart (${selectedEarningsEvent.symbol})</span>
                <ChevronRight className="w-4 h-4" />
              </button>

              <button
                onClick={() => setSelectedEarningsEvent(null)}
                className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 transition-colors"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
