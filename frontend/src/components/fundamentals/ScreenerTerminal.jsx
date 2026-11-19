import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { X, Loader2, Filter, Plus, Trash2, ArrowUpDown, Building2, LineChart } from 'lucide-react';
import { apiFetch } from '../../api';

const num = (v, d = 2) => (v === null || v === undefined ? '—' : Number(v).toLocaleString('en-IN', { maximumFractionDigits: d }));
const cr = (v) => (v === null || v === undefined ? '—' : `₹${Number(v).toLocaleString('en-IN', { maximumFractionDigits: 0 })} Cr`);

const PRESETS = {
  'Quality compounders': { roe: { min: 18 }, debt_to_equity: { max: 0.5 }, earnings_growth: { min: 10 } },
  'Value picks': { pe: { max: 15 }, pb: { max: 2.5 }, dividend_yield: { min: 1 } },
  'High dividend': { dividend_yield: { min: 3 } },
  'Debt free large caps': { market_cap_cr: { min: 50000 }, debt_to_equity: { max: 0.1 } },
  'Growth at fair price': { revenue_growth: { min: 15 }, peg: { max: 1.5 } },
  'Near 52-week low': { from_high_pct: { min: 30 } },
};
const COLUMNS = ['market_cap_cr', 'price', 'pe', 'pb', 'roe', 'roce', 'debt_to_equity', 'dividend_yield', 'revenue_growth', 'promoter_pct'];

/** Fundamentals screener over the Nifty 500 plus a company fundamentals page (ratios, statements, shareholding). */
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
      <div className="w-full max-w-7xl h-[92vh] bg-dark-900 border border-slate-700/70 rounded-xl shadow-2xl flex flex-col overflow-hidden">
        <div className="flex items-center gap-2 px-4 py-2.5 border-b border-slate-800">
          <Filter size={15} className="text-emerald-400" />
          <h2 className="text-sm font-semibold text-slate-100">Fundamentals &amp; Screener</h2>
          <div className="ml-4 flex gap-1">
            {[['screener', 'Screener'], ['company', symbol ? `Company · ${symbol}` : 'Company']].map(([k, l]) => (
              <button key={k} onClick={() => setTab(k)} className={`px-3 py-1 rounded-md text-xs ${tab === k ? 'bg-emerald-600/20 text-emerald-300 border border-emerald-500/40' : 'text-slate-400 hover:text-slate-200 border border-transparent'}`}>{l}</button>
            ))}
          </div>
          <button onClick={onClose} className="ml-auto p-1.5 rounded hover:bg-slate-800 text-slate-400" aria-label="Close"><X size={16} /></button>
        </div>
        <div className="flex-1 min-h-0 overflow-hidden">
          {tab === 'screener' ? <Screener onOpen={openCompany} /> : <Company symbol={symbol} setSymbol={setSymbol} onOpenChart={onOpenChart} />}
        </div>
      </div>
    </div>
  );
}

