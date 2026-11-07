import React, { useState, useEffect } from 'react';
import { Flame, ExternalLink, ChevronRight, Zap, RefreshCw } from 'lucide-react';
import { API_BASE_URL } from '../config';

export default function CriticalNewsMarquee({ onSelectNews, onSelectSymbol }) {
  const [criticalNews, setCriticalNews] = useState([]);
  const [currentIndex, setCurrentIndex] = useState(0);
  const [isPaused, setIsPaused] = useState(false);

  const fetchCriticalNews = async () => {
    try {
      const res = await fetch(`${API_BASE_URL}/api/news/critical`);
      if (res.ok) {
        const data = await res.json();
        if (Array.isArray(data) && data.length > 0) {
          setCriticalNews(data);
        }
      }
    } catch (e) {
      console.error('Failed to load critical news:', e);
    }
  };

  useEffect(() => {
    fetchCriticalNews();
    const interval = setInterval(fetchCriticalNews, 60000); // 1-minute auto refresh
    return () => clearInterval(interval);
  }, []);

  // Ticker rotation every 5 seconds if not paused
  useEffect(() => {
    if (criticalNews.length <= 1 || isPaused) return;
    const timer = setInterval(() => {
      setCurrentIndex((prev) => (prev + 1) % criticalNews.length);
    }, 5500);
    return () => clearInterval(timer);
  }, [criticalNews, isPaused]);

  if (!criticalNews.length) return null;

  const currentItem = criticalNews[currentIndex] || criticalNews[0];

  return (
    <div
      onMouseEnter={() => setIsPaused(true)}
      onMouseLeave={() => setIsPaused(false)}
      className="h-8 bg-dark-950 border-b border-rose-900/40 px-3 flex items-center justify-between text-xs select-none shrink-0 overflow-hidden shadow-inner"
    >
      <div className="flex items-center gap-2 overflow-hidden flex-1 mr-3">
        {/* Flash badge */}
        <div className="flex items-center gap-1 bg-rose-600/20 text-rose-400 border border-rose-500/40 px-2 py-0.5 rounded font-mono font-bold text-[10px] tracking-wider uppercase shrink-0 animate-pulse">
          <Flame size={12} className="text-rose-400" />
          <span>BREAKING</span>
        </div>

        {/* Impact badge */}
        <span
          className={`px-1.5 py-0.2 text-[9px] font-mono font-bold rounded shrink-0 ${
            currentItem.impact === 'CRITICAL'
              ? 'bg-rose-950 text-rose-300 border border-rose-700/60'
              : 'bg-amber-950 text-amber-300 border border-amber-700/60'
          }`}
        >
          {currentItem.impact}
        </span>

        {/* Headline */}
        <button
          onClick={() => onSelectNews && onSelectNews(currentItem)}
          className="truncate text-left text-slate-200 hover:text-white font-medium text-[11px] transition-colors"
          title="Click to read deep synthesis and sector breakdown"
        >
          {currentItem.title}
        </button>

        {/* Ticker Tag if present */}
        {currentItem.tickers && currentItem.tickers.length > 0 && (
          <div className="hidden sm:flex items-center gap-1 shrink-0">
            {currentItem.tickers.slice(0, 2).map((sym) => (
              <button
                key={sym}
                onClick={(e) => {
                  e.stopPropagation();
                  onSelectSymbol && onSelectSymbol(sym);
                }}
                className="bg-blue-950/80 hover:bg-blue-600 text-blue-300 hover:text-white border border-blue-700/60 px-1.5 py-0.2 rounded text-[10px] font-mono font-bold transition-all"
                title={`Switch chart to ${sym}`}
              >
                ${sym}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Right controls */}
      <div className="flex items-center gap-2 shrink-0">
        <span className="text-[10px] font-mono text-slate-500 hidden md:inline">
          {currentIndex + 1} / {criticalNews.length}
        </span>
        <button
          onClick={() => onSelectNews && onSelectNews(currentItem)}
          className="flex items-center gap-1 px-2 py-0.5 bg-slate-800 hover:bg-slate-700 text-slate-300 hover:text-white rounded text-[10px] font-medium transition-colors"
        >
          <span>Deep Insights</span>
          <ChevronRight size={12} />
        </button>
      </div>
    </div>
  );
}
