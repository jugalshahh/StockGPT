import React, { useEffect, useMemo, useState } from 'react';
import { History, Loader2, Search, Bot, User, AlertTriangle, ChevronRight } from 'lucide-react';
import { apiFetch, getToken } from '../../api';

// Saved backtests (e.g. the Autopilot bot's night lab). Opening a run shows the engine's saved result;
// Strategy Lab can then re-run it with the same inputs to confirm the numbers.

const fmtPct = (v, d = 1) => (v === null || v === undefined || Number.isNaN(Number(v)) ? '–' : `${Number(v) >= 0 ? '+' : ''}${Number(v).toFixed(d)}%`);
const fmtNum = (v, d = 2) => (v === null || v === undefined || Number.isNaN(Number(v)) ? '–' : Number(v).toFixed(d));
const fmtWhen = (iso) => {
  if (!iso) return '';
  const d = new Date(iso);
  return d.toLocaleString('en-IN', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata' });
};
const batchTitle = (b) => {
  const m = /^night-lab-(\d{4}-\d{2}-\d{2})$/.exec(b.batch || '');
  if (m) return `Night lab · ${new Date(`${m[1]}T00:00:00`).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' })}`;
  return b.batch || 'Saved runs';
};

export default function BacktestHistory({ onOpenRun }) {
  const loggedIn = Boolean(getToken());
  const [batches, setBatches] = useState(null);
  const [active, setActive] = useState(null);
  const [runs, setRuns] = useState([]);
  const [filter, setFilter] = useState('');
  const [runId, setRunId] = useState('');
  const [loading, setLoading] = useState(false);
  const [opening, setOpening] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    if (!loggedIn) { setBatches([]); return; }
    apiFetch('/api/backtest/history/batches')
      .then((b) => { setBatches(b); if (b.length) setActive(b[0]); })
      .catch((e) => { setBatches([]); setError(e.message); });
  }, [loggedIn]);

  useEffect(() => {
    if (!active) return;
    setLoading(true);
    apiFetch(`/api/backtest/history?batch=${encodeURIComponent(active.batch)}&limit=1000`)
      .then(setRuns)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [active]);

  const shown = useMemo(() => {
    const q = filter.trim().toUpperCase();
    if (!q) return runs;
    return runs.filter((r) => r.symbol.includes(q) || (r.label || '').toUpperCase().includes(q) || r.run_id.includes(q));
  }, [runs, filter]);

  const open = async (id) => {
    const rid = id.trim().toUpperCase();
    if (!rid) return;
    setOpening(rid);
    setError('');
    try {
      onOpenRun(await apiFetch(`/api/backtest/history/${encodeURIComponent(rid)}`, { auth: false }));
    } catch (e) {
      setError(e.message);
    } finally {
      setOpening('');
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex items-start gap-3">
        <div className="w-8 h-8 rounded-lg bg-slate-800 flex items-center justify-center text-blue-300 shrink-0"><History size={16} /></div>
        <div>
          <h3 className="text-sm font-bold text-white">Backtest history</h3>
          <p className="text-[11px] text-slate-400 leading-relaxed">
            Backtests saved by the Autopilot bot, exactly as the engine returned them. Open a run to see its full result,
            then press <span className="text-slate-200">Re-run now</span> to check the numbers yourself.
          </p>
        </div>
      </div>

      {/* Open by ID: works from any account */}
      <div className="bg-dark-950 border border-slate-800 rounded-xl p-3">
        <div className="text-[10px] uppercase tracking-wider text-slate-400 font-semibold mb-1.5">Open a run by its ID</div>
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); open(runId); }}>
          <input
            value={runId}
            onChange={(e) => setRunId(e.target.value)}
            placeholder="e.g. BT-7F3K2Q9X (printed in the bot's PDF report)"
            className="flex-1 bg-dark-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-blue-500"
          />
          <button type="submit" disabled={!runId.trim() || Boolean(opening)} className="flex items-center gap-1.5 px-3 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:bg-slate-700 text-xs font-bold text-white">
            {opening === runId.trim().toUpperCase() ? <Loader2 size={12} className="animate-spin" /> : <Search size={12} />} Open
          </button>
        </form>
      </div>

      {error && (
        <div className="flex items-start gap-2 text-xs text-rose-200 bg-rose-950/40 border border-rose-800/60 rounded-lg px-3 py-2">
          <AlertTriangle size={14} className="mt-px shrink-0" /> {error}
        </div>
      )}

      {!loggedIn && (
        <div className="text-xs text-slate-400 bg-dark-950 border border-slate-800 rounded-xl p-3">
          Log in with the bot's StockGPT account to browse every run it saved, or open a single run by its ID above.
        </div>
      )}

      {loggedIn && batches === null && <div className="flex items-center gap-2 text-xs text-slate-400"><Loader2 size={13} className="animate-spin" /> Loading history…</div>}
      {loggedIn && batches && batches.length === 0 && !error && (
        <div className="text-xs text-slate-400 bg-dark-950 border border-slate-800 rounded-xl p-3">
          No saved backtests on this account yet. The bot saves its night-lab runs here once it runs with this account.
        </div>
      )}

      {loggedIn && batches && batches.length > 0 && (
        <div className="grid grid-cols-1 xl:grid-cols-[220px_1fr] gap-3">
          <div className="space-y-1">
            {batches.map((b) => (
              <button
                key={`${b.batch}|${b.source}`}
                onClick={() => { setActive(b); setFilter(''); }}
                className={`w-full text-left px-3 py-2 rounded-lg border transition-colors ${active && active.batch === b.batch && active.source === b.source ? 'border-blue-500 bg-blue-500/10' : 'border-slate-800 hover:border-slate-600'}`}
              >
                <div className="flex items-center gap-1.5 text-xs font-semibold text-white">
                  {b.source === 'bot' ? <Bot size={12} className="text-blue-300" /> : <User size={12} className="text-slate-400" />} {batchTitle(b)}
                </div>
                <div className="text-[10px] text-slate-400 mt-0.5">{b.runs} runs · {fmtWhen(b.last_at)}</div>
              </button>
            ))}
          </div>

          <div className="min-w-0">
            <div className="flex items-center gap-2 mb-2">
              <input
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
                placeholder="Filter by stock, strategy or run ID"
                className="flex-1 bg-dark-950 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-blue-500"
              />
              <span className="text-[10px] text-slate-500 whitespace-nowrap">{shown.length} of {runs.length}</span>
            </div>
            <div className="overflow-x-auto border border-slate-800 rounded-xl">
              <table className="w-full text-[11px]">
                <thead className="bg-dark-950 text-slate-400">
                  <tr>
                    {['Run ID', 'Stock', 'Strategy', 'Trades', 'Win rate', 'PF', 'Return', 'Period', ''].map((h) => (
                      <th key={h} className={`px-2.5 py-2 font-semibold ${['Trades', 'Win rate', 'PF', 'Return'].includes(h) ? 'text-right' : 'text-left'}`}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {loading && (
                    <tr><td colSpan={9} className="px-3 py-4 text-slate-400"><Loader2 size={13} className="inline animate-spin mr-1" /> Loading runs…</td></tr>
                  )}
                  {!loading && shown.map((r) => {
                    const s = r.summary || {};
                    const ret = Number(s.total_return_pct);
                    return (
                      <tr key={r.run_id} onClick={() => open(r.run_id)} className="border-t border-slate-800 hover:bg-slate-800/40 cursor-pointer">
                        <td className="px-2.5 py-1.5 font-mono text-blue-300 whitespace-nowrap">{opening === r.run_id ? <Loader2 size={11} className="inline animate-spin" /> : r.run_id}</td>
                        <td className="px-2.5 py-1.5 font-semibold text-white">{r.symbol}</td>
                        <td className="px-2.5 py-1.5 text-slate-300">{r.label}</td>
                        <td className="px-2.5 py-1.5 text-right text-slate-200">{s.total_trades ?? '–'}</td>
                        <td className="px-2.5 py-1.5 text-right text-slate-200">{fmtNum(s.win_rate, 1)}%</td>
                        <td className="px-2.5 py-1.5 text-right text-slate-200">{fmtNum(s.profit_factor)}</td>
                        <td className={`px-2.5 py-1.5 text-right font-semibold ${ret > 0 ? 'text-emerald-400' : ret < 0 ? 'text-rose-400' : 'text-slate-300'}`}>{fmtPct(s.total_return_pct)}</td>
                        <td className="px-2.5 py-1.5 text-slate-400 whitespace-nowrap">{r.interval} · {s.start || ''} → {s.end || ''}</td>
                        <td className="px-2 py-1.5 text-slate-500"><ChevronRight size={12} /></td>
                      </tr>
                    );
                  })}
                  {!loading && shown.length === 0 && (
                    <tr><td colSpan={9} className="px-3 py-4 text-slate-500">No runs match.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
