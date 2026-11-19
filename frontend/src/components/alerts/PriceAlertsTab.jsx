import React, { useCallback, useEffect, useState } from 'react';
import { Loader2, Pause, Play, Trash2, Plus } from 'lucide-react';
import { apiFetch } from '../../api';

const LABELS = {
  crossing_up: 'Crosses above',
  crossing_down: 'Crosses below',
  above: 'Is at or above',
  below: 'Is at or below',
  change_up: 'Day change ≥ +%',
  change_down: 'Day change ≤ −%',
};

/** Simple price alerts: create, pause/resume, delete. Checked on the server every few seconds in market hours. */
export default function PriceAlertsTab({ symbol, ltp }) {
  const [alerts, setAlerts] = useState(null);
  const suggest = (p) => (p ? String(Math.round(p * 1.01 * 20) / 20) : '');   // 1% above, on the 0.05 tick
  const [form, setForm] = useState({ symbol: symbol || '', condition: 'crossing_up', value: '', note: '', repeat: false });
  const [touched, setTouched] = useState(false);
  // Prefill a level 1% above the live price once a real quote arrives (until the user edits the field)
  useEffect(() => { if (!touched && ltp) setForm((f) => (f.symbol === (symbol || '') ? { ...f, value: suggest(ltp) } : f)); }, [ltp, symbol, touched]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);

  const load = useCallback(async () => {
    try { setAlerts((await apiFetch('/api/price-alerts')).alerts); } catch (e) { setMsg({ err: true, text: e.message }); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const isPct = form.condition.startsWith('change');
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true); setMsg(null);
    try {
      const r = await apiFetch('/api/price-alerts', { method: 'POST', body: { ...form, value: Number(form.value) } });
      setMsg({ text: r.warning ? `${r.message}. ${r.warning}` : r.message });
      try { if ('Notification' in window && Notification.permission === 'default') Notification.requestPermission(); } catch { /* ignore */ }
      await load();
    } catch (e2) { setMsg({ err: true, text: e2.message }); } finally { setBusy(false); }
  };
  const act = async (fn) => { try { await fn(); await load(); } catch (e) { setMsg({ err: true, text: e.message }); } };

  return (
    <div className="space-y-4">
      <form onSubmit={submit} className="rounded-xl border border-slate-700 bg-dark-900/60 p-3 grid grid-cols-2 sm:grid-cols-[1fr_1.3fr_1fr_auto] gap-2 items-end">
        <label className="flex flex-col gap-1 text-[10px] text-slate-400">Symbol
          <input value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value.toUpperCase() })} required className="bg-dark-950 border border-slate-700 rounded px-2 py-1.5 text-xs text-white font-mono" />
        </label>
        <label className="flex flex-col gap-1 text-[10px] text-slate-400">Condition
          <select value={form.condition} onChange={(e) => setForm({ ...form, condition: e.target.value })} className="bg-dark-950 border border-slate-700 rounded px-2 py-1.5 text-xs text-white">
            {Object.entries(LABELS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-[10px] text-slate-400">{isPct ? 'Percent' : 'Price (₹)'}
          <input type="number" step="any" min="0" value={form.value} onChange={(e) => { setTouched(true); setForm({ ...form, value: e.target.value }); }} required className="bg-dark-950 border border-slate-700 rounded px-2 py-1.5 text-xs text-white font-mono" />
        </label>
        <button disabled={busy} className="h-[30px] px-3 rounded bg-amber-500/90 hover:bg-amber-400 text-black font-semibold text-xs flex items-center justify-center gap-1 disabled:opacity-60">
          {busy ? <Loader2 size={12} className="animate-spin" /> : <Plus size={12} />} Create
        </button>
        <input value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} placeholder="Note (optional), e.g. breakout above resistance" maxLength={140}
          className="col-span-2 sm:col-span-3 bg-dark-950 border border-slate-700 rounded px-2 py-1.5 text-xs text-white" />
        <label className={`flex items-center gap-1.5 text-[11px] ${form.condition.startsWith('crossing') ? 'text-slate-300' : 'text-slate-600'}`} title="Crossing alerts only">
          <input type="checkbox" disabled={!form.condition.startsWith('crossing')} checked={form.repeat} onChange={(e) => setForm({ ...form, repeat: e.target.checked })} /> Every time
        </label>
      </form>
      {msg && <div className={`text-[11px] rounded-lg p-2 border ${msg.err ? 'text-rose-300 border-rose-800/60 bg-rose-950/40' : 'text-emerald-300 border-emerald-800/60 bg-emerald-950/30'}`}>{msg.text}</div>}

      {!alerts && <div className="flex items-center gap-2 text-slate-400"><Loader2 size={14} className="animate-spin" /> Loading…</div>}
      {alerts && alerts.length === 0 && <div className="text-center py-6 text-slate-400">No price alerts yet.</div>}
      <div className="space-y-1.5">
        {(alerts || []).map((a) => (
          <div key={a.id} className={`rounded-lg border p-2.5 flex items-center gap-3 ${a.active ? 'border-slate-700 bg-dark-900/60' : 'border-slate-800 bg-dark-900/30 opacity-70'}`}>
            <span className={`w-2 h-2 rounded-full shrink-0 ${a.active ? 'bg-emerald-400 animate-pulse' : 'bg-slate-500'}`} />
            <div className="min-w-0 flex-1">
              <div className="text-slate-100 font-medium">{a.description}{a.repeat && <span className="ml-2 text-[10px] text-sky-300">every time</span>}</div>
              <div className="text-[10px] text-slate-500">
                {a.triggered_at ? `Fired ${a.trigger_count}× · last at ₹${a.triggered_price} on ${new Date(a.triggered_at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}` : a.active ? 'Waiting' : 'Paused'}
                {a.note ? ` · ${a.note}` : ''}
              </div>
            </div>
            <button title={a.active ? 'Pause' : 'Re-arm'} onClick={() => act(() => apiFetch(`/api/price-alerts/${a.id}?active=${!a.active}`, { method: 'PATCH' }))}
              className="p-1.5 rounded-md text-slate-300 hover:text-white hover:bg-slate-700">{a.active ? <Pause size={13} /> : <Play size={13} />}</button>
            <button title="Delete" onClick={() => act(() => apiFetch(`/api/price-alerts/${a.id}`, { method: 'DELETE' }))}
              className="p-1.5 rounded-md text-slate-400 hover:text-rose-300 hover:bg-rose-950/50"><Trash2 size={13} /></button>
          </div>
        ))}
      </div>
      <p className="text-[10px] text-slate-500 leading-relaxed">Checked on the server every ~3 seconds during market hours (09:15–15:30 IST) against the live price, so they fire even with this tab closed. Crossing alerts need the price to move through the level after you create them.</p>
    </div>
  );
}
