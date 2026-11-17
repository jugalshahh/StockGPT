import React, { useEffect, useMemo, useState } from 'react';
import { BookOpen, Star, Loader2, RefreshCw } from 'lucide-react';
import { apiFetch } from '../../api';

const fmtINR = (v) => `${v >= 0 ? '+' : '-'}₹${Math.abs(v || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;

function StatTile({ label, value, tone }) {
  return (
    <div className="bg-dark-900/70 border border-slate-800 rounded-lg px-3 py-2">
      <div className="text-[10px] uppercase tracking-wider text-slate-500">{label}</div>
      <div className={`font-mono text-sm font-semibold ${tone || 'text-white'}`}>{value}</div>
    </div>
  );
}

function BucketTable({ title, data }) {
  const rows = Object.entries(data || {}).sort((a, b) => b[1].pnl - a[1].pnl);
  return (
    <div className="bg-dark-900/50 border border-slate-800 rounded-lg overflow-hidden">
      <div className="px-3 py-1.5 text-[11px] font-semibold text-slate-300 border-b border-slate-800">{title}</div>
      {rows.length === 0 ? (
        <div className="px-3 py-3 text-[11px] text-slate-500">Journal some closing trades to see this.</div>
      ) : (
        <table className="w-full text-[11px] font-mono">
          <tbody>
            {rows.map(([k, b]) => (
              <tr key={k} className="border-b border-slate-800/60 last:border-0">
                <td className="px-3 py-1 font-sans text-slate-200">{k}</td>
                <td className="px-2 py-1 text-right text-slate-400">{b.trades}×</td>
                <td className="px-2 py-1 text-right text-slate-400">{b.win_rate}%</td>
                <td className={`px-3 py-1 text-right font-semibold ${b.pnl >= 0 ? 'text-emerald-400' : 'text-rose-400'}`}>{fmtINR(b.pnl)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

export default function JournalTab({ trades = [], onOpenJournal, refreshKey }) {
  const [stats, setStats] = useState(null);
  const [loading, setLoading] = useState(false);
  const [filter, setFilter] = useState('all'); // all | journaled | missing

  const load = async () => {
    setLoading(true);
    try {
      setStats(await apiFetch('/api/journal-stats'));
    } catch { /* shown as empty */ } finally {
      setLoading(false);
    }
  };
  useEffect(() => { load(); }, [refreshKey]);

  const list = useMemo(() => {
    if (filter === 'journaled') return trades.filter((t) => t.has_journal);
    if (filter === 'missing') return trades.filter((t) => !t.has_journal);
    return trades;
  }, [trades, filter]);

  return (
    <div className="h-full flex flex-col lg:flex-row gap-3 p-1 select-text">
      {/* Insights */}
      <div className="lg:w-[46%] space-y-2 overflow-y-auto">
        <div className="flex items-center justify-between">
          <span className="text-xs font-semibold text-white flex items-center gap-1.5"><BookOpen size={13} className="text-amber-400" /> Journal insights</span>
          <button onClick={load} className="p-1 text-slate-500 hover:text-white" title="Refresh"><RefreshCw size={12} className={loading ? 'animate-spin' : ''} /></button>
        </div>
        {!stats && loading ? (
          <div className="flex items-center gap-2 text-xs text-slate-500 p-3"><Loader2 size={13} className="animate-spin" /> Loading…</div>
        ) : stats ? (
          <>
            <div className="grid grid-cols-3 gap-2">
              <StatTile label="Net realized" value={fmtINR(stats.net_realized_pnl)} tone={stats.net_realized_pnl >= 0 ? 'text-emerald-400' : 'text-rose-400'} />
              <StatTile label="Win rate" value={`${stats.win_rate}%`} />
              <StatTile label="Profit factor" value={stats.profit_factor ?? '—'} />
              <StatTile label="Avg win" value={fmtINR(stats.avg_win)} tone="text-emerald-400" />
              <StatTile label="Avg loss" value={fmtINR(stats.avg_loss)} tone="text-rose-400" />
              <StatTile label="Journaled" value={`${stats.journaled_trades}/${stats.total_trades}`} />
            </div>
            <BucketTable title="P&L by setup" data={stats.by_setup} />
            <BucketTable title="P&L by emotion" data={stats.by_emotion} />
            <BucketTable title="Plan discipline" data={stats.by_plan} />
          </>
        ) : (
          <div className="text-xs text-slate-500 p-3">Couldn't load stats.</div>
        )}
      </div>

      {/* Trades to journal */}
      <div className="flex-1 min-w-0 flex flex-col">
        <div className="flex items-center gap-1.5 mb-2">
          {[['all', 'All trades'], ['missing', 'Not journaled'], ['journaled', 'Journaled']].map(([k, l]) => (
            <button key={k} onClick={() => setFilter(k)} className={`px-2.5 py-0.5 rounded-full text-[11px] border ${filter === k ? 'bg-blue-600 border-blue-500 text-white' : 'border-slate-700 text-slate-400 hover:text-white'}`}>{l}</button>
          ))}
        </div>
        <div className="flex-1 overflow-y-auto divide-y divide-slate-800/60 border border-slate-800 rounded-lg">
          {list.length === 0 && <div className="p-4 text-xs text-slate-500 text-center">No trades here yet.</div>}
          {list.map((t) => (
            <button key={t.id} onClick={() => onOpenJournal(t)} className="w-full text-left px-3 py-2 hover:bg-slate-800/40 flex items-center gap-3">
              <span className={`text-[10px] font-bold w-9 ${t.order_type === 'BUY' ? 'text-emerald-400' : 'text-rose-400'}`}>{t.order_type}</span>
              <span className="text-xs font-bold text-white w-24 truncate">{t.symbol}</span>
              <span className="text-[11px] font-mono text-slate-400 flex-1 truncate">
                {t.quantity} @ ₹{Number(t.price).toFixed(2)} · {new Date(t.timestamp).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: '2-digit' })}
              </span>
              {t.journal?.setup && <span className="hidden md:inline text-[10px] px-1.5 rounded bg-blue-500/10 text-blue-300 border border-blue-500/20">{t.journal.setup}</span>}
              {t.journal?.rating > 0 && <span className="flex items-center text-[10px] text-amber-400"><Star size={10} className="fill-amber-400" />{t.journal.rating}</span>}
              <span className={`text-[10px] px-1.5 py-0.5 rounded ${t.has_journal ? 'bg-emerald-500/10 text-emerald-300' : 'bg-slate-800 text-slate-400'}`}>{t.has_journal ? 'Edit' : '+ Journal'}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
