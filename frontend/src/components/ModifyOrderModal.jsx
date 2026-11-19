import React, { useState } from 'react';
import { X, Loader2, Pencil } from 'lucide-react';
import { apiFetch } from '../api';

/** Kite-style "Modify order": change quantity, limit price and trigger of an open order. */
export default function ModifyOrderModal({ order, onClose, onDone }) {
  const [qty, setQty] = useState(order.quantity);
  const [price, setPrice] = useState(order.price ?? '');
  const [trigger, setTrigger] = useState(order.trigger_price ?? '');
  const [slm, setSlm] = useState(!!order.sl_market);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const isSL = order.category === 'SL' && !order.triggered;
  const hasTrigger = isSL || order.variety === 'GTT';
  const hasPrice = order.category !== 'MARKET' && !(isSL && slm);

  const save = async (e) => {
    e.preventDefault();
    setBusy(true); setErr('');
    try {
      const body = { quantity: Number(qty) };
      if (hasPrice && price !== '') body.price = Number(price);
      if (hasTrigger && trigger !== '') body.trigger_price = Number(trigger);
      if (isSL) body.sl_market = slm;
      const res = await apiFetch(`/api/orders/${order.id}`, { method: 'PATCH', body });
      onDone?.(res.message);
      onClose();
    } catch (e2) { setErr(e2.message); } finally { setBusy(false); }
  };

  const input = 'w-full bg-dark-900 border border-slate-700 rounded-lg px-3 py-2 text-white font-mono text-sm focus:outline-none focus:border-blue-500';
  return (
    <div className="fixed inset-0 z-[70] bg-black/60 backdrop-blur-sm flex items-center justify-center p-4" onMouseDown={onClose}>
      <form onSubmit={save} onMouseDown={(e) => e.stopPropagation()} role="dialog" aria-label="Modify order"
        className="w-full max-w-sm bg-dark-800 border border-slate-700 rounded-xl shadow-2xl overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-800 flex items-center justify-between">
          <div className="flex items-center gap-2 text-sm font-bold text-white"><Pencil size={14} /> Modify {order.order_type} {order.symbol}</div>
          <button type="button" onClick={onClose} className="p-1 rounded text-slate-400 hover:text-white" aria-label="Close"><X size={16} /></button>
        </div>
        <div className="p-4 space-y-3 text-xs">
          <div className="text-[11px] text-slate-400">
            {order.variety !== 'REGULAR' && <span className="mr-2 px-1.5 rounded bg-slate-800 text-slate-200 font-mono">{order.variety}</span>}
            {isSL ? (slm ? 'SL-M' : 'SL') : order.category} · #{order.id}
          </div>
          <label className="block"><span className="text-slate-400">Quantity</span>
            <input type="number" min="1" value={qty} onChange={(e) => setQty(e.target.value)} className={input} /></label>
          {hasTrigger && (
            <label className="block"><span className="text-slate-400">Trigger price (₹)</span>
              <input type="number" step="0.05" value={trigger} onChange={(e) => setTrigger(e.target.value)} className={input} /></label>
          )}
          {isSL && (
            <label className="flex items-center gap-2 text-slate-300">
              <input type="checkbox" checked={slm} onChange={(e) => setSlm(e.target.checked)} /> Stop-market (SL-M): exit at market once triggered
            </label>
          )}
          {hasPrice && (
            <label className="block"><span className="text-slate-400">Limit price (₹)</span>
              <input type="number" step="0.05" value={price} onChange={(e) => setPrice(e.target.value)} className={input} /></label>
          )}
          {err && <div className="text-rose-300 bg-rose-950/40 border border-rose-800/60 rounded-lg p-2">{err}</div>}
          <button type="submit" disabled={busy} className="w-full py-2.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-60 text-white font-bold flex items-center justify-center gap-2">
            {busy && <Loader2 size={14} className="animate-spin" />} Modify order
          </button>
        </div>
      </form>
    </div>
  );
}
