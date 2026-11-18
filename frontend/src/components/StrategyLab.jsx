import React, { useEffect, useRef, useState } from 'react';
import {
  Activity, Play, X, Code2, ListChecks, Sparkles, Upload, FileCode, CheckCircle2, AlertTriangle,
  Loader2, Save, Trash2, BookMarked, ChevronDown, ChevronRight, RotateCcw, Bell
} from 'lucide-react';
import CreateAlertModal from './alerts/CreateAlertModal';
import { apiFetch, getToken } from '../api';
import StockSearchAutocomplete from './StockSearchAutocomplete';
import BacktestResults from './strategy-lab/BacktestResults';

const DEFAULT_SETTINGS = {
  initial_capital: 100000,
  position_size_pct: 95,
  direction: 'long',
  stop_loss_pct: 0,
  take_profit_pct: 0,
  trailing_stop_pct: 0,
  slippage_bps: 5,
  max_bars_in_trade: 0,
  intraday: false
};

const EXAMPLES = [
  { label: 'EMA cross + RSI filter', entry: 'crossover(ema(close, 20), ema(close, 50)) and rsi(close, 14) < 70', exit: 'crossunder(ema(close, 20), ema(close, 50))' },
  { label: 'Breakout with volume', entry: 'close > prev(highest(high, 20)) and volume > 1.5 * sma(volume, 20)', exit: 'close < ema(close, 20)' },
  { label: 'Oversold bounce in uptrend', entry: 'close > sma(close, 200) and crossover(rsi(close, 14), 30)', exit: 'rsi(close, 14) > 65' },
  { label: 'VWAP reclaim (intraday)', entry: 'crossover(close, vwap(high, low, close, volume)) and adx(high, low, close) > 20', exit: 'crossunder(close, vwap(high, low, close, volume))' }
];

const inputCls = 'w-full bg-dark-950 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-blue-500';
const labelCls = 'text-[10px] uppercase tracking-wider text-slate-400 font-semibold block mb-1';

function NumField({ label, value, onChange, step = 1, min = 0, suffix, hint }) {
  return (
    <label className="block" title={hint}>
      <span className={labelCls}>{label}</span>
      <div className="relative">
        <input type="number" className={inputCls} value={value} step={step} min={min} onChange={(e) => onChange(e.target.value === '' ? 0 : Number(e.target.value))} />
        {suffix && <span className="absolute right-2 top-1/2 -translate-y-1/2 text-[10px] text-slate-500">{suffix}</span>}
      </div>
    </label>
  );
}

function ValidationBadge({ state }) {
  if (!state) return null;
  if (state.checking) return <span className="flex items-center gap-1 text-[10px] text-slate-400"><Loader2 size={11} className="animate-spin" /> checking</span>;
  if (state.valid) return <span className="flex items-center gap-1 text-[10px] text-emerald-400"><CheckCircle2 size={11} /> valid</span>;
  return <span className="flex items-start gap-1 text-[10px] text-rose-300"><AlertTriangle size={11} className="mt-px shrink-0" /> {state.error}</span>;
}

