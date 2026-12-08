import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Play, Pause, SkipForward, X, History, Loader2 } from 'lucide-react';
import { apiFetch } from '../../api';
import { applyFill, AUTO_SQUAREOFF_FEE, checkOrder, freshAccount, istDay, istMinutes, markToMarket, REPLAY_CAPITAL } from './replayAccount';

const SPEEDS = [1, 2, 5, 10, 20];
const inr = (v) => `₹${Number(v || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;
const MIS_CUTOFF = 15 * 60 + 20;
const TF_MIN = { '1m': 1, '5m': 5, '15m': 15, '1h': 60, '2h': 120, '4h': 240 };

const fmtTime = (t, daily) => new Date(t * 1000).toLocaleString('en-IN', daily
  ? { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', year: 'numeric' }
  : { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false });

async function serverCharges(action, quantity, price, product) {
  try {
    const r = await apiFetch('/api/charges/estimate', { method: 'POST', auth: false, body: { action, quantity, price, product_type: product } });
    return r.total_charges;
  } catch {
    return null;
  }
}

/**
 * Bar replay controller + practice trading. Owns no candles itself: the parent shows full.slice(0, idx + 1).
 * Orders fill at the close of the newest revealed bar (the last traded price at that moment).
 */
export default function ReplayBar({ replay, setReplay, timeframe, symbol }) {
  const { full, idx, phase } = replay;
  const daily = ['1d', '1wk', '1mo', '1y'].includes(timeframe);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(2);
  const [qty, setQty] = useState(10);
  const [product, setProduct] = useState(daily ? 'CNC' : 'MIS');
  const [acc, setAcc] = useState(freshAccount);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const accRef = useRef(acc);
  accRef.current = acc;

  const bar = full[idx];
  const price = bar?.close ?? 0;
  const atEnd = idx >= full.length - 1;
  const barEnd = (b) => istMinutes(b.time) + (TF_MIN[timeframe] || 5);      // bar time is its open; price is its close
  const afterCutoff = !daily && bar ? barEnd(bar) >= MIS_CUTOFF : false;

  const fill = useCallback(async (side, q, reason = '', fee = null) => {
    const a = accRef.current;
    const err = reason ? null : checkOrder(a, side, q, price, product, afterCutoff);
    if (err) { setMsg(err); return; }
    setBusy(true);
    const ch = fee !== null ? fee : await serverCharges(side, q, price, product);
    setBusy(false);
    if (ch === null) { setMsg("Couldn't reach the server for charges; try again."); return; }
    setAcc((cur) => applyFill(cur, { side, qty: q, price, charges: ch, time: bar.time, reason }));
    setMsg('');
  }, [price, product, bar, afterCutoff]);

  // Advance one bar: also enforces the 15:20 intraday square-off like the live broker
  const step = useCallback(() => {
    setReplay((r) => {
      if (!r || r.idx >= r.full.length - 1) return r;
      return { ...r, idx: r.idx + 1 };
    });
  }, [setReplay]);

  useEffect(() => {
    if (!bar) return;
    setAcc((a) => markToMarket(a, price));
    const a = accRef.current;
    if (product === 'MIS' && !daily && a.qty !== 0) {
      const prev = full[idx - 1];
      const crossedCutoff = barEnd(bar) >= MIS_CUTOFF || (prev && istDay(prev.time) !== istDay(bar.time));
      if (crossedCutoff) {
        const side = a.qty > 0 ? 'SELL' : 'BUY';
        const q = Math.abs(a.qty);
        // Day changed before we saw 15:20: square off at the previous session's last close
        const px = prev && istDay(prev.time) !== istDay(bar.time) ? prev.close : price;
        serverCharges(side, q, px, 'MIS').then((ch) => {
          setAcc((cur) => (cur.qty === a.qty ? applyFill(cur, { side, qty: q, price: px, charges: (ch || 0) + AUTO_SQUAREOFF_FEE, time: bar.time, reason: 'Auto square-off 15:20' }) : cur));
          setMsg(`Intraday position auto-squared off at ₹${px} (+₹${AUTO_SQUAREOFF_FEE} fee), as a broker does at 15:20.`);
        });
      }
    }
  }, [idx]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!playing || phase !== 'play') return undefined;
    if (atEnd) { setPlaying(false); return undefined; }
    const id = setInterval(step, 1000 / speed);
    return () => clearInterval(id);
  }, [playing, speed, phase, atEnd, step]);

  useEffect(() => {
    const onKey = (e) => {
      if (/INPUT|TEXTAREA|SELECT/.test(e.target?.tagName || '')) return;
      if (e.key === 'ArrowRight' && e.shiftKey && phase === 'play') { e.preventDefault(); step(); }
      if (e.key === ' ' && e.shiftKey && phase === 'play') { e.preventDefault(); setPlaying((p) => !p); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [phase, step]);

  const equity = acc.cash + acc.qty * price;
  const unreal = acc.qty ? (price - acc.avg) * acc.qty : 0;
  const net = equity - REPLAY_CAPITAL;
  const closed = acc.wins + acc.losses;
  const minStart = Math.min(50, full.length - 2);

  return (
    <div className="absolute bottom-3 left-1/2 -translate-x-1/2 z-30 w-[min(860px,calc(100%-1.5rem))] bg-dark-900/95 border border-sky-500/40 rounded-xl shadow-2xl backdrop-blur-md text-xs">
      <div className="flex flex-wrap items-center gap-2 px-3 py-2 border-b border-slate-800">
        <History size={14} className="text-sky-400" />
        <span className="font-semibold text-slate-100">Bar replay</span>
        <span className="font-mono text-slate-400">{symbol} · {timeframe}</span>
        <span className="font-mono text-sky-300">{bar ? fmtTime(bar.time, daily) : ''}</span>
        <span className="text-slate-500">bar {idx + 1}/{full.length}</span>
        <button onClick={() => setReplay(null)} className="ml-auto p-1 rounded hover:bg-slate-800 text-slate-400" aria-label="Exit replay" title="Exit replay"><X size={14} /></button>
      </div>

      {phase === 'select' ? (
        <div className="px-3 py-2.5 flex flex-wrap items-center gap-3">
          <span className="text-slate-400">Start from</span>
          <input type="range" min={minStart} max={full.length - 2} value={idx} onChange={(e) => setReplay((r) => ({ ...r, idx: Number(e.target.value) }))}
            className="flex-1 min-w-[160px] accent-sky-500" aria-label="Replay start bar" />
          <button onClick={() => { setAcc(freshAccount()); setReplay((r) => ({ ...r, phase: 'play' })); setPlaying(true); }}
            className="px-3 py-1.5 rounded bg-sky-600 hover:bg-sky-500 text-white font-semibold flex items-center gap-1"><Play size={12} /> Start replay</button>
          <p className="w-full text-[10px] text-slate-500">Drag to pick the starting candle: everything after it is hidden. Practice trades use a separate ₹10 lakh account and never touch your paper portfolio.</p>
        </div>
      ) : (
        <div className="px-3 py-2 space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <button onClick={() => setPlaying((p) => !p)} disabled={atEnd} className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-white disabled:opacity-40" title="Play / pause (Shift+Space)" aria-label={playing ? 'Pause' : 'Play'}>
              {playing ? <Pause size={13} /> : <Play size={13} />}
            </button>
            <button onClick={step} disabled={atEnd || playing} className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-white disabled:opacity-40" title="Next bar (Shift+→)" aria-label="Next bar"><SkipForward size={13} /></button>
            <select value={speed} onChange={(e) => setSpeed(Number(e.target.value))} className="bg-dark-950 border border-slate-700 rounded px-1.5 py-1 text-white" aria-label="Speed">
              {SPEEDS.map((s) => <option key={s} value={s}>{s} bar/s</option>)}
            </select>
            <span className="mx-1 h-5 w-px bg-slate-700" />
            <select value={product} onChange={(e) => setProduct(e.target.value)} disabled={acc.qty !== 0 || daily} className="bg-dark-950 border border-slate-700 rounded px-1.5 py-1 text-white disabled:opacity-60" aria-label="Product"
              title={daily ? 'Daily candles: delivery only' : acc.qty !== 0 ? 'Close the position to switch' : ''}>
              <option value="MIS">Intraday (MIS)</option>
              <option value="CNC">Delivery (CNC)</option>
            </select>
            <input type="number" min="1" step="1" value={qty} onChange={(e) => setQty(Math.max(1, parseInt(e.target.value || '1', 10)))} className="w-20 bg-dark-950 border border-slate-700 rounded px-1.5 py-1 text-white font-mono" aria-label="Quantity" />
            <button disabled={busy || atEnd} onClick={() => fill('BUY', qty)} className="px-3 py-1 rounded bg-trade-green hover:bg-emerald-500 text-white font-bold disabled:opacity-40">BUY @ {price.toFixed(2)}</button>
            <button disabled={busy || atEnd} onClick={() => fill('SELL', qty)} className="px-3 py-1 rounded bg-trade-red hover:bg-rose-500 text-white font-bold disabled:opacity-40">SELL @ {price.toFixed(2)}</button>
            {acc.qty !== 0 && <button disabled={busy} onClick={() => fill(acc.qty > 0 ? 'SELL' : 'BUY', Math.abs(acc.qty))} className="px-2 py-1 rounded border border-slate-600 text-slate-200 hover:bg-slate-800">Close</button>}
            {busy && <Loader2 size={12} className="animate-spin text-slate-400" />}
          </div>
          <div className="flex flex-wrap gap-x-4 gap-y-1 font-mono text-[11px]">
            <span className="text-slate-400">Position <b className={acc.qty > 0 ? 'text-emerald-400' : acc.qty < 0 ? 'text-rose-400' : 'text-slate-200'}>{acc.qty > 0 ? `+${acc.qty}` : acc.qty}</b>{acc.qty !== 0 && ` @ ${acc.avg.toFixed(2)}`}</span>
            <span className="text-slate-400">Unrealised <b className={unreal >= 0 ? 'text-emerald-400' : 'text-rose-400'}>{inr(unreal)}</b></span>
            <span className="text-slate-400">Realised (net) <b className={acc.realized >= 0 ? 'text-emerald-400' : 'text-rose-400'}>{inr(acc.realized)}</b></span>
            <span className="text-slate-400">Charges <b className="text-slate-200">{inr(acc.charges)}</b></span>
            <span className="text-slate-400">Equity <b className={net >= 0 ? 'text-emerald-400' : 'text-rose-400'}>{inr(equity)} ({((net / REPLAY_CAPITAL) * 100).toFixed(2)}%)</b></span>
            <span className="text-slate-400">Win rate <b className="text-slate-200">{closed ? `${Math.round((acc.wins / closed) * 100)}% of ${closed}` : '—'}</b></span>
            <span className="text-slate-400">Max DD <b className="text-rose-300">{(acc.maxDD * 100).toFixed(2)}%</b></span>
          </div>
          {acc.trades.length > 0 && (
            <div className="max-h-16 overflow-y-auto text-[10px] font-mono text-slate-400 space-y-0.5">
              {acc.trades.slice(0, 20).map((t, i) => (
                <div key={i}>
                  <span className={t.side === 'BUY' ? 'text-emerald-400' : 'text-rose-400'}>{t.side}</span> {t.qty} @ {t.price.toFixed(2)} · {fmtTime(t.time, daily)} · charges {inr(t.charges)}
                  {t.pnl !== null && <span className={t.pnl >= 0 ? 'text-emerald-400' : 'text-rose-400'}> · P&L {inr(t.pnl)}</span>}
                  {t.reason && <span className="text-amber-300"> · {t.reason}</span>}
                </div>
              ))}
            </div>
          )}
          {(msg || atEnd) && <div className="text-[11px] text-amber-300">{atEnd ? 'End of loaded history. ' : ''}{msg}</div>}
        </div>
      )}
    </div>
  );
}
