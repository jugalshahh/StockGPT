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
  CheckCircle2
} from 'lucide-react';
import { API_BASE_URL } from '../config';

export default function NewsScreenerStation({ isOpen, onClose, onSelectSymbol, onOpenArticleDetail }) {
  const [activeTab, setActiveTab] = useState('india'); // 'india', 'global', 'feed', 'earnings'
  const [indiaNews, setIndiaNews] = useState([]);
  const [globalNews, setGlobalNews] = useState([]);
  const [liveFeed, setLiveFeed] = useState([]);
  const [earnings, setEarnings] = useState([]);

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

  const sectorsList = [
    'ALL',
    'Banking & Financials',
    'Information Technology',
    'Automobile',
    'Energy, Oil & Gas',
    'Pharmaceuticals',
    'Metals & Mining',
    'Geopolitics & Defense'
  ];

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
          </div>

          {/* Quick Search */}
          {(activeTab === 'india' || activeTab === 'global') && (
            <div className="relative w-64 hidden md:block">
              <Search size={14} className="absolute left-2.5 top-2.5 text-slate-500" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Filter by stock, keyword, sector..."
                className="w-full bg-dark-900 border border-slate-700/80 rounded-lg pl-8 pr-3 py-1.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-cyan-500"
              />
            </div>
          )}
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
                {filteredIndiaNews.map((item) => (
                  <div
                    key={item.id}
                    onClick={() => onOpenArticleDetail && onOpenArticleDetail(item)}
                    className="bg-dark-800/90 hover:bg-slate-800/80 border border-slate-700/70 hover:border-cyan-500/50 rounded-xl p-4 cursor-pointer transition-all flex flex-col justify-between group shadow-md"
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
                      <h3 className="text-sm font-bold text-white group-hover:text-cyan-300 transition-colors leading-snug">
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
                ))}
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
                {filteredGlobalNews.map((item) => (
                  <div
                    key={item.id}
                    onClick={() => onOpenArticleDetail && onOpenArticleDetail(item)}
                    className="bg-dark-800/90 hover:bg-slate-800/80 border border-slate-700/70 hover:border-indigo-500/50 rounded-xl p-4 cursor-pointer transition-all flex flex-col justify-between group shadow-md"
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
                        </div>
                        <span className="text-[10px] font-mono text-slate-400">{item.published_at}</span>
                      </div>

                      <h3 className="text-sm font-bold text-white group-hover:text-indigo-300 transition-colors leading-snug">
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
                ))}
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
                {filteredLiveFeed.map((item) => (
                  <div
                    key={item.id}
                    onClick={() => onOpenArticleDetail && onOpenArticleDetail(item)}
                    className="p-3 rounded-xl bg-dark-800/80 hover:bg-slate-800/80 border border-slate-700/60 hover:border-cyan-500/50 cursor-pointer transition-all flex flex-col sm:flex-row sm:items-center justify-between gap-3"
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
                      </div>

                      <h4 className="text-xs font-semibold text-white hover:text-cyan-300 leading-snug">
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
                ))}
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
