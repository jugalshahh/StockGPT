import React from 'react';
import { LineChart, List, Briefcase, LayoutGrid, Sparkles, Layers, Filter, Activity, Bell, Newspaper, PieChart, X } from 'lucide-react';

const TOOLS = [
  ['copilot', 'AI Copilot', Sparkles, 'text-indigo-400'],
  ['fno', 'F&O options', Layers, 'text-violet-400'],
  ['screener', 'Screener', Filter, 'text-emerald-400'],
  ['strategy', 'Strategy Lab', Activity, 'text-sky-400'],
  ['alerts', 'Alerts', Bell, 'text-amber-400'],
  ['news', 'News', Newspaper, 'text-rose-400'],
  ['analytics', 'Analytics', PieChart, 'text-teal-400'],
];

/** Phone-only bottom navigation: one workspace pane at a time, everything else in the Tools sheet. */
export default function MobileNav({ view, setView, menuOpen, setMenuOpen, positionsCount, actions }) {
  const tab = (key, label, Icon, badge) => (
    <button key={key} onClick={() => { setView(key); setMenuOpen(false); }}
      className={`flex-1 flex flex-col items-center justify-center gap-0.5 text-[10px] font-medium ${view === key && !menuOpen ? 'text-blue-400' : 'text-slate-400'}`}
      aria-current={view === key ? 'page' : undefined}>
      <span className="relative">
        <Icon size={18} />
        {badge > 0 && <span className="absolute -top-1.5 -right-2.5 min-w-[16px] h-4 px-1 rounded-full bg-blue-600 text-white text-[9px] leading-4 text-center">{badge}</span>}
      </span>
      {label}
    </button>
  );
  return (
    <>
      {menuOpen && (
        <div className="fixed inset-0 z-[60] bg-black/50" onClick={() => setMenuOpen(false)}>
          <div className="absolute bottom-[calc(56px+env(safe-area-inset-bottom))] inset-x-0 bg-dark-800 border-t border-slate-700 rounded-t-2xl p-4" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between mb-3">
              <span className="text-sm font-semibold text-slate-100">Tools</span>
              <button onClick={() => setMenuOpen(false)} className="p-1 text-slate-400" aria-label="Close tools"><X size={16} /></button>
            </div>
            <div className="grid grid-cols-4 gap-3">
              {TOOLS.map(([k, label, Icon, color]) => (
                <button key={k} onClick={() => { setMenuOpen(false); actions[k]?.(); }}
                  className="flex flex-col items-center gap-1.5 p-2 rounded-xl bg-dark-900/70 border border-slate-800 active:bg-slate-800">
                  <Icon size={20} className={color} />
                  <span className="text-[10px] text-slate-300 text-center leading-tight">{label}</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      )}
      <nav className="shrink-0 h-14 bg-dark-800 border-t border-slate-800 flex items-stretch z-[61]" style={{ paddingBottom: 'env(safe-area-inset-bottom)' }} aria-label="Main">
        {tab('chart', 'Chart', LineChart)}
        {tab('watchlist', 'Watchlist', List)}
        {tab('positions', 'Portfolio', Briefcase, positionsCount)}
        <button onClick={() => setMenuOpen((m) => !m)} className={`flex-1 flex flex-col items-center justify-center gap-0.5 text-[10px] font-medium ${menuOpen ? 'text-blue-400' : 'text-slate-400'}`} aria-expanded={menuOpen}>
          <LayoutGrid size={18} />
          Tools
        </button>
      </nav>
    </>
  );
}