function Screener({ onOpen }) {
  const [filters, setFilters] = useState({});
  const [sector, setSector] = useState('');
  const [q, setQ] = useState('');
  const [sort, setSort] = useState({ by: 'market_cap_cr', order: 'desc' });
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState('');
  const [addField, setAddField] = useState('pe');

  const load = useCallback(async () => {
    setLoading(true); setErr('');
    try {
      const qs = new URLSearchParams({ filters: JSON.stringify(filters), sort: sort.by, order: sort.order, limit: '300' });
      if (sector) qs.set('sector', sector);
      if (q.trim()) qs.set('q', q.trim());
      setData(await apiFetch(`/api/screener?${qs}`, { auth: false, timeoutMs: 30000 }));
    } catch (e) { setErr(e.message); } finally { setLoading(false); }
  }, [filters, sector, q, sort]);
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [load]);

  const fields = data?.fields || {};
  const setBound = (f, b, v) => setFilters((p) => ({ ...p, [f]: { ...p[f], [b]: v === '' ? undefined : Number(v) } }));
  const toggleSort = (by) => setSort((s) => ({ by, order: s.by === by && s.order === 'desc' ? 'asc' : 'desc' }));

  return (
    <div className="h-full flex flex-col lg:flex-row min-h-0">
      <aside className="lg:w-72 shrink-0 border-b lg:border-b-0 lg:border-r border-slate-800 p-3 space-y-3 overflow-y-auto max-h-[40vh] lg:max-h-none">
        <div>
          <div className="text-[10px] uppercase tracking-wider text-slate-500 mb-1.5">Presets</div>
          <div className="flex flex-wrap gap-1">
            {Object.entries(PRESETS).map(([name, f]) => (
              <button key={name} onClick={() => setFilters(f)} className="px-2 py-1 rounded text-[11px] bg-slate-800/70 hover:bg-slate-700 text-slate-300">{name}</button>
            ))}
          </div>
        </div>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name or symbol" className="w-full bg-dark-950 border border-slate-700 rounded px-2 py-1.5 text-xs text-slate-200" />
        <select value={sector} onChange={(e) => setSector(e.target.value)} className="w-full bg-dark-950 border border-slate-700 rounded px-2 py-1.5 text-xs text-slate-200">
          <option value="">All sectors</option>
          {(data?.sectors || []).map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <div className="space-y-2">
          {Object.keys(filters).map((f) => (
            <div key={f} className="bg-dark-950/60 border border-slate-800 rounded p-2">
              <div className="flex items-center justify-between text-[11px] text-slate-300 mb-1">
                <span>{fields[f]?.label || f} {fields[f]?.unit && <span className="text-slate-500">({fields[f].unit})</span>}</span>
                <button onClick={() => setFilters((p) => { const n = { ...p }; delete n[f]; return n; })} className="text-slate-500 hover:text-rose-400" aria-label="Remove filter"><Trash2 size={12} /></button>
              </div>
              <div className="flex gap-1.5">
                {['min', 'max'].map((b) => (
                  <input key={b} type="number" value={filters[f]?.[b] ?? ''} onChange={(e) => setBound(f, b, e.target.value)} placeholder={b}
                    className="w-full bg-dark-900 border border-slate-700 rounded px-1.5 py-1 text-xs text-slate-200" />
                ))}
              </div>
            </div>
          ))}
          <div className="flex gap-1">
            <select value={addField} onChange={(e) => setAddField(e.target.value)} className="flex-1 bg-dark-950 border border-slate-700 rounded px-2 py-1 text-xs text-slate-200">
              {Object.entries(fields).filter(([k]) => !filters[k]).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
            </select>
            <button onClick={() => setFilters((p) => ({ ...p, [addField]: {} }))} className="px-2 rounded bg-emerald-600/20 text-emerald-300 border border-emerald-500/40" aria-label="Add filter"><Plus size={13} /></button>
          </div>
          {Object.keys(filters).length > 0 && <button onClick={() => setFilters({})} className="text-[11px] text-slate-400 hover:text-slate-200">Clear all filters</button>}
        </div>
        <p className="text-[10px] leading-relaxed text-slate-500">
          Nifty 500 universe. {data?.source}. Stocks without a value for a filtered ratio are left out.
          {data?.refreshing && ` Refreshing ${data.refresh.done}/${data.refresh.total}…`}
        </p>
      </aside>
      <section className="flex-1 min-w-0 flex flex-col min-h-0">
        <div className="px-3 py-2 text-xs text-slate-400 border-b border-slate-800 flex items-center gap-2">
          {loading && <Loader2 size={12} className="animate-spin" />}
          {data && <span><b className="text-slate-200">{data.total}</b> of {data.universe_count} stocks match</span>}
          {data?.universe_count === 0 && <span className="text-amber-400">Fundamentals are still being downloaded for the first time; try again in a few minutes.</span>}
          {err && <span className="text-rose-400">{err}</span>}
        </div>
        <div className="flex-1 overflow-auto">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-dark-900 text-slate-400">
              <tr>
                <th className="text-left px-3 py-2 font-medium cursor-pointer" onClick={() => toggleSort('name')}>Company</th>
                {COLUMNS.map((c) => (
                  <th key={c} onClick={() => toggleSort(c)} className={`text-right px-2 py-2 font-medium cursor-pointer whitespace-nowrap ${sort.by === c ? 'text-emerald-300' : ''}`}>
                    {fields[c]?.label || c} {sort.by === c && <ArrowUpDown size={10} className="inline" />}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {(data?.results || []).map((r) => (
                <tr key={r.symbol} onClick={() => onOpen(r.symbol)} className="border-t border-slate-800/70 hover:bg-slate-800/40 cursor-pointer">
                  <td className="px-3 py-1.5"><div className="text-slate-100 font-medium">{r.symbol}</div><div className="text-[10px] text-slate-500 truncate max-w-[180px]">{r.sector}</div></td>
                  {COLUMNS.map((c) => <td key={c} className="text-right px-2 py-1.5 tabular-nums text-slate-300">{c === 'market_cap_cr' ? num(r[c], 0) : num(r[c])}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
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
