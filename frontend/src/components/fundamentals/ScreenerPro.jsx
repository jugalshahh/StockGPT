import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Check, ChevronRight, Download, Filter, LayoutGrid, LineChart, Loader2, Plus, RefreshCw, RotateCcw, Save, Search, Star,
  Trash2, X,
} from 'lucide-react';
import { apiFetch } from '../../api';

// Live stock screener, modelled on TradingView's: every NSE stock, prices refreshed about once a minute in market
// hours, ~200 filterable fields (market data, performance, technicals, valuation, profitability, financials,
// dividends, ownership), field-vs-field comparisons and crossovers, column tabs, presets, saved screens, undo/redo
// and CSV export. The engine runs on the backend (screener_live.py); this component only builds the request.

const PAGE = 100;
const LS_COLS = 'stockgpt:screener:cols';
const LS_SAVED = 'stockgpt:screener:saved';
const LS_LAST = 'stockgpt:screener:last';
const NOT_FILTERABLE = new Set(['symbol', 'name', 'next_earnings']);

const TOP_N = 50;                                // quick picks and ready-made screens show only the top 50
const EMPTY = { filters: [], sectors: [], industries: [], indices: [], buckets: [], watchlist: false, q: '', sort: 'market_cap_cr', order: 'desc', top: 0 };

let seq = 0;
const fid = () => `f${Date.now().toString(36)}${(seq++).toString(36)}`;
const flt = (field, op, value, extra = {}) => ({ id: fid(), field, op, value: value ?? '', value2: '', ref: null, values: [], ...extra });

const TABS = [
  ['overview', 'Overview', ['price', 'chg_pct', 'volume', 'rel_vol', 'market_cap_cr', 'cap_bucket', 'pe', 'eps', 'earnings_growth', 'dividend_yield', 'sector', 'analyst_rating', 'rating_all_label']],
  ['today', 'Today', ['price', 'chg', 'chg_pct', 'open', 'high', 'low', 'prev_close', 'gap_pct', 'chg_from_open_pct', 'day_range_pct', 'volume', 'avg_vol_10', 'rel_vol', 'turnover_cr']],
  ['performance', 'Performance', ['price', 'chg_pct', 'perf_1w', 'perf_1m', 'perf_3m', 'perf_6m', 'perf_ytd', 'perf_1y', 'perf_2y', 'volatility_1w', 'volatility_1m', 'from_high_pct', 'from_low_pct']],
  ['technicals', 'Technicals', ['price', 'chg_pct', 'rating_all_label', 'rating_ma_label', 'rating_osc_label', 'rsi_14', 'macd_hist', 'mom_10', 'ao', 'cci_20', 'stoch_k', 'stoch_d', 'adx_14', 'atr_pct', 'patterns']],
  ['trend', 'Moving averages', ['price', 'chg_pct', 'sma_20', 'sma_50', 'sma_200', 'ema_20', 'ema_50', 'ema_200', 'golden_cross_days', 'death_cross_days', 'macd_bull_days', 'above_sma200_days']],
  ['valuation', 'Valuation', ['price', 'market_cap_cr', 'cap_bucket', 'pe', 'forward_pe', 'peg', 'ps', 'pb', 'ev_ebitda', 'ev_revenue', 'earnings_yield', 'enterprise_value_cr']],
  ['dividends', 'Dividends', ['price', 'dividend_yield', 'dividend_rate', 'payout_ratio', 'eps', 'pe', 'market_cap_cr']],
  ['profitability', 'Profitability', ['gross_margin', 'operating_margin', 'ebitda_margin', 'profit_margin', 'fcf_margin', 'roa', 'roe', 'roce']],
  ['financials', 'Financials', ['revenue_cr', 'revenue_growth', 'net_income_cr', 'earnings_growth', 'ebitda_cr', 'eps', 'fcf_cr', 'total_debt_cr', 'total_cash_cr', 'net_debt_cr', 'debt_to_equity', 'current_ratio', 'quick_ratio']],
  ['ownership', 'Ownership & analysts', ['promoter_pct', 'institution_pct', 'free_float_pct', 'shares_cr', 'analyst_rating', 'analyst_count', 'target_price', 'target_upside_pct', 'next_earnings', 'days_to_earnings']],
  ['custom', 'My columns', null],
];

const SIGNED = new Set(['chg', 'chg_pct', 'gap_pct', 'chg_from_open_pct', 'vol_chg_pct', 'perf_1w', 'perf_1m', 'perf_3m', 'perf_6m',
  'perf_ytd', 'perf_1y', 'perf_2y', 'target_upside_pct', 'macd', 'macd_hist', 'mom_10', 'roc_9', 'ao', 'bbp',
  'earnings_growth', 'revenue_growth', 'rating_all', 'rating_ma', 'rating_osc']);

const QUICK = [
  ['Top gainers', { filters: [flt('chg_pct', 'gt', 0)], sort: 'chg_pct', order: 'desc' }],
  ['Top losers', { filters: [flt('chg_pct', 'lt', 0)], sort: 'chg_pct', order: 'asc' }],
  ['Most active', { filters: [], sort: 'turnover_cr', order: 'desc' }],
  ['Volume spike', { filters: [flt('rel_vol', 'gt', 2)], sort: 'rel_vol', order: 'desc' }],
  ['Gap up', { filters: [flt('gap_pct', 'gt', 2)], sort: 'gap_pct', order: 'desc' }],
  ['Gap down', { filters: [flt('gap_pct', 'lt', -2)], sort: 'gap_pct', order: 'asc' }],
  ['52W high', { filters: [flt('new_high_52w', 'is_true')], sort: 'chg_pct', order: 'desc' }],
  ['52W low', { filters: [flt('new_low_52w', 'is_true')], sort: 'chg_pct', order: 'asc' }],
];

