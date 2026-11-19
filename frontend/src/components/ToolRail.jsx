/* TradingView-style vertical tool rail on the far right (desktop/laptop only; phones use the bottom nav).
   Each tool has its own hand-drawn icon; hovering shows its name in a tooltip to the left. */
import { memo } from 'react';

const S = { fill: 'none', stroke: 'currentColor', strokeWidth: 1.6, strokeLinecap: 'round', strokeLinejoin: 'round' };

// AI Copilot: a chip whose core is a four-point spark
const CopilotIcon = () => (
  <svg viewBox="0 0 24 24" width="22" height="22" {...S}>
    <rect x="5" y="5" width="14" height="14" rx="3.5" />
    <path d="M9 2.5v2.5M15 2.5v2.5M9 19v2.5M15 19v2.5M2.5 9h2.5M2.5 15h2.5M19 9h2.5M19 15h2.5" />
    <path d="M12 8.2c.35 1.9 1.1 2.65 3 3-.9.17-1.55.45-2 .9-.45.45-.73 1.1-.9 2-.35-1.9-1.1-2.65-3-3 1.9-.35 2.65-1.1 3-2.9z" fill="currentColor" stroke="none" />
  </svg>
);

// F&O: an option payoff "hockey stick" over a strike marker
const FnoIcon = () => (
  <svg viewBox="0 0 24 24" width="22" height="22" {...S}>
    <path d="M3 20.5h18" opacity=".45" />
    <path d="M12 3.5v17" strokeDasharray="1.6 2.2" opacity=".55" />
    <path d="M3 15.5h9l8-10" />
    <circle cx="12" cy="15.5" r="1.7" fill="currentColor" stroke="none" />
  </svg>
);

// Screener: a funnel straining bars into a single pick
const ScreenerIcon = () => (
  <svg viewBox="0 0 24 24" width="22" height="22" {...S}>
    <path d="M6 3.5v3M10 2.5v4M14 3.5v3M18 2v4.5" />
    <path d="M3.5 9h17l-6.5 7v4.5l-4 1.5v-6z" />
  </svg>
);

// Strategy Lab: a flask with a candlestick bubbling inside
const StrategyIcon = () => (
  <svg viewBox="0 0 24 24" width="22" height="22" {...S}>
    <path d="M9.5 2.5h5M10.5 2.5v6L4.8 18.3A2.1 2.1 0 0 0 6.6 21.5h10.8a2.1 2.1 0 0 0 1.8-3.2L13.5 8.5v-6" />
    <path d="M12 12.8v6.4" />
    <rect x="10.6" y="14.3" width="2.8" height="3.2" rx=".6" fill="currentColor" stroke="none" />
    <path d="M7.4 14.5h2.2M14.4 16.5h2.4" opacity=".55" />
  </svg>
);

// News Screener: a folded newspaper broadcasting signal waves
const NewsIcon = () => (
  <svg viewBox="0 0 24 24" width="22" height="22" {...S}>
    <path d="M3.5 6.5h11v12a2 2 0 0 1-2 2h-7a2 2 0 0 1-2-2z" />
    <path d="M6 10h6M6 13h6M6 16h4" />
    <path d="M17.5 8.5a4 4 0 0 1 0 6M19.8 6.2a7.3 7.3 0 0 1 0 10.6" />
  </svg>
);

const TOOLS = [
  { key: 'copilot', label: 'AI Copilot', hint: 'Ask the AI about this chart', Icon: CopilotIcon, tone: 'indigo' },
  { key: 'fno', label: 'F&O', hint: 'Option chain, Greeks & payoff', Icon: FnoIcon, tone: 'violet' },
  { key: 'screener', label: 'Screener', hint: 'Fundamentals & stock filters', Icon: ScreenerIcon, tone: 'emerald' },
  { key: 'strategy', label: 'Strategy Lab', hint: 'Backtest & strategy alerts', Icon: StrategyIcon, tone: 'sky' },
  { key: 'news', label: 'News Screener', hint: 'Live market & company news', Icon: NewsIcon, tone: 'cyan', live: true },
];

const TONE = {
  indigo: 'text-indigo-300 bg-indigo-500/15 ring-indigo-500/50',
  violet: 'text-violet-300 bg-violet-500/15 ring-violet-500/50',
  emerald: 'text-emerald-300 bg-emerald-500/15 ring-emerald-500/50',
  sky: 'text-sky-300 bg-sky-500/15 ring-sky-500/50',
  cyan: 'text-cyan-300 bg-cyan-500/15 ring-cyan-500/50',
};
const HOVER = {
  indigo: 'hover:text-indigo-300', violet: 'hover:text-violet-300', emerald: 'hover:text-emerald-300',
  sky: 'hover:text-sky-300', cyan: 'hover:text-cyan-300',
};

function ToolRail({ active = {}, onOpen }) {
  return (
    <nav aria-label="Tools" className="w-12 shrink-0 h-full bg-dark-900 border-l border-slate-800 flex flex-col items-center py-2 gap-1.5 z-30">
      {TOOLS.map(({ key, label, hint, Icon, tone, live }) => {
        const on = !!active[key];
        return (
          <div key={key} className="relative group">
            <button
              type="button"
              onClick={() => onOpen?.(key)}
              aria-label={label}
              aria-pressed={on}
              className={`relative w-9 h-9 rounded-lg flex items-center justify-center transition-colors ${
                on ? `${TONE[tone]} ring-1` : `text-slate-400 hover:bg-slate-800 ${HOVER[tone]}`
              }`}
            >
              <Icon />
              {live && <span className="absolute top-1 right-1 w-1.5 h-1.5 rounded-full bg-cyan-400 animate-pulse" />}
            </button>
            {/* Name on hover, to the left of the rail (like TradingView) */}
            <div
              role="tooltip"
              className="pointer-events-none absolute right-full top-1/2 -translate-y-1/2 mr-2.5 opacity-0 translate-x-1 group-hover:opacity-100 group-hover:translate-x-0 transition-all duration-150 delay-75 whitespace-nowrap"
            >
              <div className="relative bg-slate-950 border border-slate-700 text-white rounded-md px-2.5 py-1.5 shadow-xl">
                <div className="text-xs font-semibold leading-tight">{label}</div>
                <div className="text-[10px] text-slate-400 leading-tight mt-0.5">{hint}</div>
                <span className="absolute left-full top-1/2 -translate-y-1/2 border-[5px] border-transparent border-l-slate-700" />
              </div>
            </div>
          </div>
        );
      })}
    </nav>
  );
}

export default memo(ToolRail);
