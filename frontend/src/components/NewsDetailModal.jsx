import React from 'react';
import {
  X,
  ExternalLink,
  Target,
  TrendingUp,
  TrendingDown,
  Layers,
  Users,
  Compass,
  AlertTriangle,
  Flame,
  CheckCircle2,
  Clock
} from 'lucide-react';

export default function NewsDetailModal({ article, onClose, onSelectSymbol }) {
  if (!article) return null;

  const isBullish = article.sentiment === 'BULLISH';
  const isBearish = article.sentiment === 'BEARISH';

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-md p-4">
      <div className="bg-dark-800 border border-slate-700/80 rounded-2xl w-full max-w-2xl shadow-2xl flex flex-col max-h-[90vh] overflow-hidden">
        {/* Header */}
        <div className="bg-dark-900 px-5 py-3.5 border-b border-slate-800 flex items-center justify-between shrink-0">
          <div className="flex items-center gap-2">
            <span
              className={`px-2 py-0.5 rounded text-[10px] font-mono font-bold uppercase tracking-wider ${
                article.impact === 'CRITICAL'
                  ? 'bg-rose-950 text-rose-300 border border-rose-700/60'
                  : 'bg-amber-950 text-amber-300 border border-amber-700/60'
              }`}
            >
              {article.impact} Impact
            </span>
            <span className="text-xs font-mono text-slate-400">
              {article.source || 'Financial Media'} • {article.published_at}
            </span>
          </div>

          <button
            onClick={onClose}
            className="p-1 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition-colors"
          >
            <X size={18} />
          </button>
        </div>

        {/* Content Area */}
        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {/* Article Title */}
          <h2 className="text-base sm:text-lg font-bold text-white leading-snug">
            {article.title}
          </h2>

          {/* Quick Stats Pill Strip */}
          <div className="flex items-center gap-2 flex-wrap text-xs font-mono">
            <div className="flex items-center gap-1.5 bg-dark-900 border border-slate-700/70 px-2.5 py-1 rounded-lg">
              <span className="text-slate-500">Sector:</span>
              <strong className="text-cyan-300">{article.sector}</strong>
            </div>

            <div className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg border ${
              isBullish
                ? 'bg-emerald-950/70 text-emerald-300 border-emerald-700/60'
                : isBearish
                ? 'bg-rose-950/70 text-rose-300 border-rose-700/60'
                : 'bg-slate-900 text-slate-300 border-slate-700'
            }`}>
              {isBullish ? <TrendingUp size={13} /> : isBearish ? <TrendingDown size={13} /> : null}
              <span>Sentiment: <strong>{article.sentiment}</strong> ({article.sentiment_score > 0 ? `+${article.sentiment_score}` : article.sentiment_score}%)</span>
            </div>

            {article.tickers && article.tickers.length > 0 && (
              <div className="flex items-center gap-1 bg-dark-900 border border-slate-700 px-2.5 py-1 rounded-lg">
                <span className="text-slate-500">Stocks:</span>
                {article.tickers.map((sym) => (
                  <button
                    key={sym}
                    onClick={() => {
                      onSelectSymbol && onSelectSymbol(sym);
                      onClose();
                    }}
                    className="text-blue-400 hover:underline font-bold"
                  >
                    ${sym}
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* Core Institutional Summary */}
          <div className="bg-dark-900/70 border border-slate-700/80 rounded-xl p-4 space-y-2">
            <h3 className="text-xs uppercase font-mono tracking-wider text-slate-400 font-semibold flex items-center gap-1.5">
              <CheckCircle2 size={13} className="text-blue-400" />
              Core Takeaway & Key Points
            </h3>
            {article.summary_bullets && article.summary_bullets.length > 0 ? (
              <ul className="space-y-1.5 text-xs text-slate-200">
                {article.summary_bullets.map((bullet, idx) => (
                  <li key={idx} className="flex items-start gap-2">
                    <span className="text-blue-500 font-bold mt-0.5">•</span>
                    <span>{bullet}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-xs text-slate-300 leading-relaxed">
                {article.summary}
              </p>
            )}
          </div>

          {/* Deep Answers Grid */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 font-sans">
            {/* Question 1: Which Sector does it affect */}
            <div className="bg-dark-900/50 border border-slate-800 rounded-xl p-3.5 space-y-1">
              <div className="text-[11px] font-mono text-slate-400 flex items-center gap-1">
                <Layers size={12} className="text-cyan-400" />
                <span>Primary Sector Impact</span>
              </div>
              <div className="text-xs font-semibold text-white">
                {article.sector}
              </div>
              <div className="text-[11px] text-slate-400">
                Direct and secondary correlation observed on industry peers and valuation multiples.
              </div>
            </div>

            {/* Question 2: How Critical is this News */}
            <div className="bg-dark-900/50 border border-slate-800 rounded-xl p-3.5 space-y-1">
              <div className="text-[11px] font-mono text-slate-400 flex items-center gap-1">
                <AlertTriangle size={12} className={article.impact === 'CRITICAL' ? 'text-rose-400' : 'text-amber-400'} />
                <span>Criticality Level</span>
              </div>
              <div className="text-xs font-semibold text-white">
                Ranked: <strong className={article.impact === 'CRITICAL' ? 'text-rose-400' : 'text-amber-400'}>{article.impact}</strong>
              </div>
              <div className="text-[11px] text-slate-400">
                {article.impact === 'CRITICAL' ? 'Immediate market-moving catalyst with strong potential volume expansion.' : 'Standard operational or quarterly update.'}
              </div>
            </div>

            {/* Question 3: People's / Market Reaction */}
            <div className="bg-dark-900/50 border border-slate-800 rounded-xl p-3.5 space-y-1">
              <div className="text-[11px] font-mono text-slate-400 flex items-center gap-1">
                <Users size={12} className="text-indigo-400" />
                <span>Market & Crowd Consensus</span>
              </div>
              <div className="text-xs font-semibold text-white">
                {article.people_reaction}
              </div>
              <div className="text-[11px] text-slate-400">
                Sentiment score currently tracked at {article.sentiment_score}%.
              </div>
            </div>

            {/* Question 4: Probable Next Stock / Sector Move */}
            <div className="bg-dark-900/50 border border-slate-800 rounded-xl p-3.5 space-y-1">
              <div className="text-[11px] font-mono text-slate-400 flex items-center gap-1">
                <Compass size={12} className="text-emerald-400" />
                <span>Probable Tactical Move</span>
              </div>
              <div className="text-xs font-semibold text-white">
                {article.probable_next_move}
              </div>
              <div className="text-[11px] text-slate-400">
                Watch price reaction around key horizontal support and resistance.
              </div>
            </div>
          </div>
        </div>

        {/* Footer with Original Source Link */}
        <div className="bg-dark-900 px-5 py-3 border-t border-slate-800 flex items-center justify-between shrink-0">
          <a
            href={article.link}
            target="_blank"
            rel="noopener noreferrer"
            className="flex items-center gap-1.5 text-xs text-blue-400 hover:text-blue-300 hover:underline font-medium"
          >
            <span>Read full original article at source ({article.source})</span>
            <ExternalLink size={13} />
          </a>

          <button
            onClick={onClose}
            className="px-4 py-1.5 bg-slate-800 hover:bg-slate-700 text-white rounded-lg text-xs font-semibold transition-colors"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