const PRESETS = [
  ['All stocks', 'Every NSE stock, biggest first', { top: 0 }],
  ['Most capitalized', 'Largest companies by market cap', { sort: 'market_cap_cr', order: 'desc' }],
  ['Top gainers today', 'Biggest % rise today', { filters: [flt('chg_pct', 'gt', 0)], sort: 'chg_pct', order: 'desc' }],
  ['Top losers today', 'Biggest % fall today', { filters: [flt('chg_pct', 'lt', 0)], sort: 'chg_pct', order: 'asc' }],
  ['Unusual volume', 'Trading at 2x+ their 10-day average volume', { filters: [flt('rel_vol', 'gt', 2), flt('turnover_cr', 'gt', 1)], sort: 'rel_vol', order: 'desc' }],
  ['New 52-week highs', 'Made a new 52-week high today', { filters: [flt('new_high_52w', 'is_true')], sort: 'market_cap_cr', order: 'desc' }],
  ['Oversold (RSI < 30)', 'RSI(14) below 30', { filters: [flt('rsi_14', 'lt', 30)], sort: 'rsi_14', order: 'asc' }],
  ['Overbought (RSI > 70)', 'RSI(14) above 70', { filters: [flt('rsi_14', 'gt', 70)], sort: 'rsi_14', order: 'desc' }],
  ['Golden cross (10 days)', 'SMA 50 crossed above SMA 200 in the last 10 sessions', { filters: [flt('golden_cross_days', 'lte', 10)], sort: 'golden_cross_days', order: 'asc' }],
  ['MACD bullish crossover', 'MACD crossed above its signal line in the last 3 sessions', { filters: [flt('macd_bull_days', 'lte', 3)], sort: 'market_cap_cr', order: 'desc' }],
  ['Strong technical buy', 'TradingView-style technical rating: Strong buy', { filters: [flt('rating_all_label', 'in', '', { values: ['Strong buy'] })], sort: 'rating_all', order: 'desc' }],
  ['Uptrend: above 200-DMA', 'Price above SMA 200 and SMA 50 above SMA 200', { filters: [flt('price', 'above', 0, { ref: 'sma_200' }), flt('sma_50', 'above', 0, { ref: 'sma_200' })], sort: 'perf_3m', order: 'desc' }],
  ['Bullish engulfing today', 'Candle pattern on today’s bar', { filters: [flt('patterns', 'in', '', { values: ['Bullish engulfing'] })], sort: 'turnover_cr', order: 'desc' }],
  ['Doubled in a year', 'Up 100%+ over 12 months', { filters: [flt('perf_1y', 'gt', 100)], sort: 'perf_1y', order: 'desc' }],
  ['Strong small caps', 'Small caps up 20%+ in 3 months', { buckets: ['Small cap'], filters: [flt('perf_3m', 'gt', 20)], sort: 'perf_3m', order: 'desc' }],
  ['Value picks', 'Low P/E and P/B with decent ROE', { filters: [flt('pe', 'between', 0, { value2: 15 }), flt('pb', 'lt', 2.5), flt('roe', 'gt', 12)], sort: 'pe', order: 'asc' }],
  ['Quality compounders', 'High ROE, low debt, growing earnings', { filters: [flt('roe', 'gt', 18), flt('debt_to_equity', 'lt', 0.5), flt('earnings_growth', 'gt', 10)], sort: 'roe', order: 'desc' }],
  ['High dividend', 'Dividend yield above 3%', { filters: [flt('dividend_yield', 'gt', 3)], sort: 'dividend_yield', order: 'desc' }],
  ['Debt-free large caps', 'Large caps with debt/equity below 0.1', { buckets: ['Large cap'], filters: [flt('debt_to_equity', 'lt', 0.1)], sort: 'market_cap_cr', order: 'desc' }],
  ['Analysts bullish, 20%+ upside', 'Buy/Strong buy rating and target 20% above price', { filters: [flt('analyst_rating', 'in', '', { values: ['Strong buy', 'Buy'] }), flt('target_upside_pct', 'gt', 20)], sort: 'target_upside_pct', order: 'desc' }],
  ['Near 52W low, cheap', 'Within 10% of the 52-week low with P/E under 20', { filters: [flt('from_low_pct', 'lt', 10), flt('pe', 'between', 0, { value2: 20 })], sort: 'from_low_pct', order: 'asc' }],
];

const OP_LABEL = {
  gt: '>', gte: '≥', lt: '<', lte: '≤', eq: '=', between: 'between', not_between: 'not between', above: 'above', below: 'below',
  crosses_above: 'crosses above', crosses_below: 'crosses below', crosses: 'crosses', in: 'is', not_in: 'is not', is_true: 'yes', is_false: 'no',
};
const NUM_OPS = [['gt', 'Greater than'], ['lt', 'Less than'], ['between', 'Between'], ['gte', 'Greater or equal'], ['lte', 'Less or equal'], ['eq', 'Equal to'], ['not_between', 'Not between']];
const SERIES_OPS = [['above', 'Above (field / value)'], ['below', 'Below (field / value)'], ['crosses_above', 'Crosses above'], ['crosses_below', 'Crosses below'], ['crosses', 'Crosses (either way)']];
const QUICK_VALUES = {
  chg_pct: [['gt', 0], ['gt', 2], ['gt', 5], ['lt', 0], ['lt', -2], ['lt', -5]],
  gap_pct: [['gt', 1], ['gt', 3], ['lt', -1], ['lt', -3]],
  rel_vol: [['gt', 1.5], ['gt', 2], ['gt', 5]],
  rsi_14: [['lt', 30], ['gt', 70], ['between', 40, 60]],
  pe: [['between', 0, 15], ['between', 15, 25], ['gt', 50]],
  market_cap_cr: [['gt', 100000], ['between', 30000, 100000], ['lt', 5000]],
};

// ------------------------------------------------------------------ formatting

function compact(v) {
  const a = Math.abs(v);
  if (a >= 1e7) return `${(v / 1e7).toFixed(2)} Cr`;
  if (a >= 1e5) return `${(v / 1e5).toFixed(2)} L`;
  if (a >= 1e3) return `${(v / 1e3).toFixed(1)} K`;
  return String(Math.round(v));
}
function crore(v) {
  return Math.abs(v) >= 1e5 ? `₹${(v / 1e5).toFixed(2)} L Cr` : `₹${Number(v).toLocaleString('en-IN', { maximumFractionDigits: 0 })} Cr`;
}
function fmt(key, v, f) {
  if (v === null || v === undefined || v === '' || (Array.isArray(v) && !v.length)) return '—';
  const kind = f?.kind;
  if (kind === 'bool') return v ? 'Yes' : 'No';
  if (kind === 'list') return v.join(', ');
  if (kind === 'text') return String(v);
  const n = Number(v);
  if (!Number.isFinite(n)) return String(v);
  if (kind === 'pct') return `${SIGNED.has(key) && n > 0 ? '+' : ''}${n.toFixed(2)}%`;
  if (kind === 'cr') return crore(n);
  if (kind === 'vol') return compact(n);
  if (kind === 'int') return n.toLocaleString('en-IN');
  if (f?.unit === '₹') return n.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const d = Math.abs(n) >= 1000 ? 0 : Math.abs(n) >= 1 ? 2 : 3;
  return `${SIGNED.has(key) && n > 0 ? '+' : ''}${n.toLocaleString('en-IN', { maximumFractionDigits: d })}${f?.unit === 'x' ? 'x' : ''}`;
}
const RATING_CLS = {
  'Strong buy': 'text-emerald-300 bg-emerald-500/15', Buy: 'text-emerald-400 bg-emerald-500/10', Neutral: 'text-slate-300 bg-slate-500/15',
  Sell: 'text-rose-400 bg-rose-500/10', 'Strong sell': 'text-rose-300 bg-rose-500/15',
};
function cellClass(key, v) {
  if (v === null || v === undefined) return 'text-slate-500';
  if (SIGNED.has(key) && typeof v === 'number') return v > 0 ? 'text-emerald-400' : v < 0 ? 'text-rose-400' : 'text-slate-300';
  return 'text-slate-300';
}
const isNum = (v) => v !== '' && v !== null && v !== undefined && Number.isFinite(Number(v));

