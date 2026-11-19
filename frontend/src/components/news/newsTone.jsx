import React from 'react';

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

export function ToneBadge({ tone }) {
  if (!tone.label) return null;
  return (
    <span className={`px-1.5 py-0.5 rounded text-[9px] font-black tracking-wider ${tone.badge} animate-pulse`}>
      {tone.label === 'VERY BULLISH' ? '▲▲' : '▼▼'} {tone.label}
    </span>
  );
}

