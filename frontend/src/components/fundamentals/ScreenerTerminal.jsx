import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { X, Loader2, Filter, Building2, LineChart } from 'lucide-react';
import { apiFetch } from '../../api';
import ScreenerPro from './ScreenerPro';

const num = (v, d = 2) => (v === null || v === undefined ? '—' : Number(v).toLocaleString('en-IN', { maximumFractionDigits: d }));
const cr = (v) => (v === null || v === undefined ? '—' : `₹${Number(v).toLocaleString('en-IN', { maximumFractionDigits: 0 })} Cr`);

/** Live stock screener over every NSE stock plus a company fundamentals page (ratios, statements, shareholding). */
export default function ScreenerTerminal({ onClose, initialSymbol, onOpenChart }) {
  const [tab, setTab] = useState(initialSymbol ? 'company' : 'screener');
  const [symbol, setSymbol] = useState(initialSymbol || '');
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose?.(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  const openCompany = useCallback((s) => { setSymbol(s); setTab('company'); }, []);

  return (
    <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-2 sm:p-4" onMouseDown={(e) => e.target === e.currentTarget && onClose?.()}>
      <div className="w-full max-w-[1680px] h-[94vh] bg-dark-900 border border-slate-700/70 rounded-xl shadow-2xl flex flex-col overflow-hidden">
        <div className="flex items-center gap-2 px-4 py-2.5 border-b border-slate-800">
          <Filter size={15} className="text-emerald-400" />
          <h2 className="text-sm font-semibold text-slate-100">Stock Screener &amp; Fundamentals</h2>
          <div className="ml-4 flex gap-1">
            {[['screener', 'Screener'], ['company', symbol ? `Company · ${symbol}` : 'Company']].map(([k, l]) => (
              <button key={k} onClick={() => setTab(k)} className={`px-3 py-1 rounded-md text-xs ${tab === k ? 'bg-emerald-600/20 text-emerald-300 border border-emerald-500/40' : 'text-slate-400 hover:text-slate-200 border border-transparent'}`}>{l}</button>
            ))}
          </div>
          <button onClick={onClose} className="ml-auto p-1.5 rounded hover:bg-slate-800 text-slate-400" aria-label="Close"><X size={16} /></button>
        </div>
        <div className="flex-1 min-h-0 overflow-hidden">
          {tab === 'screener' ? <ScreenerPro onOpen={openCompany} onOpenChart={onOpenChart} /> : <Company symbol={symbol} setSymbol={setSymbol} onOpenChart={onOpenChart} />}
        </div>
      </div>
    </div>
  );
}

function Stat({ label, value, hint }) {
  return (
    <div className="bg-dark-950/60 border border-slate-800 rounded-lg px-3 py-2" title={hint}>
      <div className="text-[10px] uppercase tracking-wider text-slate-500">{label}</div>
      <div className="text-sm font-semibold text-slate-100 tabular-nums">{value}</div>
    </div>
  );
}

function Bars({ rows, field, label }) {
  const vals = rows.map((r) => r[field]).filter((v) => v !== null && v !== undefined);
  if (!vals.length) return null;
  const max = Math.max(...vals.map(Math.abs)) || 1;
  return (
    <div>
      <div className="text-[11px] text-slate-400 mb-1">{label} (₹ Cr)</div>
      <div className="flex items-end gap-1.5 h-24">
        {rows.map((r) => (
          <div key={r.date} className="flex-1 flex flex-col items-center justify-end h-full" title={`${r.period}: ₹${num(r[field], 0)} Cr`}>
            <div className={`w-full rounded-t ${r[field] < 0 ? 'bg-rose-500/70' : 'bg-emerald-500/70'}`} style={{ height: `${(Math.abs(r[field] || 0) / max) * 100}%` }} />
            <div className="text-[9px] text-slate-500 mt-1 whitespace-nowrap">{r.period}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

function StatementTable({ rows, cols }) {
  if (!rows?.length) return <div className="text-xs text-slate-500">Not published.</div>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead><tr className="text-slate-400"><th className="text-left py-1 pr-3 font-medium">₹ Cr</th>{rows.map((r) => <th key={r.date} className="text-right px-2 py-1 font-medium whitespace-nowrap">{r.period}</th>)}</tr></thead>
        <tbody>
          {cols.map(([k, l]) => (
            <tr key={k} className="border-t border-slate-800/70">
              <td className="py-1 pr-3 text-slate-400 whitespace-nowrap">{l}</td>
              {rows.map((r) => <td key={r.date} className="text-right px-2 py-1 tabular-nums text-slate-200">{k === 'opm' ? (r[k] == null ? '—' : `${r[k]}%`) : num(r[k], k === 'eps' ? 2 : 0)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Company({ symbol, setSymbol, onOpenChart }) {
  const [input, setInput] = useState(symbol);
  const [d, setD] = useState(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState('');
  useEffect(() => { setInput(symbol); }, [symbol]);
  useEffect(() => {
    if (!symbol) return;
    let alive = true;
    setLoading(true); setErr(''); setD(null);
    apiFetch(`/api/fundamentals/${encodeURIComponent(symbol)}`, { auth: false, timeoutMs: 60000 })
      .then((x) => alive && setD(x)).catch((e) => alive && setErr(e.message)).finally(() => alive && setLoading(false));
    return () => { alive = false; };
  }, [symbol]);
  const fin = d?.financials;
  const sh = d?.shareholding;
  const shSlices = useMemo(() => (sh ? [['Promoters / insiders', sh.promoters, 'bg-emerald-500'], ['Institutions (FII + DII)', sh.institutions, 'bg-sky-500'], ['Public & others', sh.public_others, 'bg-amber-500']] : []), [sh]);

  return (
    <div className="h-full overflow-y-auto p-4 space-y-4">
      <form onSubmit={(e) => { e.preventDefault(); if (input.trim()) setSymbol(input.trim().toUpperCase()); }} className="flex gap-2">
        <input value={input} onChange={(e) => setInput(e.target.value)} placeholder="NSE symbol, e.g. INFY" className="bg-dark-950 border border-slate-700 rounded px-2 py-1.5 text-xs text-slate-200 w-56" />
        <button className="px-3 py-1.5 rounded bg-emerald-600/20 text-emerald-300 border border-emerald-500/40 text-xs">Open</button>
      </form>
      {!symbol && <div className="text-xs text-slate-500">Pick a stock from the screener or type a symbol.</div>}
      {loading && <div className="flex items-center gap-2 text-xs text-slate-400"><Loader2 size={13} className="animate-spin" /> Loading fundamentals…</div>}
      {err && <div className="text-xs text-rose-400">{err}</div>}
      {d && (
        <>
          <div className="flex flex-wrap items-start gap-3">
            <Building2 size={20} className="text-emerald-400 mt-1" />
            <div className="flex-1 min-w-0">
              <div className="text-lg font-semibold text-slate-100">{d.name || d.symbol} <span className="text-xs text-slate-500">NSE: {d.symbol}</span></div>
              <div className="text-xs text-slate-400">{[d.sector, d.industry].filter(Boolean).join(' · ')}</div>
            </div>
            {onOpenChart && <button onClick={() => onOpenChart(d.symbol)} className="flex items-center gap-1 px-3 py-1.5 rounded border border-slate-700 text-xs text-slate-300 hover:bg-slate-800"><LineChart size={13} /> Open chart</button>}
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-2">
            <Stat label="Market cap" value={cr(d.market_cap_cr)} />
            <Stat label="Price" value={d.price ? `₹${num(d.price)}` : '—'} />
            <Stat label="52W high / low" value={`${num(d.high_52w, 0)} / ${num(d.low_52w, 0)}`} />
            <Stat label="P/E" value={num(d.pe)} hint="Price / trailing 12-month EPS" />
            <Stat label="Forward P/E" value={num(d.forward_pe)} />
            <Stat label="P/B" value={num(d.pb)} />
            <Stat label="ROE" value={d.roe == null ? '—' : `${num(d.roe)}%`} />
            <Stat label="ROCE" value={d.roce == null ? '—' : `${num(d.roce)}%`} hint="EBIT / (total assets − current liabilities), latest year" />
            <Stat label="Debt / Equity" value={num(d.debt_to_equity)} />
            <Stat label="Dividend yield" value={d.dividend_yield == null ? '—' : `${num(d.dividend_yield)}%`} />
            <Stat label="EPS (TTM)" value={d.eps == null ? '—' : `₹${num(d.eps)}`} />
            <Stat label="Book value" value={d.book_value == null ? '—' : `₹${num(d.book_value)}`} />
            <Stat label="Net margin" value={d.profit_margin == null ? '—' : `${num(d.profit_margin)}%`} />
            <Stat label="Operating margin" value={d.operating_margin == null ? '—' : `${num(d.operating_margin)}%`} />
            <Stat label="Revenue growth" value={d.revenue_growth == null ? '—' : `${num(d.revenue_growth)}%`} hint="Latest quarter, year on year" />
            <Stat label="Sales CAGR" value={fin?.revenue_cagr == null ? '—' : `${fin.revenue_cagr}%`} hint="Across the annual years shown below" />
            <Stat label="Profit CAGR" value={fin?.profit_cagr == null ? '—' : `${fin.profit_cagr}%`} />
            <Stat label="Beta" value={num(d.beta)} />
          </div>
          {sh && (
            <div className="bg-dark-950/40 border border-slate-800 rounded-lg p-3">
              <div className="text-xs font-medium text-slate-300 mb-2">Shareholding</div>
              <div className="flex h-3 rounded overflow-hidden">
                {shSlices.map(([l, v, c]) => <div key={l} className={c} style={{ width: `${v || 0}%` }} title={`${l}: ${num(v)}%`} />)}
              </div>
              <div className="flex flex-wrap gap-4 mt-2 text-[11px] text-slate-400">
                {shSlices.map(([l, v, c]) => <span key={l} className="flex items-center gap-1.5"><span className={`w-2 h-2 rounded-sm ${c}`} />{l}: <b className="text-slate-200">{num(v)}%</b></span>)}
              </div>
            </div>
          )}
          {fin && (
            <>
              <div className="grid md:grid-cols-2 gap-4 bg-dark-950/40 border border-slate-800 rounded-lg p-3">
                <Bars rows={fin.quarterly} field="revenue" label="Quarterly revenue" />
                <Bars rows={fin.quarterly} field="net_profit" label="Quarterly net profit" />
              </div>
              <div className="bg-dark-950/40 border border-slate-800 rounded-lg p-3 space-y-2">
                <div className="text-xs font-medium text-slate-300">Quarterly results</div>
                <StatementTable rows={fin.quarterly} cols={[['revenue', 'Revenue'], ['operating_profit', 'Operating profit'], ['opm', 'OPM'], ['net_profit', 'Net profit'], ['eps', 'EPS (₹)']]} />
              </div>
              <div className="bg-dark-950/40 border border-slate-800 rounded-lg p-3 space-y-2">
                <div className="text-xs font-medium text-slate-300">Profit &amp; loss (annual)</div>
                <StatementTable rows={fin.annual} cols={[['revenue', 'Revenue'], ['operating_profit', 'Operating profit'], ['opm', 'OPM'], ['ebitda', 'EBITDA'], ['net_profit', 'Net profit'], ['eps', 'EPS (₹)']]} />
              </div>
              <div className="grid lg:grid-cols-2 gap-4">
                <div className="bg-dark-950/40 border border-slate-800 rounded-lg p-3 space-y-2">
                  <div className="text-xs font-medium text-slate-300">Balance sheet</div>
                  <StatementTable rows={fin.balance} cols={[['total_assets', 'Total assets'], ['equity', 'Shareholders’ equity'], ['total_debt', 'Total debt'], ['cash', 'Cash']]} />
                </div>
                <div className="bg-dark-950/40 border border-slate-800 rounded-lg p-3 space-y-2">
                  <div className="text-xs font-medium text-slate-300">Cash flow</div>
                  <StatementTable rows={fin.cashflow} cols={[['operating_cf', 'Operating cash flow'], ['capex', 'Capex'], ['free_cf', 'Free cash flow']]} />
                </div>
              </div>
            </>
          )}
          {d.summary && <p className="text-xs leading-relaxed text-slate-400">{d.summary}</p>}
          <p className="text-[10px] text-slate-500">Source: {d.source}. Updated {d.updated_at ? new Date(d.updated_at).toLocaleString('en-IN') : '—'}. Figures as reported to Yahoo; check the company's exchange filings before investing.</p>
        </>
      )}
    </div>
  );
}