function filterComplete(x, fields) {
  const f = fields[x.field];
  if (!f) return false;
  if (x.op === 'in' || x.op === 'not_in') return (x.values || []).length > 0;
  if (x.op === 'is_true' || x.op === 'is_false') return true;
  if (['above', 'below', 'crosses_above', 'crosses_below', 'crosses'].includes(x.op)) return !!x.ref || isNum(x.value);
  if (x.op === 'between' || x.op === 'not_between') return isNum(x.value) && isNum(x.value2);
  return isNum(x.value);
}
function toApiFilter(x) {
  const out = { field: x.field, op: x.op };
  if (x.op === 'in' || x.op === 'not_in') out.values = x.values;
  else if (x.op !== 'is_true' && x.op !== 'is_false') {
    if (isNum(x.value)) out.value = Number(x.value);
    if (isNum(x.value2)) out.value2 = Number(x.value2);
    if (x.ref) out.ref = x.ref;
  }
  return out;
}
function chipText(x, fields) {
  const f = fields[x.field];
  const label = f?.label || x.field;
  if (x.op === 'in' || x.op === 'not_in') return `${label} ${OP_LABEL[x.op]} ${(x.values || []).join(', ') || '…'}`;
  if (x.op === 'is_true') return label;
  if (x.op === 'is_false') return `Not: ${label}`;
  const unit = f?.unit === '%' ? '%' : '';
  if (['above', 'below', 'crosses_above', 'crosses_below', 'crosses'].includes(x.op)) {
    const ref = x.ref ? fields[x.ref]?.label || x.ref : null;
    const pct = isNum(x.value) && Number(x.value) !== 0 ? ` by ${x.value}%` : '';
    return `${label} ${OP_LABEL[x.op]} ${ref ? `${ref}${x.op === 'above' || x.op === 'below' ? pct : ''}` : isNum(x.value) ? x.value : '…'}`;
  }
  if (x.op === 'between' || x.op === 'not_between') return `${label} ${OP_LABEL[x.op]} ${isNum(x.value) ? x.value : '…'}–${isNum(x.value2) ? x.value2 : '…'}${unit}`;
  return `${label} ${OP_LABEL[x.op]} ${isNum(x.value) ? x.value : '…'}${unit}`;
}
function defaultFilter(field, f) {
  if (f.kind === 'bool') return flt(field, 'is_true');
  if (f.kind === 'list' || f.kind === 'text') return flt(field, 'in');
  return flt(field, 'gt');
}
const clone = (s) => JSON.parse(JSON.stringify(s));
const readLS = (k, d) => { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : d; } catch { return d; } };
const writeLS = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* storage blocked */ } };

function useOutside(ref, onClose, active = true) {
  useEffect(() => {
    if (!active) return undefined;
    const h = (e) => { if (ref.current && !ref.current.contains(e.target)) onClose(); };
    document.addEventListener('mousedown', h);
    return () => document.removeEventListener('mousedown', h);
  }, [ref, onClose, active]);
}

// ------------------------------------------------------------------ main component

