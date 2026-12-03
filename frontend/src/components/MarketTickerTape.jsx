import React, { useMemo } from 'react';

// Scrolling stock-ticker strip under the header. Display only: it reads the watchlist quotes and live
// ticks the app already has (no extra API calls). Clicking a symbol opens it on the chart.
export default function MarketTickerTape({ watchlist, ticks, onSelectSymbol }) {
  const items = useMemo(() => {
    return (watchlist || [])
      .filter((w) => w && w.symbol)
      .map((w) => {
        const live = ticks?.[w.symbol];
        const q = live?.ltp ? live : w;
        return { symbol: w.symbol, ltp: q.ltp, change: q.change, pct: q.change_percent };
      })
      .filter((x) => x.ltp && !Number.isNaN(Number(x.ltp)));
  }, [watchlist, ticks]);

  if (items.length === 0) return null;

  // The list is drawn twice so the strip can loop seamlessly
  const loop = [...items, ...items];
  const duration = `${Math.max(25, items.length * 5)}s`;

  return (
    <div className="mk-tape hide-on-phone" aria-label="Live watchlist ticker">
      <div className="mk-tape-track" style={{ '--mk-tape-duration': duration }}>
        {loop.map((it, i) => {
          const up = Number(it.change ?? it.pct ?? 0) >= 0;
          const pct = it.pct != null ? `${up ? '+' : ''}${Number(it.pct).toFixed(2)}%` : '';
          return (
            <button
              key={`${it.symbol}-${i}`}
              type="button"
              className="mk-tape-item"
              onClick={() => onSelectSymbol && onSelectSymbol(it.symbol)}
              tabIndex={i < items.length ? 0 : -1}
              aria-hidden={i >= items.length}
              title={`Open ${it.symbol} on the chart`}
            >
              <span className="mk-tape-sym">{it.symbol}</span>
              <span className="mk-tape-px">₹{Number(it.ltp).toFixed(2)}</span>
              <span className={up ? 'mk-tape-up' : 'mk-tape-down'}>
                {up ? '▲' : '▼'} {pct}
              </span>
              <span className="mk-tape-sep" />
            </button>
          );
        })}
      </div>
    </div>
  );
}
