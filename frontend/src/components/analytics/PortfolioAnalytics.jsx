import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Loader2, RefreshCw, Trophy } from 'lucide-react';
import { apiFetch } from '../../api';

const pct = (v) => (v === null || v === undefined ? '—' : `${v > 0 ? '+' : ''}${Number(v).toFixed(2)}%`);
const inr = (v) => (v === null || v === undefined ? '—' : `₹${Number(v).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`);
const tone = (v) => (v === null || v === undefined ? 'text-slate-200' : v >= 0 ? 'text-emerald-400' : 'text-rose-400');
const SECTOR_COLORS = ['#10b981', '#3b82f6', '#f59e0b', '#a855f7', '#ef4444', '#14b8a6', '#eab308', '#6366f1', '#ec4899', '#64748b'];

function Tile({ label, value, cls, hint }) {
  return (
    <div className="bg-dark-900/70 border border-slate-800 rounded-lg px-3 py-2 min-w-[120px]" title={hint}>
      <div className="text-[10px] uppercase tracking-wider text-slate-500">{label}</div>
      <div className={`text-sm font-semibold tabular-nums ${cls || 'text-slate-100'}`}>{value}</div>
    </div>
  );
}

function VsNifty({ series }) {
  const W = 560, H = 170, P = { l: 40, r: 10, t: 10, b: 20 };
  const view = useMemo(() => {
    if (!series || series.length < 2) return null;
    const a = series.map((r) => r.portfolio_index), b = series.map((r) => r.nifty_index);
    let lo = Math.min(...a, ...b), hi = Math.max(...a, ...b);
    if (hi - lo < 0.5) { hi += 0.5; lo -= 0.5; }
    const x = (i) => P.l + (i / (series.length - 1)) * (W - P.l - P.r);
    const y = (v) => P.t + (1 - (v - lo) / (hi - lo)) * (H - P.t - P.b);
    const path = (arr) => arr.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
    return { pa: path(a), pb: path(b), y, lo, hi, x };
  }, [series]);
  if (!view) return <div className="h-[170px] flex items-center justify-center text-xs text-slate-500">The comparison appears after your first full trading day.</div>;
  const ticks = [view.lo, (view.lo + view.hi) / 2, view.hi];
  const labelIdx = [0, Math.floor((series.length - 1) / 2), series.length - 1];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Portfolio versus NIFTY 50, both starting at 100">
      {ticks.map((v) => (
        <g key={v}>
          <line x1={P.l} x2={W - P.r} y1={view.y(v)} y2={view.y(v)} stroke="currentColor" className="text-slate-700/50" strokeWidth="0.5" />
          <text x={P.l - 4} y={view.y(v) + 3} textAnchor="end" fontSize="9" className="fill-slate-500">{v.toFixed(1)}</text>
        </g>
      ))}
      {labelIdx.map((i) => (
        <text key={i} x={view.x(i)} y={H - 5} textAnchor={i === 0 ? 'start' : i === series.length - 1 ? 'end' : 'middle'} fontSize="9" className="fill-slate-500">
          {new Date(series[i].date).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })}
        </text>
      ))}
      <line x1={P.l} x2={W - P.r} y1={view.y(100)} y2={view.y(100)} stroke="#94a3b8" strokeDasharray="3 3" strokeWidth="0.7" />
      <path d={view.pb} fill="none" stroke="#94a3b8" strokeWidth="1.5" />
      <path d={view.pa} fill="none" stroke="#10b981" strokeWidth="2" />
      <g fontSize="10">
        <line x1={P.l + 8} x2={P.l + 22} y1={P.t + 6} y2={P.t + 6} stroke="#10b981" strokeWidth="2" />
        <text x={P.l + 26} y={P.t + 9} className="fill-slate-300">Your portfolio</text>
        <line x1={P.l + 110} x2={P.l + 124} y1={P.t + 6} y2={P.t + 6} stroke="#94a3b8" strokeWidth="1.5" />
        <text x={P.l + 128} y={P.t + 9} className="fill-slate-300">NIFTY 50</text>
      </g>
    </svg>
  );
}

