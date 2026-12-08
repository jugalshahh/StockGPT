import React, { useLayoutEffect, useRef, useState } from 'react';

/** Editable indicator parameters (EMA lengths, RSI, Supertrend, Bollinger Bands, MACD, Volume). */
export default function IndicatorSettings({ ind, setInd, defaults, colorDefaults = {} }) {
  const DEFAULT_IND = defaults;
  const vol = { ...DEFAULT_IND.vol, ...ind.vol };
  const setVol = (key, value) => setInd((p) => ({ ...p, vol: { ...DEFAULT_IND.vol, ...p.vol, [key]: value } }));
  // Fit the panel inside the chart area (it would otherwise be cut off at the bottom): scroll inside instead
  const panelRef = useRef(null);
  const [maxH, setMaxH] = useState(null);
  useLayoutEffect(() => {
    const fit = () => {
      const el = panelRef.current;
      if (!el) return;
      const area = el.closest('[data-chart-workspace]');
      const bottom = area ? area.getBoundingClientRect().bottom : window.innerHeight;
      setMaxH(Math.max(180, Math.floor(bottom - el.getBoundingClientRect().top - 8)));
    };
    fit();
    window.addEventListener('resize', fit);
    return () => window.removeEventListener('resize', fit);
  }, []);
  const colorOf = (key) => ind.colors?.[key] || colorDefaults[key] || '#ffffff';
  const setColor = (key, value) => setInd((p) => ({ ...p, colors: { ...(p.colors || {}), [key]: value } }));
  const COLOR_FIELDS = [
    [`EMA ${ind.ema[0]}`, 'ema1'], [`EMA ${ind.ema[1]}`, 'ema2'], [`EMA ${ind.ema[2]}`, 'ema3'],
    ['VWAP', 'vwap'], ['Bollinger', 'bb'], ['RSI', 'rsi'],
    ['ST up', 'stUp'], ['ST down', 'stDown'], ['MACD', 'macd'], ['MACD signal', 'signal'],
  ];
  return (
    <div ref={panelRef} style={maxH ? { maxHeight: maxH } : undefined}
      className="absolute left-0 top-7 z-50 w-72 max-h-[70vh] overflow-y-auto overscroll-contain bg-dark-800 backdrop-blur-xl border border-slate-700 rounded-xl shadow-2xl shadow-black/60 p-3 text-[11px] space-y-2" onMouseDown={(e) => e.stopPropagation()}>
                  <div className="flex items-center justify-between">
                    <span className="font-bold text-white">Indicator settings</span>
                    <button onClick={() => setInd(DEFAULT_IND)} className="text-[10px] text-slate-400 hover:text-white underline">Reset</button>
                  </div>
                  {[
                    ['EMA lengths', ind.ema.map((v, i) => [`EMA ${i + 1}`, v, (n) => setInd((p) => ({ ...p, ema: p.ema.map((x, j) => (j === i ? n : x)) })), 2, 400])],
                    ['RSI', [['Length', ind.rsi, (n) => setInd((p) => ({ ...p, rsi: n })), 2, 100]]],
                    ['Supertrend', [['ATR length', ind.st.period, (n) => setInd((p) => ({ ...p, st: { ...p.st, period: n } })), 2, 100], ['Multiplier', ind.st.mult, (n) => setInd((p) => ({ ...p, st: { ...p.st, mult: n } })), 0.5, 10, 0.1]]],
                    ['Bollinger Bands', [['Length', ind.bb.period, (n) => setInd((p) => ({ ...p, bb: { ...p.bb, period: n } })), 2, 200], ['Std dev', ind.bb.mult, (n) => setInd((p) => ({ ...p, bb: { ...p.bb, mult: n } })), 0.5, 5, 0.1]]],
                    ['MACD', [['Fast', ind.macd.fast, (n) => setInd((p) => ({ ...p, macd: { ...p.macd, fast: n } })), 2, 100], ['Slow', ind.macd.slow, (n) => setInd((p) => ({ ...p, macd: { ...p.macd, slow: n } })), 3, 200], ['Signal', ind.macd.signal, (n) => setInd((p) => ({ ...p, macd: { ...p.macd, signal: n } })), 2, 100]]],
                  ].map(([group, fields]) => (
                    <div key={group}>
                      <div className="text-slate-400 font-semibold mb-1">{group}</div>
                      <div className="grid grid-cols-3 gap-1.5">
                        {fields.map(([label, val, onSet, min, max, step]) => (
                          <label key={label} className="block">
                            <span className="text-[9px] text-slate-500">{label}</span>
                            <input type="number" value={val} min={min} max={max} step={step || 1}
                              onChange={(e) => { const n = Number(e.target.value); if (Number.isFinite(n) && n >= min && n <= max) onSet(step ? n : Math.round(n)); }}
                              className="w-full bg-dark-900 border border-slate-700 rounded px-1.5 py-1 text-white font-mono focus:outline-none focus:border-blue-500" />
                          </label>
                        ))}
                      </div>
                    </div>
                  ))}
                  <div>
                    <div className="flex items-center justify-between mb-1">
                      <span className="text-slate-400 font-semibold">Line colours</span>
                      {Object.keys(ind.colors || {}).length > 0 && (
                        <button onClick={() => setInd((p) => ({ ...p, colors: {} }))} className="text-[10px] text-slate-400 hover:text-white underline">Default colours</button>
                      )}
                    </div>
                    <div className="grid grid-cols-2 gap-x-2 gap-y-1.5">
                      {COLOR_FIELDS.map(([label, key]) => (
                        <label key={key} className="flex items-center gap-1.5 cursor-pointer" title={`Colour of ${label}`}>
                          <input type="color" value={colorOf(key)} onChange={(e) => setColor(key, e.target.value)}
                            className="w-6 h-6 bg-transparent border border-slate-700 rounded cursor-pointer p-0 shrink-0" />
                          <span className="text-[10px] text-slate-300 truncate">{label}</span>
                        </label>
                      ))}
                    </div>
                  </div>
                  <div>
                    <div className="text-slate-400 font-semibold mb-1">Volume</div>
                    <div className="grid grid-cols-3 gap-1.5">
                      {[['MA length', 'ma', 1, 500], ['Opacity %', 'opacity', 5, 100], ['Height %', 'height', 5, 60]].map(([label, key, min, max]) => (
                        <label key={key} className="block">
                          <span className="text-[9px] text-slate-500">{label}</span>
                          <input type="number" value={vol[key]} min={min} max={max} step={1}
                            onChange={(e) => { const n = Math.round(Number(e.target.value)); if (Number.isFinite(n) && n >= min && n <= max) setVol(key, n); }}
                            className="w-full bg-dark-900 border border-slate-700 rounded px-1.5 py-1 text-white font-mono focus:outline-none focus:border-blue-500" />
                        </label>
                      ))}
                    </div>
                    <div className="grid grid-cols-3 gap-1.5 mt-1.5">
                      {[['Growing', 'up'], ['Falling', 'down'], ['MA colour', 'maColor']].map(([label, key]) => (
                        <label key={key} className="flex items-center gap-1.5 cursor-pointer">
                          <input type="color" value={vol[key]} onChange={(e) => setVol(key, e.target.value)}
                            className="w-6 h-6 bg-transparent border border-slate-700 rounded cursor-pointer p-0" />
                          <span className="text-[9px] text-slate-500">{label}</span>
                        </label>
                      ))}
                    </div>
                    <div className="mt-1.5 space-y-1">
                      {[['showMA', 'Show volume moving average'], ['prevClose', 'Colour bars by previous close'], ['labels', 'Value labels on price scale']].map(([key, label]) => (
                        <label key={key} className="flex items-center gap-2 text-slate-300 cursor-pointer">
                          <input type="checkbox" checked={!!vol[key]} onChange={(e) => setVol(key, e.target.checked)} className="accent-teal-500" />
                          {label}
                        </label>
                      ))}
                    </div>
                  </div>
                  <p className="text-[9px] text-slate-500">Saved on this device. Formulas match TradingView/Kite (Supertrend on Wilder ATR, BB on population std-dev, session-reset VWAP).</p>
                </div>
  );
}