export default function ScreenerPro({ onOpen, onOpenChart }) {
  const [meta, setMeta] = useState(null);
  const [metaErr, setMetaErr] = useState('');
  const [state, setState] = useState(() => ({ ...EMPTY, ...readLS(LS_LAST, {}) }));
  const [tab, setTab] = useState('overview');
  const [customCols, setCustomCols] = useState(() => readLS(LS_COLS, TABS[0][2]));
  const [data, setData] = useState(null);
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState('');
  const [editing, setEditing] = useState(null);
  const [adding, setAdding] = useState(false);
  const [picking, setPicking] = useState(false);
  const [screensOpen, setScreensOpen] = useState(false);
  const [screenName, setScreenName] = useState('All stocks');
  const [saved, setSaved] = useState(() => readLS(LS_SAVED, []));
  const [wl, setWl] = useState(null);
  const [wlErr, setWlErr] = useState('');
  const [starred, setStarred] = useState({});
  const [exporting, setExporting] = useState(false);
  const [lastLoaded, setLastLoaded] = useState(null);
  const past = useRef([]);
  const future = useRef([]);
  const committed = useRef(state);
  const skipHistory = useRef(false);
  const reqId = useRef(0);
  const [, force] = useState(0);
  const rowsRef = useRef([]);

  const fields = useMemo(() => meta?.fields || {}, [meta]);
  rowsRef.current = rows;

  // ---- metadata (retried while the backend warms up)
  useEffect(() => {
    let stop = false;
    let timer;
    const load = async () => {
      try {
        const m = await apiFetch('/api/screener/v2/meta', { auth: false, timeoutMs: 30000 });
        if (stop) return;
        setMeta(m);
        setMetaErr('');
        if (!m.status?.priced) timer = setTimeout(load, 15000);
      } catch (e) {
        if (stop) return;
        setMetaErr(e.message);
        timer = setTimeout(load, 15000);
      }
    };
    load();
    return () => { stop = true; clearTimeout(timer); };
  }, []);

  // ---- undo / redo (state changes settle for 0.7s before they become a history step)
  useEffect(() => {
    writeLS(LS_LAST, { ...state, watchlist: false });
    if (skipHistory.current) { skipHistory.current = false; committed.current = state; return undefined; }
    const t = setTimeout(() => {
      if (JSON.stringify(committed.current) !== JSON.stringify(state)) {
        past.current = [...past.current.slice(-49), committed.current];
        future.current = [];
        committed.current = state;
        force((n) => n + 1);
      }
    }, 700);
    return () => clearTimeout(t);
  }, [state]);
  const undo = () => {
    if (!past.current.length) return;
    future.current = [committed.current, ...future.current];
    const prev = past.current[past.current.length - 1];
    past.current = past.current.slice(0, -1);
    skipHistory.current = true;
    setState(prev);
  };
  const redo = () => {
    if (!future.current.length) return;
    past.current = [...past.current, committed.current];
    const next = future.current[0];
    future.current = future.current.slice(1);
    skipHistory.current = true;
    setState(next);
  };

  const patch = useCallback((p) => setState((s) => ({ ...s, ...p })), []);
  const applyScreen = (name, p, top = TOP_N) => { setScreenName(name); setEditing(null); setState({ ...EMPTY, top, ...clone(p) }); };

  // ---- watchlist (for "My watchlist only")
  useEffect(() => {
    if (!state.watchlist || wl) return;
    apiFetch('/api/watchlist').then((items) => { setWl((items || []).map((i) => i.symbol)); setWlErr(''); })
      .catch((e) => { setWlErr(e.status === 401 ? 'Log in to filter by your watchlist.' : e.message); patch({ watchlist: false }); });
  }, [state.watchlist, wl, patch]);

  // ---- columns
  const tabCols = tab === 'custom' ? customCols : (TABS.find((t) => t[0] === tab) || TABS[0])[2];
  const columns = useMemo(() => {
    const cols = tabCols.filter((c) => !fields || !meta || fields[c]);
    for (const x of state.filters) {
      if (!cols.includes(x.field) && fields[x.field] && fields[x.field].kind !== 'bool') cols.push(x.field);
      if (x.ref && !cols.includes(x.ref) && fields[x.ref]) cols.push(x.ref);
    }
    if (state.sort && !cols.includes(state.sort) && fields[state.sort] && !['symbol', 'name'].includes(state.sort)) cols.push(state.sort);
    return cols;
  }, [tabCols, state.filters, state.sort, fields, meta]);

  // ---- request
  const searching = state.q.trim().length > 0;
  const top = searching ? 0 : (state.top || 0);
  const body = useMemo(() => {
    if (state.q.trim()) {         // a search looks up the stock across every NSE stock, ignoring the current screen
      return { filters: [], q: state.q.trim(), sort: state.sort, order: state.order, columns };
    }
    const complete = state.filters.filter((x) => filterComplete(x, fields)).map(toApiFilter);
    return {
      filters: complete, sectors: state.sectors, industries: state.industries, indices: state.indices, buckets: state.buckets,
      symbols: state.watchlist ? (wl || []) : undefined, q: state.q, sort: state.sort, order: state.order, columns,
    };
  }, [state, fields, wl, columns]);
  const bodyKey = JSON.stringify(body);

  const load = useCallback(async (count = PAGE, append = false) => {
    if (!meta) return;
    const id = ++reqId.current;
    setLoading(true);
    try {
      const b = JSON.parse(bodyKey);
      const res = await apiFetch('/api/screener/v2', {
        method: 'POST', auth: false, timeoutMs: 45000,
        body: { ...b, limit: top ? top : Math.min(500, count), offset: append && !top ? rowsRef.current.length : 0 },
      });
      if (id !== reqId.current) return;
      setData(res);
      setRows((prev) => (append ? [...prev, ...res.results] : res.results));
      setErr('');
      setLastLoaded(new Date());
    } catch (e) {
      if (id === reqId.current) setErr(e.message);
    } finally {
      if (id === reqId.current) setLoading(false);
    }
  }, [bodyKey, meta, top]);

  useEffect(() => { const t = setTimeout(() => load(PAGE), 250); return () => clearTimeout(t); }, [load]);

  // ---- live refresh: every 30s while the market is open (or while prices are still loading)
  const status = data?.status || meta?.status;
  useEffect(() => {
    const live = status?.market_open || !status?.priced;
    const t = setInterval(() => {
      if (document.visibilityState === 'visible' && live) load(top || Math.max(PAGE, rowsRef.current.length));
    }, status?.priced ? 30000 : 10000);
    return () => clearInterval(t);
  }, [status?.market_open, status?.priced, load, top]);

  // ---- actions
  const sortBy = (key) => {
    const f = fields[key];
    const textual = key === 'symbol' || key === 'name' || f?.kind === 'text' || f?.kind === 'list';
    patch({ sort: key, order: state.sort === key ? (state.order === 'desc' ? 'asc' : 'desc') : (textual ? 'asc' : 'desc') });
  };
  const addFilter = (field) => {
    const x = defaultFilter(field, fields[field]);
    patch({ filters: [...state.filters, x] });
    setAdding(false);
    setEditing(x.id);
  };
  const updFilter = (id, p) => patch({ filters: state.filters.map((x) => (x.id === id ? { ...x, ...p } : x)) });
  const delFilter = (id) => { patch({ filters: state.filters.filter((x) => x.id !== id) }); setEditing(null); };

  const saveScreen = () => {
    const name = window.prompt('Name this screen', screenName && screenName !== 'All stocks' ? screenName : 'My screen');
    if (!name) return;
    const next = [...saved.filter((s) => s.name !== name), { name, state: { ...clone(state), watchlist: false } }];
    setSaved(next);
    writeLS(LS_SAVED, next);
    setScreenName(name);
  };
  const deleteSaved = (name) => { const next = saved.filter((s) => s.name !== name); setSaved(next); writeLS(LS_SAVED, next); };

  const toggleColumn = (key) => {
    const base = tab === 'custom' ? customCols : [...tabCols];
    const next = base.includes(key) ? base.filter((c) => c !== key) : [...base, key];
    setCustomCols(next);
    writeLS(LS_COLS, next);
    setTab('custom');
  };

  const addToWatchlist = async (r, e) => {
    e.stopPropagation();
    try {
      await apiFetch('/api/watchlist', { method: 'POST', body: { symbol: r.symbol, name: r.name || r.symbol } });
      setStarred((s) => ({ ...s, [r.symbol]: true }));
      setWl((w) => (w ? [...new Set([...w, r.symbol])] : w));
      window.dispatchEvent(new CustomEvent('stockgpt:watchlist-changed'));
    } catch (ex) {
      if (ex.status !== 401) setErr(ex.message);
    }
  };

  const exportCsv = async () => {
    setExporting(true);
    try {
      const b = JSON.parse(bodyKey);
      const all = [];
      const cap = top ? Math.min(top, data?.total || 0) : Math.min(data?.total || 0, 5000);
      for (let offset = 0; offset < cap; offset += 500) {
        const res = await apiFetch('/api/screener/v2', { method: 'POST', auth: false, timeoutMs: 60000, body: { ...b, limit: Math.min(500, cap - offset), offset } });
        all.push(...res.results);
        if (res.results.length < 500) break;
      }
      const cols = ['symbol', 'name', ...columns];
      const esc = (v) => { const s = Array.isArray(v) ? v.join('; ') : v ?? ''; return /[",\n]/.test(String(s)) ? `"${String(s).replace(/"/g, '""')}"` : String(s); };
      const head = cols.map((c) => esc(c === 'symbol' ? 'Symbol' : c === 'name' ? 'Company' : `${fields[c]?.label || c}${fields[c]?.unit ? ` (${fields[c].unit})` : ''}`));
      const csv = [head.join(','), ...all.map((r) => cols.map((c) => esc(r[c])).join(','))].join('\n');
      const url = URL.createObjectURL(new Blob([`\ufeff${csv}`], { type: 'text/csv;charset=utf-8' }));
      const a = document.createElement('a');
      a.href = url;
      a.download = `stockgpt-screener-${new Date().toISOString().slice(0, 10)}.csv`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
    } catch (e) {
      setErr(`Export failed: ${e.message}`);
    } finally {
      setExporting(false);
    }
  };

  const activeCount = state.filters.length + state.sectors.length + state.industries.length + state.indices.length + state.buckets.length + (state.watchlist ? 1 : 0);

  return (
    <div className="h-full flex flex-col min-h-0 text-xs">
      {/* row 1: screens, quick picks, undo/redo, export */}
      <div className="flex flex-wrap items-center gap-1.5 px-3 pt-2.5 pb-2 border-b border-slate-800">
        <ScreensMenu open={screensOpen} setOpen={setScreensOpen} name={screenName} saved={saved}
          onPick={(n, s) => { applyScreen(n, s); setScreensOpen(false); }} onDelete={deleteSaved} />
        <button onClick={saveScreen} title="Save this screen" className="h-7 px-2 rounded-md border border-slate-700 text-slate-300 hover:bg-slate-800 inline-flex items-center gap-1"><Save size={12} /> Save</button>
        <div className="w-px h-5 bg-slate-800 mx-1" />
        {QUICK.map(([label, p]) => (
          <button key={label} onClick={() => applyScreen(label, { ...p, buckets: state.buckets, indices: state.indices }, TOP_N)}
            className={`h-7 px-2.5 rounded-full border text-[11px] ${screenName === label ? 'border-emerald-500/60 bg-emerald-500/15 text-emerald-300' : 'border-slate-700 text-slate-300 hover:bg-slate-800'}`}>{label}</button>
        ))}
        <div className="ml-auto flex items-center gap-1">
          <button onClick={undo} disabled={!past.current.length} title="Undo" className="p-1.5 rounded hover:bg-slate-800 text-slate-400 disabled:opacity-30"><RotateCcw size={13} /></button>
          <button onClick={redo} disabled={!future.current.length} title="Redo" className="p-1.5 rounded hover:bg-slate-800 text-slate-400 disabled:opacity-30"><RotateCcw size={13} className="-scale-x-100" /></button>
          <button onClick={() => load(top || Math.max(PAGE, rows.length))} title="Refresh now" className="p-1.5 rounded hover:bg-slate-800 text-slate-400"><RefreshCw size={13} className={loading ? 'animate-spin' : ''} /></button>
          <button onClick={exportCsv} disabled={exporting || !data?.total} title="Download as CSV" className="h-7 px-2 rounded-md border border-slate-700 text-slate-300 hover:bg-slate-800 inline-flex items-center gap-1 disabled:opacity-40">
            {exporting ? <Loader2 size={12} className="animate-spin" /> : <Download size={12} />} CSV
          </button>
        </div>
      </div>

      {/* row 2: universe pills + filter chips */}
      <div className="flex flex-wrap items-center gap-1.5 px-3 py-2 border-b border-slate-800">
        <MultiSelect label="Market cap" options={meta?.buckets || ['Large cap', 'Mid cap', 'Small cap', 'Micro cap']} value={state.buckets} onChange={(v) => patch({ buckets: v })} />
        <MultiSelect label="Index" options={meta?.indices || []} value={state.indices} onChange={(v) => patch({ indices: v })} searchable />
        <MultiSelect label="Sector" options={meta?.sectors || []} value={state.sectors} onChange={(v) => patch({ sectors: v })} searchable />
        <MultiSelect label="Industry" options={meta?.industries || []} value={state.industries} onChange={(v) => patch({ industries: v })} searchable />
        <button onClick={() => { setWlErr(''); patch({ watchlist: !state.watchlist }); }}
          className={`h-7 px-2.5 rounded-md border inline-flex items-center gap-1 ${state.watchlist ? 'border-amber-500/60 bg-amber-500/15 text-amber-300' : 'border-slate-700 text-slate-300 hover:bg-slate-800'}`}>
          <Star size={12} className={state.watchlist ? 'fill-amber-300' : ''} /> My watchlist
        </button>
        {state.filters.map((x) => (
          <FilterChip key={x.id} x={x} fields={fields} meta={meta} open={editing === x.id}
            onOpen={() => setEditing(editing === x.id ? null : x.id)} onClose={() => setEditing(null)}
            onChange={(p) => updFilter(x.id, p)} onRemove={() => delFilter(x.id)} />
        ))}
        <button onClick={() => setAdding(true)} disabled={!meta} className="h-7 px-2.5 rounded-md bg-emerald-600/20 text-emerald-300 border border-emerald-500/40 hover:bg-emerald-600/30 inline-flex items-center gap-1 disabled:opacity-40">
          <Plus size={12} /> Add filter
        </button>
        {top > 0 && (
          <span className="h-7 pl-2.5 pr-1 rounded-md border border-violet-500/50 bg-violet-500/10 text-violet-200 inline-flex items-center gap-1">
            Top {top}
            <button onClick={() => patch({ top: 0 })} title="Show every matching stock" className="p-0.5 rounded hover:bg-slate-700/60 text-slate-400"><X size={11} /></button>
          </span>
        )}
        {activeCount > 0 && (
          <button onClick={() => applyScreen('All stocks', {}, 0)} className="h-7 px-2 text-slate-400 hover:text-slate-200 inline-flex items-center gap-1"><X size={12} /> Reset all</button>
        )}
        {wlErr && <span className="text-amber-400">{wlErr}</span>}
      </div>

      {/* row 3: column tabs, columns picker, search, count */}
      <div className="flex items-center gap-1 px-3 py-1.5 border-b border-slate-800 overflow-x-auto">
        {TABS.map(([k, l]) => (
          <button key={k} onClick={() => setTab(k)} className={`shrink-0 px-2.5 py-1 rounded-md ${tab === k ? 'bg-slate-700/70 text-slate-100' : 'text-slate-400 hover:text-slate-200'}`}>{l}</button>
        ))}
        <div className="relative shrink-0">
          <button onClick={() => setPicking((p) => !p)} disabled={!meta} title="Add or remove columns" className="p-1.5 rounded hover:bg-slate-800 text-slate-400 inline-flex items-center gap-1"><LayoutGrid size={13} /><Plus size={10} /></button>
          {picking && meta && <ColumnPicker fields={fields} groups={meta.groups} selected={tabCols} onToggle={toggleColumn} onClose={() => setPicking(false)} />}
        </div>
        <div className="ml-auto flex items-center gap-2 shrink-0 pl-2">
          <div className="relative">
            <Search size={12} className="absolute left-2 top-1/2 -translate-y-1/2 text-slate-500" />
            <input value={state.q} onChange={(e) => patch({ q: e.target.value })} placeholder="Search any NSE stock"
              className="w-48 bg-dark-950 border border-slate-700 rounded pl-6 pr-6 py-1 text-slate-200 placeholder:text-slate-600" />
            {searching && <button onClick={() => patch({ q: '' })} title="Clear search" className="absolute right-1 top-1/2 -translate-y-1/2 p-0.5 text-slate-500 hover:text-slate-200"><X size={11} /></button>}
          </div>
        </div>
      </div>

      <StatusLine status={status} data={data} loading={loading} err={err || metaErr} lastLoaded={lastLoaded} top={top} searching={searching} />

      {/* table */}
      <div className="flex-1 overflow-auto min-h-0">
        <table className="w-full border-separate border-spacing-0">
          <thead className="sticky top-0 z-10 bg-dark-900 text-slate-400">
            <tr>
              <th onClick={() => sortBy('symbol')} className="sticky left-0 z-20 bg-dark-900 text-left px-3 py-2 font-medium cursor-pointer border-b border-slate-800 whitespace-nowrap">
                Symbol {data && <span className="text-slate-500 font-normal">{top ? `top ${Math.min(top, data.total)}` : data.total.toLocaleString('en-IN')}</span>}{state.sort === 'symbol' && <SortMark order={state.order} />}
              </th>
              {columns.map((c) => (
                <th key={c} onClick={() => sortBy(c)} title={fields[c]?.label}
                  className={`px-2 py-2 font-medium cursor-pointer whitespace-nowrap border-b border-slate-800 select-none ${['text', 'list'].includes(fields[c]?.kind) ? 'text-left' : 'text-right'} ${state.sort === c ? 'text-emerald-300' : 'hover:text-slate-200'}`}>
                  {shortLabel(fields[c]?.label || c)}{fields[c]?.unit && ['₹ Cr', '₹', 'x'].includes(fields[c].unit) ? <span className="text-slate-600 ml-0.5">{fields[c].unit === 'x' ? '' : fields[c].unit}</span> : null}
                  {state.sort === c && <SortMark order={state.order} />}
                </th>
              ))}
              <th className="border-b border-slate-800" />
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.symbol} onClick={() => onOpen?.(r.symbol)} className="group hover:bg-slate-800/40 cursor-pointer">
                <td className="sticky left-0 bg-dark-900 group-hover:bg-slate-800 px-3 py-1.5 border-b border-slate-800/60 max-w-[220px]">
                  <div className="flex items-center gap-1.5">
                    <span className="text-slate-100 font-semibold">{r.symbol}</span>
                    {r.cap_bucket && <span className="text-[9px] px-1 rounded bg-slate-700/60 text-slate-400">{r.cap_bucket.split(' ')[0]}</span>}
                  </div>
                  <div className="text-[10px] text-slate-500 truncate">{r.name}</div>
                </td>
                {columns.map((c) => {
                  const v = r[c];
                  const f = fields[c];
                  if (c.endsWith('_label') || c === 'analyst_rating') {
                    return <td key={c} className="px-2 py-1.5 border-b border-slate-800/60 whitespace-nowrap">{v ? <span className={`px-1.5 py-0.5 rounded text-[10px] ${RATING_CLS[v] || 'text-slate-300 bg-slate-500/15'}`}>{v}</span> : <span className="text-slate-600">—</span>}</td>;
                  }
                  const left = ['text', 'list'].includes(f?.kind);
                  return (
                    <td key={c} className={`px-2 py-1.5 border-b border-slate-800/60 whitespace-nowrap tabular-nums ${left ? 'text-left max-w-[180px] truncate' : 'text-right'} ${cellClass(c, v)}`} title={left ? fmt(c, v, f) : undefined}>
                      {fmt(c, v, f)}
                    </td>
                  );
                })}
                <td className="px-2 py-1.5 border-b border-slate-800/60 whitespace-nowrap text-right">
                  <span className="opacity-0 group-hover:opacity-100 inline-flex gap-1">
                    <button onClick={(e) => { e.stopPropagation(); onOpenChart?.(r.symbol); }} title="Open chart" className="p-1 rounded hover:bg-slate-700 text-slate-300"><LineChart size={13} /></button>
                    <button onClick={(e) => addToWatchlist(r, e)} title="Add to watchlist" className="p-1 rounded hover:bg-slate-700 text-slate-300">
                      {starred[r.symbol] || (wl || []).includes(r.symbol) ? <Check size={13} className="text-emerald-400" /> : <Star size={13} />}
                    </button>
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!loading && data && rows.length === 0 && (
          <div className="p-8 text-center text-slate-500">
            {status?.priced ? (searching ? `No NSE stock matches “${state.q.trim()}”.` : 'No stocks match these filters.') : 'Prices are still loading for the first time — this takes a few minutes after the server starts.'}
          </div>
        )}
        {data && !top && rows.length < data.total && (
          <div className="p-3 text-center">
            <button onClick={() => load(PAGE, true)} disabled={loading} className="px-4 py-1.5 rounded-md border border-slate-700 text-slate-300 hover:bg-slate-800 disabled:opacity-50">
              {loading ? 'Loading…' : `Load more (${(data.total - rows.length).toLocaleString('en-IN')} left)`}
            </button>
          </div>
        )}
      </div>

      {adding && meta && <AddFilterDialog meta={meta} used={state.filters.map((x) => x.field)} onPick={addFilter} onClose={() => setAdding(false)} />}
    </div>
  );
}

const shortLabel = (l) => l.replace(' (label)', '').replace('Technical rating', 'Tech rating').replace('Oscillators rating', 'Osc rating')
  .replace('Avg volume', 'Avg vol').replace('Relative volume', 'Rel vol').replace('Market cap', 'Mkt cap').replace('Change from open %', 'Chg from open %')
  .replace('Market-cap category', 'Category');

function SortMark({ order }) {
  return <span className="ml-0.5 text-emerald-300">{order === 'desc' ? '↓' : '↑'}</span>;
}

function StatusLine({ status, data, loading, err, lastLoaded, top, searching }) {
  let text;
  let dot = 'bg-slate-500';
  if (!status) text = 'Connecting to the screener…';
  else if (!status.priced) { text = `Loading prices for ${status.universe ? status.universe.toLocaleString('en-IN') : 'all'} NSE stocks — first start takes a few minutes…`; dot = 'bg-amber-400 animate-pulse'; }
  else if (status.market_open) { text = `Live · prices refresh about every minute (Yahoo data can lag NSE by up to ~15 min)`; dot = 'bg-emerald-400 animate-pulse'; }
  else text = `Market closed · showing the ${status.last_bar_date ? new Date(status.last_bar_date).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }) : 'last'} close`;
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-1.5 text-[11px] text-slate-400 border-b border-slate-800 bg-dark-950/40">
      <span className="inline-flex items-center gap-1.5"><span className={`w-1.5 h-1.5 rounded-full ${dot}`} />{text}</span>
      {data && searching && <span className="text-sky-300">Search across all {data.universe_count.toLocaleString('en-IN')} NSE stocks · {data.total.toLocaleString('en-IN')} found</span>}
      {data && !searching && top > 0 && <span>Showing the <b className="text-slate-200">top {Math.min(top, data.total)}</b> of {data.total.toLocaleString('en-IN')} matching stocks</span>}
      {data && !searching && !top && <span><b className="text-slate-200">{data.total.toLocaleString('en-IN')}</b> of {data.universe_count.toLocaleString('en-IN')} stocks</span>}
      {status?.priced > 0 && status.with_fundamentals < status.priced && <span className="text-slate-500">Fundamentals for {status.with_fundamentals.toLocaleString('en-IN')} stocks (more fill in daily)</span>}
      {lastLoaded && <span className="text-slate-500">Updated {lastLoaded.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', second: '2-digit' })}</span>}
      {loading && <Loader2 size={11} className="animate-spin" />}
      {err && <span className="text-rose-400">{err}</span>}
    </div>
  );
}

function ScreensMenu({ open, setOpen, name, saved, onPick, onDelete }) {
  const ref = useRef(null);
  const close = useCallback(() => setOpen(false), [setOpen]);
  useOutside(ref, close, open);
  return (
    <div className="relative" ref={ref}>
      <button onClick={() => setOpen(!open)} className="h-7 px-2.5 rounded-md bg-slate-800/80 text-slate-100 font-semibold inline-flex items-center gap-1 max-w-[220px]">
        <Filter size={12} className="text-emerald-400 shrink-0" /><span className="truncate">{name}</span><ChevronRight size={12} className={`shrink-0 transition-transform ${open ? '-rotate-90' : 'rotate-90'}`} />
      </button>
      {open && (
        <div className="absolute left-0 top-8 z-40 w-80 max-h-[60vh] overflow-y-auto bg-dark-900 border border-slate-700 rounded-lg shadow-2xl p-1">
          {saved.length > 0 && <div className="px-2 pt-1.5 pb-1 text-[10px] uppercase tracking-wider text-slate-500">My screens</div>}
          {saved.map((s) => (
            <div key={s.name} className="flex items-center rounded hover:bg-slate-800">
              <button onClick={() => onPick(s.name, s.state)} className="flex-1 text-left px-2 py-1.5 text-slate-200">{s.name}</button>
              <button onClick={() => onDelete(s.name)} title="Delete" className="p-1.5 text-slate-500 hover:text-rose-400"><Trash2 size={12} /></button>
            </div>
          ))}
          <div className="px-2 pt-2 pb-1 text-[10px] uppercase tracking-wider text-slate-500">Ready-made screens</div>
          {PRESETS.map(([n, d, p]) => (
            <button key={n} onClick={() => onPick(n, p)} className="w-full text-left px-2 py-1.5 rounded hover:bg-slate-800">
              <div className="text-slate-200">{n}</div><div className="text-[10px] text-slate-500">{d}</div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function MultiSelect({ label, options, value, onChange, searchable }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState('');
  const ref = useRef(null);
  const close = useCallback(() => setOpen(false), []);
  useOutside(ref, close, open);
  const list = q ? options.filter((o) => o.toLowerCase().includes(q.toLowerCase())) : options;
  const toggle = (o) => onChange(value.includes(o) ? value.filter((v) => v !== o) : [...value, o]);
  const active = value.length > 0;
  return (
    <div className="relative" ref={ref}>
      <button onClick={() => setOpen(!open)} className={`h-7 px-2.5 rounded-md border inline-flex items-center gap-1 max-w-[260px] ${active ? 'border-sky-500/60 bg-sky-500/10 text-sky-200' : 'border-slate-700 text-slate-300 hover:bg-slate-800'}`}>
        <span className="truncate">{label}{active ? `: ${value.length > 2 ? `${value.length} selected` : value.join(', ')}` : ''}</span>
        <ChevronRight size={11} className={`shrink-0 ${open ? '-rotate-90' : 'rotate-90'}`} />
      </button>
      {open && (
        <div className="absolute left-0 top-8 z-40 w-72 bg-dark-900 border border-slate-700 rounded-lg shadow-2xl p-1.5">
          {searchable && <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder={`Search ${label.toLowerCase()}`} className="w-full mb-1 bg-dark-950 border border-slate-700 rounded px-2 py-1 text-slate-200" />}
          <div className="max-h-72 overflow-y-auto">
            {list.length === 0 && <div className="px-2 py-2 text-slate-500">Nothing to choose yet.</div>}
            {list.map((o) => (
              <label key={o} className="flex items-center gap-2 px-2 py-1 rounded hover:bg-slate-800 cursor-pointer text-slate-200">
                <input type="checkbox" checked={value.includes(o)} onChange={() => toggle(o)} className="accent-emerald-500" />{o}
              </label>
            ))}
          </div>
          {active && <button onClick={() => onChange([])} className="mt-1 w-full text-left px-2 py-1 text-slate-400 hover:text-slate-200">Clear</button>}
        </div>
      )}
    </div>
  );
}

function optionsFor(field, meta) {
  if (field === 'patterns') return meta.patterns || [];
  if (field === 'indices') return meta.indices || [];
  if (field === 'cap_bucket') return meta.buckets || [];
  if (field === 'sector') return meta.sectors || [];
  if (field === 'industry') return meta.industries || [];
  if (field === 'series') return ['EQ', 'BE'];
  if (field === 'analyst_rating') return meta.analyst_ratings?.length ? meta.analyst_ratings : ['Strong buy', 'Buy', 'Neutral', 'Sell', 'Strong sell'];
  if (field.endsWith('_label')) return meta.ratings || [];
  return [];
}

function FilterChip({ x, fields, meta, open, onOpen, onClose, onChange, onRemove }) {
  const ref = useRef(null);
  useOutside(ref, onClose, open);
  const f = fields[x.field] || {};
  const ok = filterComplete(x, fields);
  const numeric = ['num', 'pct', 'cr', 'vol', 'int'].includes(f.kind);
  const refOps = ['above', 'below', 'crosses_above', 'crosses_below', 'crosses'].includes(x.op);
  const seriesFields = Object.entries(fields).filter(([, v]) => v.series);
  const ops = numeric ? [...NUM_OPS, ...(f.series ? SERIES_OPS : [])] : f.kind === 'bool' ? [['is_true', 'Yes'], ['is_false', 'No']] : [['in', 'Is any of'], ['not_in', 'Is none of']];
  const opts = optionsFor(x.field, meta || {});
  return (
    <div className="relative" ref={ref}>
      <span className={`h-7 pl-2.5 pr-1 rounded-md border inline-flex items-center gap-1 max-w-[340px] ${ok ? 'border-emerald-500/50 bg-emerald-500/10 text-emerald-200' : 'border-dashed border-slate-600 text-slate-300'}`}>
        <button onClick={onOpen} className="truncate">{chipText(x, fields)}</button>
        <button onClick={onRemove} title="Remove filter" className="p-0.5 rounded hover:bg-slate-700/60 text-slate-400"><X size={11} /></button>
      </span>
      {open && (
        <div className="absolute left-0 top-8 z-40 w-80 bg-dark-900 border border-slate-700 rounded-lg shadow-2xl p-3 space-y-2">
          <div className="text-slate-200 font-medium">{f.label}{f.unit ? <span className="text-slate-500 font-normal"> ({f.unit})</span> : null}</div>
          <select value={x.op} onChange={(e) => onChange({ op: e.target.value })} className="w-full bg-dark-950 border border-slate-700 rounded px-2 py-1 text-slate-200">
            {ops.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select>
          {numeric && !refOps && (
            <div className="flex items-center gap-1.5">
              <input autoFocus type="number" value={x.value} onChange={(e) => onChange({ value: e.target.value })} placeholder={x.op.includes('between') ? 'from' : 'value'}
                className="w-full bg-dark-950 border border-slate-700 rounded px-2 py-1 text-slate-200" />
              {x.op.includes('between') && <>
                <span className="text-slate-500">–</span>
                <input type="number" value={x.value2} onChange={(e) => onChange({ value2: e.target.value })} placeholder="to" className="w-full bg-dark-950 border border-slate-700 rounded px-2 py-1 text-slate-200" />
              </>}
            </div>
          )}
          {numeric && !refOps && QUICK_VALUES[x.field] && (
            <div className="flex flex-wrap gap-1">
              {QUICK_VALUES[x.field].map(([op, a, b]) => (
                <button key={`${op}${a}${b ?? ''}`} onClick={() => onChange({ op, value: String(a), value2: b === undefined ? '' : String(b) })}
                  className="px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 hover:bg-slate-700">{OP_LABEL[op]} {a}{b !== undefined ? `–${b}` : ''}</button>
              ))}
            </div>
          )}
          {refOps && (
            <div className="space-y-1.5">
              <select value={x.ref || ''} onChange={(e) => onChange({ ref: e.target.value || null })} className="w-full bg-dark-950 border border-slate-700 rounded px-2 py-1 text-slate-200">
                <option value="">A fixed value…</option>
                {seriesFields.filter(([k]) => k !== x.field).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
              </select>
              <input type="number" value={x.value} onChange={(e) => onChange({ value: e.target.value })}
                placeholder={x.ref ? (x.op.startsWith('cross') ? 'not used for crossings' : 'by at least % (optional)') : 'value, e.g. 30'}
                disabled={!!x.ref && x.op.startsWith('cross')} className="w-full bg-dark-950 border border-slate-700 rounded px-2 py-1 text-slate-200 disabled:opacity-40" />
              <p className="text-[10px] text-slate-500 leading-snug">Crossings compare today with the previous session (daily bars).</p>
            </div>
          )}
          {(x.op === 'in' || x.op === 'not_in') && (
            <div className="max-h-56 overflow-y-auto border border-slate-800 rounded">
              {opts.length === 0 && <div className="p-2 text-slate-500">No values yet.</div>}
              {opts.map((o) => (
                <label key={o} className="flex items-center gap-2 px-2 py-1 hover:bg-slate-800 cursor-pointer text-slate-200">
                  <input type="checkbox" className="accent-emerald-500" checked={(x.values || []).includes(o)}
                    onChange={() => onChange({ values: (x.values || []).includes(o) ? x.values.filter((v) => v !== o) : [...(x.values || []), o] })} />{o}
                </label>
              ))}
            </div>
          )}
          <div className="flex justify-between pt-1">
            <button onClick={onRemove} className="text-slate-400 hover:text-rose-400 inline-flex items-center gap-1"><Trash2 size={12} /> Remove</button>
            <button onClick={onClose} className="px-3 py-1 rounded bg-emerald-600/25 text-emerald-200 border border-emerald-500/40">Done</button>
          </div>
        </div>
      )}
    </div>
  );
}

function AddFilterDialog({ meta, used, onPick, onClose }) {
  const [group, setGroup] = useState('All');
  const [q, setQ] = useState('');
  const groups = meta.groups || {};
  const entries = Object.entries(meta.fields).filter(([k]) => !NOT_FILTERABLE.has(k));
  const ql = q.trim().toLowerCase();
  const list = entries.filter(([k, v]) => (group === 'All' || v.group === group) && (!ql || v.label.toLowerCase().includes(ql) || k.includes(ql)));
  useEffect(() => {
    const h = (e) => { if (e.key === 'Escape') { e.stopPropagation(); onClose(); } };
    window.addEventListener('keydown', h, true);
    return () => window.removeEventListener('keydown', h, true);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-[60] bg-black/50 flex items-start justify-center pt-[8vh] p-3" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="w-full max-w-3xl h-[70vh] bg-dark-900 border border-slate-700 rounded-xl shadow-2xl flex flex-col overflow-hidden">
        <div className="flex items-center gap-2 px-4 py-2.5 border-b border-slate-800">
          <span className="text-sm font-semibold text-slate-100">Add filter</span>
          <div className="relative flex-1 max-w-sm ml-2">
            <Search size={13} className="absolute left-2 top-1/2 -translate-y-1/2 text-slate-500" />
            <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search filters, e.g. RSI, gap, ROE" className="w-full bg-dark-950 border border-slate-700 rounded pl-7 pr-2 py-1.5 text-xs text-slate-200" />
          </div>
          <button onClick={onClose} className="ml-auto p-1.5 rounded hover:bg-slate-800 text-slate-400" aria-label="Close"><X size={16} /></button>
        </div>
        <div className="flex-1 flex min-h-0">
          <div className="w-44 shrink-0 border-r border-slate-800 p-1.5 overflow-y-auto text-xs">
            {['All', ...Object.keys(groups)].map((g) => (
              <button key={g} onClick={() => setGroup(g)} className={`w-full flex justify-between px-2 py-1.5 rounded ${group === g ? 'bg-slate-800 text-slate-100' : 'text-slate-400 hover:text-slate-200'}`}>
                <span>{g}</span><span className="text-slate-600">{g === 'All' ? entries.length : (groups[g] || []).filter((k) => !NOT_FILTERABLE.has(k)).length}</span>
              </button>
            ))}
          </div>
          <div className="flex-1 overflow-y-auto p-1.5 grid grid-cols-1 sm:grid-cols-2 content-start gap-x-2 text-xs">
            {list.map(([k, v]) => (
              <button key={k} onClick={() => onPick(k)} className="flex items-center justify-between text-left px-2 py-1.5 rounded hover:bg-slate-800 text-slate-200">
                <span>{v.label}{v.unit && v.unit !== 'x' ? <span className="text-slate-500"> ({v.unit})</span> : null}{group === 'All' && <span className="text-slate-600"> · {v.group}</span>}</span>
                {used.includes(k) && <Check size={12} className="text-emerald-400 shrink-0" />}
              </button>
            ))}
            {list.length === 0 && <div className="p-3 text-slate-500">No filter matches “{q}”.</div>}
          </div>
        </div>
      </div>
    </div>
  );
}

function ColumnPicker({ fields, groups, selected, onToggle, onClose }) {
  const ref = useRef(null);
  const [q, setQ] = useState('');
  useOutside(ref, onClose, true);
  const ql = q.trim().toLowerCase();
  return (
    <div ref={ref} className="absolute left-0 top-8 z-40 w-80 bg-dark-900 border border-slate-700 rounded-lg shadow-2xl p-1.5">
      <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search columns" className="w-full mb-1 bg-dark-950 border border-slate-700 rounded px-2 py-1 text-slate-200" />
      <div className="max-h-80 overflow-y-auto">
        {Object.entries(groups).map(([g, keys]) => {
          const ks = keys.filter((k) => !['symbol', 'name'].includes(k) && (!ql || fields[k].label.toLowerCase().includes(ql)));
          if (!ks.length) return null;
          return (
            <div key={g}>
              <div className="px-2 pt-2 pb-0.5 text-[10px] uppercase tracking-wider text-slate-500">{g}</div>
              {ks.map((k) => (
                <label key={k} className="flex items-center gap-2 px-2 py-1 rounded hover:bg-slate-800 cursor-pointer text-slate-200">
                  <input type="checkbox" className="accent-emerald-500" checked={selected.includes(k)} onChange={() => onToggle(k)} />{fields[k].label}
                </label>
              ))}
            </div>
          );
        })}
      </div>
    </div>
  );
}