function Leaderboard() {
  const [lb, setLb] = useState(null);
  const [err, setErr] = useState('');
  useEffect(() => { apiFetch('/api/leaderboard', { timeoutMs: 60000 }).then(setLb).catch((e) => setErr(e.message)); }, []);
  if (err) return <div className="text-[11px] text-slate-500">{err}</div>;
  if (!lb) return <div className="text-[11px] text-slate-500 flex items-center gap-1.5"><Loader2 size={12} className="animate-spin" /> Loading leaderboard…</div>;
  return (
    <div>
      <div className="flex items-center gap-1.5 text-[11px] text-slate-400 mb-1.5"><Trophy size={12} className="text-amber-400" /> Leaderboard · {lb.participants} traders
        {lb.me && <span className="ml-auto text-slate-300">You: <b className="text-amber-300">#{lb.me.rank}</b> ({pct(lb.me.return_pct)})</span>}
      </div>
      {lb.top.length === 0 ? <div className="text-[11px] text-slate-500">No ranked traders yet. Registered accounts appear after their first trade.</div> : (
        <table className="w-full text-[11px]">
          <tbody>
            {lb.top.slice(0, 10).map((r) => (
              <tr key={r.username} className={`border-t border-slate-800/70 ${lb.me?.username === r.username ? 'bg-amber-500/10' : ''}`}>
                <td className="py-1 pr-2 text-slate-500 w-6">{r.rank}</td>
                <td className="py-1 text-slate-200 truncate">{r.username}</td>
                <td className={`py-1 text-right tabular-nums ${tone(r.return_pct)}`}>{pct(r.return_pct)}</td>
                <td className="py-1 pl-3 text-right text-slate-500 tabular-nums">{r.trades} trades</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="mt-1 text-[10px] text-slate-500">{lb.note}</p>
    </div>
  );
}

/** Portfolio analytics: XIRR, time-weighted return vs NIFTY 50, risk, and sector split. */
export default function PortfolioAnalytics() {
  const [a, setA] = useState(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState('');
  const load = useCallback(async () => {
    setLoading(true); setErr('');
    try { setA(await apiFetch('/api/portfolio/analytics', { timeoutMs: 60000 })); } catch (e) { setErr(e.message); } finally { setLoading(false); }
  }, []);
  useEffect(() => { load(); }, [load]);

  if (!a) {
    return (
      <div className="p-4 text-xs text-slate-400 flex items-center gap-2">
        {loading ? <><Loader2 size={13} className="animate-spin" /> Crunching your trades…</> : err ? <span className="text-rose-400">{err}</span> : null}
      </div>
    );
  }
  return (
    <div className="p-2 space-y-3">
      <div className="flex flex-wrap gap-2 items-stretch">
        <Tile label="Account value" value={inr(a.value_now)} hint={a.options_value ? `Includes options marked to market: ${inr(a.options_value)}` : undefined} />
        <Tile label="Return" value={`${inr(a.absolute_return)} (${pct(a.absolute_return_pct)})`} cls={tone(a.absolute_return)} hint={`On ${inr(a.capital_contributed)} capital put in (top-ups are not profit)`} />
        <Tile label="XIRR" value={pct(a.xirr_pct)} cls={tone(a.xirr_pct)} hint={a.xirr_note} />
        <Tile label="Time-weighted" value={pct(a.twr_pct)} cls={tone(a.twr_pct)} hint="Return of your decisions, independent of when cash was added" />
        <Tile label="NIFTY 50 same period" value={pct(a.nifty_return_pct)} cls={tone(a.nifty_return_pct)} />
        <Tile label="vs NIFTY" value={pct(a.outperformance_pct)} cls={tone(a.outperformance_pct)} />
        <Tile label="Max drawdown" value={pct(a.max_drawdown_pct)} cls="text-rose-300" hint={a.nifty_max_drawdown_pct != null ? `NIFTY 50: ${pct(a.nifty_max_drawdown_pct)}` : undefined} />
        <Tile label="Volatility (ann.)" value={a.volatility_pct == null ? '—' : `${a.volatility_pct}%`} />
        <Tile label="Beta vs NIFTY" value={a.beta_vs_nifty ?? a.holdings_beta ?? '—'} hint={a.beta_vs_nifty == null && a.holdings_beta != null ? 'Weighted beta of current holdings (not enough daily history yet)' : 'From daily returns'} />
        <button onClick={load} className="self-center p-1.5 rounded hover:bg-slate-800 text-slate-400" title="Refresh" aria-label="Refresh analytics">
          <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
        </button>
      </div>
      <div className="grid lg:grid-cols-[3fr_2fr] gap-3">
        <div className="bg-dark-900/50 border border-slate-800 rounded-lg p-2">
          <div className="text-[11px] text-slate-400 mb-1">Growth of 100 since {new Date(a.cycle_start).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })} (time-weighted)</div>
          <VsNifty series={a.series} />
        </div>
        <div className="bg-dark-900/50 border border-slate-800 rounded-lg p-2">
          <div className="text-[11px] text-slate-400 mb-2">Sector split of holdings {a.cash_weight_pct != null && <span className="text-slate-500">· cash is {a.cash_weight_pct}% of the account</span>}</div>
          {a.sectors.length === 0 ? <div className="text-xs text-slate-500">No shares held right now.</div> : (
            <>
              <div className="flex h-3 rounded overflow-hidden mb-2">
                {a.sectors.map((s, i) => <div key={s.sector} style={{ width: `${s.weight}%`, background: SECTOR_COLORS[i % SECTOR_COLORS.length] }} title={`${s.sector}: ${s.weight}%`} />)}
              </div>
              <div className="space-y-1">
                {a.sectors.map((s, i) => (
                  <div key={s.sector} className="flex items-center gap-2 text-[11px]">
                    <span className="w-2 h-2 rounded-sm shrink-0" style={{ background: SECTOR_COLORS[i % SECTOR_COLORS.length] }} />
                    <span className="text-slate-300 flex-1 truncate">{s.sector}</span>
                    <span className="text-slate-400 tabular-nums">{inr(s.value)}</span>
                    <span className="text-slate-200 tabular-nums w-14 text-right">{s.weight}%</span>
                  </div>
                ))}
              </div>
              <div className="mt-2 text-[10px] text-slate-500">
                Largest holding: {a.holdings[0]?.symbol} ({a.holdings[0]?.weight}%)
                {a.holdings_pe ? ` · weighted P/E ${a.holdings_pe}` : ''}
                {a.concentration_hhi > 0.25 ? ' · concentrated portfolio' : ''}
              </div>
            </>
          )}
        </div>
      </div>
      <div className="bg-dark-900/50 border border-slate-800 rounded-lg p-2 max-w-xl"><Leaderboard /></div>
      <p className="text-[10px] text-slate-500">{a.notes.join(' ')}</p>
    </div>
  );
}
