import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { X, Loader2, Layers, Trash2, Info, RefreshCw } from 'lucide-react';
import { apiFetch } from '../../api';
import PayoffChart from './PayoffChart';

const inr = (v, d = 2) => `₹${Number(v || 0).toLocaleString('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d })}`;
const legKey = (l) => `${l.expiry}|${l.strike}|${l.type}|${l.side}`;

/** F&O terminal: option chain with Greeks, strategy basket with payoff, and options positions. */
export default function FnoTerminal({ onClose, isLoggedIn, onTraded, marketOpen }) {
  const [meta, setMeta] = useState(null);
  const [und, setUnd] = useState('NIFTY');
  const [expiry, setExpiry] = useState(null);
  const [chain, setChain] = useState(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState('');
  const [legs, setLegs] = useState([]);
  const [payoff, setPayoff] = useState(null);
  const [tab, setTab] = useState('chain');
  const [positions, setPositions] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const atmRef = useRef(null);

  useEffect(() => { apiFetch('/api/fno/underlyings', { auth: false }).then(setMeta).catch(() => {}); }, []);
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose?.(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const loadChain = useCallback(async (u = und, e = expiry) => {
    setLoading(true); setErr('');
    try {
      const qs = new URLSearchParams({ underlying: u, width: '15' });
      if (e) qs.set('expiry', e);
      const c = await apiFetch(`/api/fno/chain?${qs}`, { auth: false, timeoutMs: 60000 });
      setChain(c);
      if (!e || e !== c.expiry) setExpiry(c.expiry);
    } catch (e2) { setErr(e2.message); } finally { setLoading(false); }
  }, [und, expiry]);

  useEffect(() => { loadChain(und, null); setLegs([]); }, [und]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (chain && atmRef.current) atmRef.current.scrollIntoView({ block: 'center' }); }, [chain?.underlying, chain?.expiry]);

  const loadPositions = useCallback(async () => {
    if (!isLoggedIn) return;
    try { setPositions(await apiFetch('/api/fno/positions', { timeoutMs: 60000 })); } catch (e) { setErr(e.message); }
  }, [isLoggedIn]);
  useEffect(() => { if (tab === 'positions') loadPositions(); }, [tab, loadPositions]);

  // Recompute payoff whenever the basket changes
  useEffect(() => {
    if (!legs.length) { setPayoff(null); return undefined; }
    const t = setTimeout(async () => {
      try { setPayoff(await apiFetch('/api/fno/payoff', { method: 'POST', auth: false, body: { legs } })); } catch (e) { setErr(e.message); }
    }, 250);
    return () => clearTimeout(t);
  }, [legs]);

  const addLeg = (strike, type, side) => {
    setLegs((ls) => {
      const leg = { underlying: und, expiry, strike, type, side, lots: 1 };
      const i = ls.findIndex((l) => legKey(l) === legKey(leg));
      if (i >= 0) { const c = ls.slice(); c[i] = { ...c[i], lots: c[i].lots + 1 }; return c; }
      return [...ls, leg];
    });
  };

  const preset = (name) => {
    if (!chain) return;
    const a = chain.atm, s = chain.step;
    const L = (strike, type, side) => ({ underlying: und, expiry: chain.expiry, strike, type, side, lots: 1 });
    const map = {
      'Long straddle': [L(a, 'CE', 'BUY'), L(a, 'PE', 'BUY')],
      'Short strangle': [L(a + 4 * s, 'CE', 'SELL'), L(a - 4 * s, 'PE', 'SELL')],
      'Bull call spread': [L(a, 'CE', 'BUY'), L(a + 4 * s, 'CE', 'SELL')],
      'Bear put spread': [L(a, 'PE', 'BUY'), L(a - 4 * s, 'PE', 'SELL')],
      'Iron condor': [L(a + 4 * s, 'CE', 'SELL'), L(a + 8 * s, 'CE', 'BUY'), L(a - 4 * s, 'PE', 'SELL'), L(a - 8 * s, 'PE', 'BUY')],
    };
    setLegs(map[name]);
  };

  const placeAll = async () => {
    setBusy(true); setErr(''); setMsg('');
    const done = [];
    try {
      for (const l of legs) {
        const r = await apiFetch('/api/fno/orders', { method: 'POST', body: { underlying: l.underlying, expiry: l.expiry, strike: l.strike, opt_type: l.type, side: l.side, lots: l.lots } });
        done.push(r.message);
      }
      setMsg(done.join(' · '));
      setLegs([]);
      onTraded?.();
      setTab('positions');
    } catch (e) {
      setErr((done.length ? `Placed ${done.length} leg(s), then: ` : '') + e.message);
    } finally { setBusy(false); }
  };

  const exitPos = async (p) => {
    setBusy(true); setErr('');
    try { const r = await apiFetch(`/api/fno/positions/${p.id}/exit`, { method: 'POST' }); setMsg(r.message); loadPositions(); onTraded?.(); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  };

  const underlyings = useMemo(() => [...(meta?.indices || []).map((i) => i.symbol), ...(meta?.stocks || [])], [meta]);
  const inBasket = (strike, type, side) => legs.some((l) => l.strike === strike && l.type === type && l.side === side && l.expiry === expiry);
  const BS = ({ strike, type }) => (
    <span className="inline-flex gap-0.5">
      {['BUY', 'SELL'].map((side) => (
        <button key={side} type="button" onClick={() => addLeg(strike, type, side)} title={`${side === 'BUY' ? 'Buy' : 'Sell'} ${strike} ${type}`}
          className={`w-5 h-5 rounded text-[9px] font-black ${side === 'BUY' ? 'bg-emerald-600/80 hover:bg-emerald-500' : 'bg-rose-600/80 hover:bg-rose-500'} text-white ${inBasket(strike, type, side) ? 'ring-2 ring-amber-400' : ''}`}>
          {side[0]}
        </button>
      ))}
    </span>
  );

  return (
    <div className="fixed inset-0 z-[60] bg-black/60 backdrop-blur-sm flex items-center justify-center p-2 sm:p-4" onMouseDown={onClose}>
      <div role="dialog" aria-label="F&O options terminal" onMouseDown={(e) => e.stopPropagation()}
        className="w-full max-w-7xl h-[94vh] flex flex-col bg-dark-800 border border-slate-700 rounded-2xl shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="px-4 py-3 border-b border-slate-800 flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-lg bg-violet-600/20 border border-violet-500/40 flex items-center justify-center text-violet-300"><Layers size={16} /></div>
            <div>
              <div className="text-sm font-bold text-white">F&O · Options</div>
              <div className="text-[10px] text-slate-400">Paper trading · NSE contract specs</div>
            </div>
          </div>
          <select value={und} onChange={(e) => setUnd(e.target.value)} className="bg-dark-900 border border-slate-700 rounded-lg px-2 py-1.5 text-xs text-white">
            {(underlyings.length ? underlyings : ['NIFTY']).map((u) => <option key={u} value={u}>{u}</option>)}
          </select>
          <select value={expiry || ''} onChange={(e) => { setExpiry(e.target.value); loadChain(und, e.target.value); }} className="bg-dark-900 border border-slate-700 rounded-lg px-2 py-1.5 text-xs text-white">
            {(chain?.expiries || []).map((e) => <option key={e} value={e}>{new Date(e + 'T00:00:00').toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: '2-digit', weekday: 'short' })}</option>)}
          </select>
          {chain && (
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] font-mono text-slate-300">
              <span>Spot <b className="text-white">{chain.spot.toLocaleString('en-IN')}</b> <span className={chain.spot_change_pct >= 0 ? 'text-trade-green' : 'text-trade-red'}>({chain.spot_change_pct >= 0 ? '+' : ''}{chain.spot_change_pct}%)</span></span>
              <span>Fut <b className="text-white">{chain.future.toLocaleString('en-IN')}</b></span>
              <span>ATM IV <b className="text-white">{chain.atm_iv}%</b></span>
              <span>Lot <b className="text-white">{chain.lot_size}</b></span>
              <span>DTE <b className="text-white">{chain.days_to_expiry}</b></span>
            </div>
          )}
          <div className="ml-auto flex items-center gap-1">
            <button onClick={() => loadChain()} className="p-1.5 rounded text-slate-400 hover:text-white" title="Refresh"><RefreshCw size={14} className={loading ? 'animate-spin' : ''} /></button>
            <button onClick={onClose} className="p-1.5 rounded text-slate-400 hover:text-white" aria-label="Close"><X size={16} /></button>
          </div>
        </div>
        {!marketOpen && <div className="px-4 py-1.5 text-[11px] text-amber-300 bg-amber-950/30 border-b border-amber-800/40">Market is closed: you can study the chain and build strategies; orders are accepted 09:15-15:30 IST.</div>}
        {err && <div className="px-4 py-1.5 text-[11px] text-rose-300 bg-rose-950/30 border-b border-rose-800/40">{err}</div>}
        {msg && <div className="px-4 py-1.5 text-[11px] text-emerald-300 bg-emerald-950/30 border-b border-emerald-800/40">{msg}</div>}

        <div className="flex-1 min-h-0 flex flex-col lg:flex-row">
          {/* Left: chain / positions */}
          <div className="flex-1 min-w-0 flex flex-col border-r border-slate-800">
            <div className="flex gap-1 px-3 pt-2 border-b border-slate-800 text-xs">
              {[['chain', 'Option chain'], ['positions', 'F&O positions']].map(([k, l]) => (
                <button key={k} onClick={() => setTab(k)} className={`px-3 py-1.5 border-b-2 -mb-px font-semibold ${tab === k ? 'border-violet-400 text-white' : 'border-transparent text-slate-400 hover:text-slate-200'}`}>{l}</button>
              ))}
            </div>
            {tab === 'chain' && (
              <div className="flex-1 overflow-auto">
                {!chain && loading && <div className="p-6 text-slate-400 text-xs flex items-center gap-2"><Loader2 size={14} className="animate-spin" /> Loading chain…</div>}
                {chain && (
                  <table className="w-full text-[11px] font-mono">
                    <thead className="sticky top-0 bg-dark-900 text-slate-400 z-10">
                      <tr>
                        <th className="py-1.5 px-1 text-center text-emerald-300 font-sans" colSpan={5}>CALLS</th>
                        <th className="py-1.5 px-1" />
                        <th className="py-1.5 px-1 text-center text-rose-300 font-sans" colSpan={5}>PUTS</th>
                      </tr>
                      <tr className="text-[10px]">
                        <th className="px-1 text-right">Δ</th><th className="px-1 text-right">θ/day</th><th className="px-1 text-right">IV</th><th className="px-1 text-right">LTP</th><th className="px-1" />
                        <th className="px-2 text-center text-white">Strike</th>
                        <th className="px-1" /><th className="px-1 text-left">LTP</th><th className="px-1 text-left">IV</th><th className="px-1 text-left">θ/day</th><th className="px-1 text-left">Δ</th>
                      </tr>
                    </thead>
                    <tbody>
                      {chain.rows.map((r) => {
                        const atm = r.strike === chain.atm;
                        const ceItm = r.strike < chain.spot, peItm = r.strike > chain.spot;
                        return (
                          <tr key={r.strike} ref={atm ? atmRef : null} className={`border-b border-slate-800/50 ${atm ? 'bg-violet-500/10' : ''}`}>
                            <td className={`px-1 py-1 text-right ${ceItm ? 'bg-amber-500/5' : ''}`}>{r.CE.delta.toFixed(2)}</td>
                            <td className={`px-1 text-right text-rose-300/80 ${ceItm ? 'bg-amber-500/5' : ''}`}>{r.CE.theta.toFixed(1)}</td>
                            <td className={`px-1 text-right text-slate-400 ${ceItm ? 'bg-amber-500/5' : ''}`}>{r.CE.iv.toFixed(1)}</td>
                            <td className={`px-1 text-right font-bold text-white ${ceItm ? 'bg-amber-500/5' : ''}`} title={`Bid ${r.CE.bid} / Ask ${r.CE.ask}`}>{r.CE.ltp.toFixed(2)}</td>
                            <td className={`px-1 ${ceItm ? 'bg-amber-500/5' : ''}`}><BS strike={r.strike} type="CE" /></td>
                            <td className={`px-2 text-center font-bold ${atm ? 'text-violet-300' : 'text-slate-200'}`}>{r.strike}{atm && <span className="ml-1 text-[8px] align-top">ATM</span>}</td>
                            <td className={`px-1 ${peItm ? 'bg-amber-500/5' : ''}`}><BS strike={r.strike} type="PE" /></td>
                            <td className={`px-1 font-bold text-white ${peItm ? 'bg-amber-500/5' : ''}`} title={`Bid ${r.PE.bid} / Ask ${r.PE.ask}`}>{r.PE.ltp.toFixed(2)}</td>
                            <td className={`px-1 text-slate-400 ${peItm ? 'bg-amber-500/5' : ''}`}>{r.PE.iv.toFixed(1)}</td>
                            <td className={`px-1 text-rose-300/80 ${peItm ? 'bg-amber-500/5' : ''}`}>{r.PE.theta.toFixed(1)}</td>
                            <td className={`px-1 ${peItm ? 'bg-amber-500/5' : ''}`}>{r.PE.delta.toFixed(2)}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                )}
                {chain && <p className="p-3 text-[10px] text-slate-500 flex gap-1.5"><Info size={12} className="shrink-0" />{chain.pricing_note} Shaded = in the money. Hover a premium for bid/ask; you buy at the ask and sell at the bid.</p>}
              </div>
            )}
            {tab === 'positions' && (
              <div className="flex-1 overflow-auto p-3 text-xs">
                {!isLoggedIn && <div className="text-slate-400">Log in to trade options.</div>}
                {positions && (
                  <>
                    <div className="flex flex-wrap gap-4 mb-2 font-mono text-[11px] text-slate-400">
                      <span>MTM <b className={positions.mtm >= 0 ? 'text-trade-green' : 'text-trade-red'}>{inr(positions.mtm)}</b></span>
                      <span>Unrealised <b className={positions.unrealized_pnl >= 0 ? 'text-trade-green' : 'text-trade-red'}>{inr(positions.unrealized_pnl)}</b></span>
                      <span>Margin blocked <b className="text-slate-200">{inr(positions.margin_blocked, 0)}</b></span>
                      <span>Net Δ <b className="text-slate-200">{positions.net_greeks.delta}</b> θ/day <b className="text-slate-200">{inr(positions.net_greeks.theta)}</b> vega <b className="text-slate-200">{positions.net_greeks.vega}</b></span>
                    </div>
                    {!positions.positions.length && <div className="text-slate-500 py-6 text-center">No option positions yet. Build a strategy from the chain and place it.</div>}
                    <table className="w-full text-[11px]">
                      <thead className="text-slate-400 text-[10px] uppercase">
                        <tr><th className="text-left py-1">Contract</th><th className="text-right">Qty (lots)</th><th className="text-right">Avg</th><th className="text-right">LTP</th><th className="text-right">P&L</th><th className="text-right">Δ</th><th className="text-right">DTE</th><th /></tr>
                      </thead>
                      <tbody className="font-mono">
                        {positions.positions.map((p) => {
                          const pnl = p.unrealized_pnl + p.realized_pnl;
                          return (
                            <tr key={p.id} className="border-t border-slate-800/60">
                              <td className="py-1.5 font-sans font-semibold text-white">{p.contract}{p.quantity === 0 && <span className="ml-1 text-[9px] text-slate-500">closed</span>}</td>
                              <td className={`text-right ${p.quantity > 0 ? 'text-emerald-300' : p.quantity < 0 ? 'text-rose-300' : 'text-slate-500'}`}>{p.quantity} ({p.lots})</td>
                              <td className="text-right">{p.avg_price.toFixed(2)}</td>
                              <td className="text-right text-white">{p.ltp != null ? p.ltp.toFixed(2) : '-'}</td>
                              <td className={`text-right font-bold ${pnl >= 0 ? 'text-trade-green' : 'text-trade-red'}`}>{inr(pnl)}</td>
                              <td className="text-right">{p.delta != null ? (p.delta * p.quantity).toFixed(1) : '-'}</td>
                              <td className="text-right">{p.days_to_expiry}</td>
                              <td className="text-right">{p.quantity !== 0 && <button disabled={busy} onClick={() => exitPos(p)} className="px-2 py-0.5 rounded bg-rose-950/70 border border-rose-800 text-rose-300 hover:bg-rose-800 hover:text-white text-[10px] font-semibold">Exit</button>}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </>
                )}
              </div>
            )}
          </div>

          {/* Right: strategy basket + payoff */}
          <div className="w-full lg:w-[420px] shrink-0 flex flex-col min-h-0 overflow-y-auto">
            <div className="p-3 border-b border-slate-800">
              <div className="flex items-center justify-between mb-2">
                <span className="text-xs font-bold text-white">Strategy builder</span>
                {legs.length > 0 && <button onClick={() => setLegs([])} className="text-[10px] text-slate-400 hover:text-white flex items-center gap-1"><Trash2 size={11} /> Clear</button>}
              </div>
              <div className="flex flex-wrap gap-1 mb-2">
                {['Long straddle', 'Short strangle', 'Bull call spread', 'Bear put spread', 'Iron condor'].map((p) => (
                  <button key={p} onClick={() => preset(p)} className="px-2 py-0.5 rounded-full border border-slate-700 text-[10px] text-slate-300 hover:border-violet-500 hover:text-white">{p}</button>
                ))}
              </div>
              {!legs.length && <p className="text-[11px] text-slate-500">Tap <b className="text-emerald-400">B</b> / <b className="text-rose-400">S</b> on any strike, or pick a preset.</p>}
              <div className="space-y-1">
                {legs.map((l, i) => (
                  <div key={legKey(l)} className="flex items-center gap-2 text-[11px] font-mono bg-dark-900/70 border border-slate-800 rounded-lg px-2 py-1">
                    <span className={`font-bold w-8 ${l.side === 'BUY' ? 'text-emerald-400' : 'text-rose-400'}`}>{l.side}</span>
                    <span className="flex-1 text-slate-200">{l.strike} {l.type} · {new Date(l.expiry + 'T00:00:00').toLocaleDateString('en-IN', { day: '2-digit', month: 'short' })}</span>
                    <input type="number" min="1" value={l.lots} onChange={(e) => setLegs((ls) => ls.map((x, j) => (j === i ? { ...x, lots: Math.max(1, parseInt(e.target.value, 10) || 1) } : x)))}
                      className="w-12 bg-dark-800 border border-slate-700 rounded px-1 py-0.5 text-white text-right" aria-label="Lots" />
                    <span className="text-slate-500">lot</span>
                    <button onClick={() => setLegs((ls) => ls.filter((_, j) => j !== i))} className="text-slate-500 hover:text-rose-300" aria-label="Remove leg"><X size={12} /></button>
                  </div>
                ))}
              </div>
            </div>
            <div className="p-3">
              <PayoffChart data={payoff} />
              {payoff && (
                <div className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-[11px] font-mono">
                  <span className="text-slate-400">Max profit</span><span className="text-right text-trade-green">{payoff.max_profit == null ? 'Unlimited' : inr(payoff.max_profit, 0)}</span>
                  <span className="text-slate-400">Max loss</span><span className="text-right text-trade-red">{payoff.max_loss == null ? 'Unlimited' : inr(payoff.max_loss, 0)}</span>
                  <span className="text-slate-400">Breakeven(s)</span><span className="text-right text-amber-300">{payoff.breakevens.map((b) => b.toFixed(0)).join(' / ') || '-'}</span>
                  <span className="text-slate-400">Net premium</span><span className={`text-right ${payoff.net_premium >= 0 ? 'text-trade-green' : 'text-trade-red'}`}>{payoff.net_premium >= 0 ? 'Credit ' : 'Debit '}{inr(Math.abs(payoff.net_premium), 0)}</span>
                  <span className="text-slate-400">Margin (est.)</span><span className="text-right text-slate-200">{inr(payoff.margin_estimate, 0)}</span>
                  <span className="text-slate-400">Net Δ / θ per day</span><span className="text-right text-slate-200">{payoff.greeks.delta} / {inr(payoff.greeks.theta, 0)}</span>
                  <span className="text-slate-400">Net vega / γ</span><span className="text-right text-slate-200">{payoff.greeks.vega} / {payoff.greeks.gamma}</span>
                </div>
              )}
              {legs.length > 0 && (
                <button onClick={placeAll} disabled={busy || !isLoggedIn || !marketOpen}
                  title={!marketOpen ? 'Orders are accepted 09:15-15:30 IST' : !isLoggedIn ? 'Log in to trade' : ''}
                  className="mt-3 w-full py-2.5 rounded-lg bg-violet-600 hover:bg-violet-500 disabled:opacity-50 text-white text-xs font-bold flex items-center justify-center gap-2">
                  {busy && <Loader2 size={13} className="animate-spin" />} Place {legs.length} leg{legs.length > 1 ? 's' : ''} (paper)
                </button>
              )}
              <p className="mt-2 text-[10px] text-slate-500">Margin is SPAN-style: the worst loss across ±15% price scenarios plus exposure margin, with hedges netted (spreads and condors need far less than naked shorts). Real exchange margin can differ. Charges per Zerodha: ₹20/order, STT 0.15% on sells, exchange, SEBI, stamp, GST.</p>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