export default function StrategyLab({ activeSymbol = 'RELIANCE', onClose, onShowSignals, onAlertCreated }) {
  const [catalogue, setCatalogue] = useState(null);
  const [alertDraft, setAlertDraft] = useState(null);
  const [mode, setMode] = useState('preset'); // preset | rules | python
  const [symbol, setSymbol] = useState(activeSymbol);
  const [barInterval, setBarInterval] = useState('1d');
  const [period, setPeriod] = useState('2y');
  const [preset, setPreset] = useState('EMA_CROSS');
  const [entryRule, setEntryRule] = useState(EXAMPLES[0].entry);
  const [exitRule, setExitRule] = useState(EXAMPLES[0].exit);
  const [shortEntry, setShortEntry] = useState('');
  const [shortExit, setShortExit] = useState('');
  const [code, setCode] = useState('');
  const [fileName, setFileName] = useState('');
  const [settings, setSettings] = useState(DEFAULT_SETTINGS);
  const [showRef, setShowRef] = useState(false);
  const [validation, setValidation] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const [saved, setSaved] = useState([]);
  const [saveName, setSaveName] = useState('');
  const fileRef = useRef(null);
  const lastFocused = useRef('entry');
  const isLoggedIn = Boolean(getToken());

  const setS = (k, v) => setSettings((s) => ({ ...s, [k]: v }));

  useEffect(() => {
    apiFetch('/api/backtest/catalogue', { auth: false })
      .then((c) => {
        setCatalogue(c);
        setCode((prev) => prev || c.python_template);
      })
      .catch((e) => setError(e.message));
    if (getToken()) apiFetch('/api/strategies').then(setSaved).catch(() => {});
  }, []);

  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose?.();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  // Debounced live validation for rules / python
  useEffect(() => {
    if (mode === 'preset') { setValidation(null); return; }
    setValidation({ checking: true });
    const t = setTimeout(async () => {
      try {
        const body = mode === 'python' ? { mode, code } : { mode, entry_rule: entryRule, exit_rule: exitRule };
        setValidation(await apiFetch('/api/backtest/validate', { method: 'POST', body, auth: false }));
      } catch (e) {
        setValidation({ valid: false, error: e.message });
      }
    }, 500);
    return () => clearTimeout(t);
  }, [mode, entryRule, exitRule, code]);

  const run = async () => {
    setLoading(true);
    setError('');
    try {
      const body = { symbol: symbol.trim().toUpperCase(), interval: barInterval, period, mode, settings };
      if (mode === 'preset') body.preset = preset;
      if (mode === 'rules') Object.assign(body, { entry_rule: entryRule, exit_rule: exitRule, short_entry_rule: shortEntry, short_exit_rule: shortExit });
      if (mode === 'python') body.code = code;
      const res = await apiFetch('/api/backtest/run', { method: 'POST', body, auth: false, timeoutMs: 90000 });
      setResult(res.data);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const onUpload = (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    if (!f.name.endsWith('.py')) { setError('Please upload a .py file.'); return; }
    if (f.size > 20000) { setError('Script is larger than 20 KB.'); return; }
    const reader = new FileReader();
    reader.onload = () => { setCode(String(reader.result)); setFileName(f.name); setMode('python'); };
    reader.readAsText(f);
    e.target.value = '';
  };

  const insertFn = (sig) => {
    const snippet = sig.split(' ')[0].replace(/=\d+(\.\d+)?/g, '');
    const setter = lastFocused.current === 'exit' ? setExitRule : setEntryRule;
    setter((v) => (v ? `${v} and ${snippet}` : snippet));
  };

  const saveStrategy = async () => {
    const name = saveName.trim();
    if (!name) { setError('Name your strategy before saving.'); return; }
    try {
      await apiFetch('/api/strategies', {
        method: 'POST',
        body: { name, kind: mode === 'python' ? 'python' : 'rules', entry_rule: entryRule, exit_rule: exitRule, code: mode === 'python' ? code : '', settings }
      });
      setSaved(await apiFetch('/api/strategies'));
      setSaveName('');
    } catch (e) {
      setError(e.message);
    }
  };

  const loadStrategy = (s) => {
    setMode(s.kind === 'python' ? 'python' : 'rules');
    if (s.kind === 'python') setCode(s.code); else { setEntryRule(s.entry_rule); setExitRule(s.exit_rule); }
    setSettings({ ...DEFAULT_SETTINGS, ...(s.settings || {}) });
    setSaveName(s.name);
  };

  const deleteStrategy = async (id) => {
    if (!window.confirm('Delete this saved strategy?')) return;
    await apiFetch(`/api/strategies/${id}`, { method: 'DELETE' }).catch(() => {});
    setSaved((x) => x.filter((s) => s.id !== id));
  };

  const presetObj = catalogue?.presets.find((p) => p.id === preset);
  const canRun = !loading && symbol.trim() && (mode === 'preset' || validation?.valid !== false);

  return (
    <div className="fixed inset-0 z-50 bg-black/80 backdrop-blur-md flex items-stretch justify-center p-0 md:p-4">
      <div role="dialog" aria-label="Strategy Lab" className="bg-dark-800 border border-slate-700 w-full max-w-7xl md:rounded-2xl shadow-2xl flex flex-col overflow-hidden">
        {/* Header */}
        <div className="flex items-center gap-3 px-5 py-3 border-b border-slate-700 bg-dark-900 shrink-0">
          <div className="w-8 h-8 rounded-lg bg-blue-600 flex items-center justify-center text-white"><Activity size={17} /></div>
          <div className="flex-1 min-w-0">
            <h2 className="font-bold text-sm text-white">Strategy Lab</h2>
            <p className="text-[11px] text-slate-400 truncate">Write rules in plain text or upload a Python script — backtested with no look-ahead, Indian charges and slippage.</p>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800" aria-label="Close"><X size={17} /></button>
        </div>

        <div className="flex-1 flex flex-col lg:flex-row min-h-0">
          {/* ---------------- Config panel ---------------- */}
          <div className="lg:w-[420px] shrink-0 border-b lg:border-b-0 lg:border-r border-slate-800 overflow-y-auto p-4 space-y-4 bg-dark-900/40">
            {/* Market */}
            <div className="grid grid-cols-3 gap-2">
              <div className="col-span-3">
                <span className={labelCls}>Symbol</span>
                <StockSearchAutocomplete value={symbol} onChange={(v) => setSymbol(v.toUpperCase())} onSelect={(s) => setSymbol((s.symbol || s).toUpperCase())} placeholder="e.g. RELIANCE" />
              </div>
              <label className="col-span-1">
                <span className={labelCls}>Timeframe</span>
                <select className={inputCls} value={barInterval} onChange={(e) => setBarInterval(e.target.value)}>
                  {(catalogue?.intervals || ['5m', '15m', '30m', '1h', '1d', '1wk']).map((i) => <option key={i} value={i}>{i}</option>)}
                </select>
              </label>
              <label className="col-span-1">
                <span className={labelCls}>Period</span>
                <select className={inputCls} value={period} onChange={(e) => setPeriod(e.target.value)}>
                  {(catalogue?.periods || ['1y', '2y', '5y']).map((p) => <option key={p} value={p}>{p}</option>)}
                </select>
              </label>
              <label className="col-span-1">
                <span className={labelCls}>Direction</span>
                <select className={inputCls} value={settings.direction} onChange={(e) => setS('direction', e.target.value)}>
                  <option value="long">Long only</option>
                  <option value="short">Short only</option>
                  <option value="both">Long & short</option>
                </select>
              </label>
            </div>

            {/* Mode tabs */}
            <div className="grid grid-cols-3 gap-1 bg-dark-950 p-1 rounded-lg border border-slate-800">
              {[['preset', 'Presets', Sparkles], ['rules', 'Rule builder', ListChecks], ['python', 'Python', Code2]].map(([k, l, Icon]) => (
                <button key={k} onClick={() => setMode(k)} className={`flex items-center justify-center gap-1.5 py-1.5 rounded-md text-xs font-semibold transition-colors ${mode === k ? 'bg-blue-600 text-white' : 'text-slate-400 hover:text-white'}`}>
                  <Icon size={13} /> {l}
                </button>
              ))}
            </div>

            {mode === 'preset' && (
              <div className="space-y-2">
                <div className="grid grid-cols-2 gap-1.5">
                  {(catalogue?.presets || []).map((p) => (
                    <button key={p.id} onClick={() => setPreset(p.id)} className={`text-left px-2.5 py-2 rounded-lg border text-[11px] transition-colors ${preset === p.id ? 'border-blue-500 bg-blue-500/10 text-white' : 'border-slate-800 text-slate-300 hover:border-slate-600'}`}>{p.label}</button>
                  ))}
                </div>
                {presetObj && (
                  <div className="text-[10px] font-mono bg-dark-950 border border-slate-800 rounded-lg p-2 space-y-1 text-slate-400">
                    <div><span className="text-emerald-400">entry:</span> {presetObj.entry}</div>
                    <div><span className="text-rose-400">exit:</span> {presetObj.exit}</div>
                    <button onClick={() => { setEntryRule(presetObj.entry); setExitRule(presetObj.exit); setMode('rules'); }} className="text-blue-400 hover:text-blue-300 font-sans">Customise these rules →</button>
                  </div>
                )}
              </div>
            )}

            {mode === 'rules' && (
              <div className="space-y-2.5">
                <label className="block">
                  <span className={labelCls}><span className="text-emerald-400">Enter long when</span></span>
                  <textarea rows={2} spellCheck={false} onFocus={() => (lastFocused.current = 'entry')} className={`${inputCls} font-mono`} value={entryRule} onChange={(e) => setEntryRule(e.target.value)} />
                </label>
                <label className="block">
                  <span className={labelCls}><span className="text-rose-400">Exit when</span> <span className="normal-case text-slate-500">(optional if you set a stop/target)</span></span>
                  <textarea rows={2} spellCheck={false} onFocus={() => (lastFocused.current = 'exit')} className={`${inputCls} font-mono`} value={exitRule} onChange={(e) => setExitRule(e.target.value)} />
                </label>
                {settings.direction === 'both' && (
                  <div className="grid grid-cols-1 gap-2">
                    <label className="block">
                      <span className={labelCls}>Enter short when <span className="normal-case text-slate-500">(blank = mirror of exit)</span></span>
                      <textarea rows={1} spellCheck={false} className={`${inputCls} font-mono`} value={shortEntry} onChange={(e) => setShortEntry(e.target.value)} />
                    </label>
                    <label className="block">
                      <span className={labelCls}>Cover short when</span>
                      <textarea rows={1} spellCheck={false} className={`${inputCls} font-mono`} value={shortExit} onChange={(e) => setShortExit(e.target.value)} />
                    </label>
                  </div>
                )}
                <ValidationBadge state={validation} />
                <div className="flex flex-wrap gap-1">
                  {EXAMPLES.map((ex) => (
                    <button key={ex.label} onClick={() => { setEntryRule(ex.entry); setExitRule(ex.exit); }} className="px-2 py-0.5 rounded-full border border-slate-700 text-[10px] text-slate-300 hover:border-blue-500 hover:text-white">{ex.label}</button>
                  ))}
                </div>
                <button onClick={() => setShowRef((v) => !v)} className="flex items-center gap-1 text-[11px] text-blue-400 hover:text-blue-300">
                  {showRef ? <ChevronDown size={12} /> : <ChevronRight size={12} />} Function reference (click to insert)
                </button>
                {showRef && catalogue && (
                  <div className="bg-dark-950 border border-slate-800 rounded-lg p-2 max-h-56 overflow-y-auto space-y-0.5">
                    <div className="text-[10px] text-slate-500 mb-1">Variables: {catalogue.variables.join(', ')} · Operators: {catalogue.operators.join(' ')}</div>
                    {catalogue.functions.map((f) => (
                      <button key={f.name} onClick={() => insertFn(f.signature)} className="block w-full text-left text-[10px] font-mono text-slate-300 hover:text-white hover:bg-slate-800/60 rounded px-1 py-0.5">{f.signature}</button>
                    ))}
                  </div>
                )}
              </div>
            )}

            {mode === 'python' && (
              <div className="space-y-2">
                <div className="flex items-center gap-1.5">
                  <button onClick={() => fileRef.current?.click()} className="flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-700 text-[11px] text-slate-200 hover:border-blue-500"><Upload size={12} /> Upload .py</button>
                  <button onClick={() => { setCode(catalogue?.python_template || ''); setFileName(''); }} className="flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-700 text-[11px] text-slate-300 hover:border-blue-500"><RotateCcw size={12} /> Template</button>
                  {fileName && <span className="flex items-center gap-1 text-[10px] text-slate-400 truncate"><FileCode size={11} /> {fileName}</span>}
                  <input ref={fileRef} type="file" accept=".py,text/x-python" className="hidden" onChange={onUpload} />
                </div>
                <textarea
                  rows={16}
                  spellCheck={false}
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Tab') {
                      e.preventDefault();
                      const el = e.target;
                      const { selectionStart: s0, selectionEnd: s1 } = el;
                      const next = code.slice(0, s0) + '    ' + code.slice(s1);
                      setCode(next);
                      requestAnimationFrame(() => { el.selectionStart = el.selectionEnd = s0 + 4; });
                    }
                  }}
                  className={`${inputCls} font-mono text-[11px] leading-relaxed`}
                />
                <ValidationBadge state={validation} />
                <p className="text-[10px] text-slate-500 leading-relaxed">
                  Define <code className="text-cyan-300">generate_signals(df)</code>. Allowed imports: numpy, pandas, math, statistics. Helpers are available as <code className="text-cyan-300">ta</code>. Scripts run in an isolated sandbox with a 20s limit — file, network and OS access are blocked.
                </p>
              </div>
            )}

            {/* Risk & sizing */}
            <div className="border-t border-slate-800 pt-3">
              <div className="text-[11px] font-semibold text-slate-200 mb-2">Risk, sizing & costs</div>
              <div className="grid grid-cols-3 gap-2">
                <NumField label="Capital" value={settings.initial_capital} step={10000} onChange={(v) => setS('initial_capital', v)} suffix="₹" />
                <NumField label="Size / trade" value={settings.position_size_pct} onChange={(v) => setS('position_size_pct', v)} suffix="%" hint="% of current equity per position" />
                <NumField label="Slippage" value={settings.slippage_bps} onChange={(v) => setS('slippage_bps', v)} suffix="bps" hint="Basis points per fill (5 = 0.05%)" />
                <NumField label="Stop loss" value={settings.stop_loss_pct} step={0.5} onChange={(v) => setS('stop_loss_pct', v)} suffix="%" />
                <NumField label="Target" value={settings.take_profit_pct} step={0.5} onChange={(v) => setS('take_profit_pct', v)} suffix="%" />
                <NumField label="Trailing" value={settings.trailing_stop_pct} step={0.5} onChange={(v) => setS('trailing_stop_pct', v)} suffix="%" />
                <NumField label="Max bars" value={settings.max_bars_in_trade} onChange={(v) => setS('max_bars_in_trade', v)} hint="Exit after N bars (0 = off)" />
                <label className="col-span-2 flex items-center gap-2 text-[11px] text-slate-300 mt-4">
                  <input type="checkbox" checked={settings.intraday} onChange={(e) => setS('intraday', e.target.checked)} className="accent-blue-600" />
                  Square off at session end (intraday)
                </label>
              </div>
            </div>

            {/* Saved strategies */}
            {mode !== 'preset' && (
              <div className="border-t border-slate-800 pt-3 space-y-2">
                <div className="text-[11px] font-semibold text-slate-200 flex items-center gap-1"><BookMarked size={12} /> My strategies</div>
                {isLoggedIn ? (
                  <>
                    <div className="flex gap-1.5">
                      <input className={inputCls} placeholder="Strategy name" value={saveName} onChange={(e) => setSaveName(e.target.value)} maxLength={80} />
                      <button onClick={saveStrategy} className="flex items-center gap-1 px-3 rounded-lg bg-slate-700 hover:bg-slate-600 text-xs text-white"><Save size={12} /> Save</button>
                    </div>
                    {saved.map((s) => (
                      <div key={s.id} className="flex items-center gap-2 text-[11px] bg-dark-950 border border-slate-800 rounded-lg px-2 py-1">
                        <button onClick={() => loadStrategy(s)} className="flex-1 text-left text-slate-200 hover:text-white truncate">{s.name}</button>
                        <span className="text-[9px] uppercase text-slate-500">{s.kind}</span>
                        <button onClick={() => deleteStrategy(s.id)} className="text-slate-500 hover:text-rose-400" aria-label={`Delete ${s.name}`}><Trash2 size={11} /></button>
                      </div>
                    ))}
                  </>
                ) : (
                  <div className="text-[10px] text-slate-500">Log in to save strategies to your account.</div>
                )}
              </div>
            )}
          </div>

          {/* ---------------- Results ---------------- */}
          <div className="flex-1 min-w-0 flex flex-col">
            <div className="px-4 py-2.5 border-b border-slate-800 flex items-center gap-3 bg-dark-900/40">
              <button
                onClick={run}
                disabled={!canRun}
                className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:bg-slate-700 disabled:text-slate-400 text-white text-xs font-bold"
              >
                {loading ? <Loader2 size={14} className="animate-spin" /> : <Play size={14} />} {loading ? 'Running backtest…' : 'Run backtest'}
              </button>
              <button
                onClick={() => setAlertDraft({
                  symbol: symbol.trim().toUpperCase(), interval: barInterval, mode, preset,
                  entry_rule: entryRule, exit_rule: exitRule, short_entry_rule: shortEntry, short_exit_rule: shortExit,
                  code: mode === 'python' ? code : '', settings,
                  label: mode === 'preset' ? (presetObj?.label || preset) : mode === 'python' ? (fileName || 'Python script') : 'Custom rules',
                })}
                disabled={!canRun || !isLoggedIn}
                title={isLoggedIn ? 'Turn this strategy into a live BUY/SELL alert' : 'Log in to create alerts'}
                className="flex items-center gap-1.5 px-3 py-2 rounded-lg bg-amber-500/90 hover:bg-amber-400 disabled:bg-slate-700 disabled:text-slate-400 text-amber-950 text-xs font-bold"
              >
                <Bell size={14} /> Create alert
              </button>
              <span className="text-[11px] text-slate-500 hidden sm:block">Signals fill at the next bar's open · stops checked intrabar · NSE charges included</span>
            </div>
            <div className="flex-1 overflow-y-auto p-4">
              {error && (
                <div className="mb-3 flex items-start gap-2 text-xs text-rose-200 bg-rose-950/40 border border-rose-800/60 rounded-lg px-3 py-2">
                  <AlertTriangle size={14} className="mt-px shrink-0" /> {error}
                </div>
              )}
              {result ? (
                <BacktestResults r={result} />
              ) : (
                !loading && (
                  <div className="h-full flex flex-col items-center justify-center text-center text-slate-500 gap-2 py-16">
                    <Activity size={28} className="text-slate-600" />
                    <div className="text-sm text-slate-300">Pick a preset, type your own rules, or upload a Python strategy</div>
                    <div className="text-xs max-w-md">Example: <code className="text-cyan-300">crossover(ema(close, 20), ema(close, 50)) and rsi(close, 14) &lt; 70</code></div>
                  </div>
                )
              )}
            </div>
          </div>
        </div>
      </div>
      {alertDraft && (
        <CreateAlertModal
          strategy={alertDraft}
          onClose={() => setAlertDraft(null)}
          onCreated={(a) => onAlertCreated?.(a)}
          onShowOnChart={onShowSignals}
        />
      )}
    </div>
  );
}
