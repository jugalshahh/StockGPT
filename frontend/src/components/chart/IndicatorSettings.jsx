import React from 'react';

/** Editable indicator parameters (EMA lengths, RSI, Supertrend, Bollinger Bands, MACD). */
export default function IndicatorSettings({ ind, setInd, defaults }) {
  const DEFAULT_IND = defaults;
  return (
    <div className="absolute left-0 top-7 z-40 w-72 bg-dark-800 border border-slate-700 rounded-xl shadow-2xl p-3 text-[11px] space-y-2" onMouseDown={(e) => e.stopPropagation()}>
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
                  <p className="text-[9px] text-slate-500">Saved on this device. Formulas match TradingView/Kite (Supertrend on Wilder ATR, BB on population std-dev, session-reset VWAP).</p>
                </div>
  );
}
