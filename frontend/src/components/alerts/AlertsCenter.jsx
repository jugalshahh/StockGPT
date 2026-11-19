import React, { useCallback, useEffect, useState } from 'react';
import { Bell, X, Pause, Play, Trash2, LineChart, Loader2, AlertTriangle, Webhook } from 'lucide-react';
import { apiFetch } from '../../api';
import PriceAlertsTab from './PriceAlertsTab';
import NotificationsTab from './NotificationsTab';

const ACTION_STYLE = {
  BUY: 'text-emerald-300 bg-emerald-500/15 border-emerald-500/30',
  SELL: 'text-rose-300 bg-rose-500/15 border-rose-500/30',
  SELL_SHORT: 'text-orange-300 bg-orange-500/15 border-orange-500/30',
  BUY_TO_COVER: 'text-cyan-300 bg-cyan-500/15 border-cyan-500/30',
  CROSS_UP: 'text-emerald-300 bg-emerald-500/10 border-emerald-500/30',
  CROSS_DOWN: 'text-rose-300 bg-rose-500/10 border-rose-500/30',
};
const ACTION_LABEL = { CROSS_UP: 'PRICE ▲', CROSS_DOWN: 'PRICE ▼' };

function ago(iso) {
  if (!iso) return 'never';
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return `${Math.round(s)}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
}

/** Manage strategy alerts and read the alert log. */
export default function AlertsCenter({ onClose, events, onMarkRead, onShowOnChart, onOpenStrategyLab, initialTab = 'alerts', symbol, ltp }) {
  const [tab, setTab] = useState(initialTab);
  const [alerts, setAlerts] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    try { setAlerts((await apiFetch('/api/alerts')).alerts); } catch (e) { setError(e.message); }
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (tab === 'log') onMarkRead?.(); }, [tab, onMarkRead]);
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose?.(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const act = async (id, fn) => {
    setBusy(id); setError('');
    try { await fn(); await load(); } catch (e) { setError(e.message); } finally { setBusy(null); }
  };

  const showOnChart = async (a) => {
    setBusy(a.id); setError('');
    try {
      const prev = await apiFetch(`/api/alerts/${a.id}/signals`, { timeoutMs: 90000 });
      onShowOnChart?.(prev);
      onClose?.();
    } catch (e) { setError(e.message); } finally { setBusy(null); }
  };

  return (
    <div className="fixed inset-0 z-[65] bg-black/60 backdrop-blur-sm flex items-center justify-center p-4" onMouseDown={onClose}>
      <div role="dialog" aria-label="Strategy alerts" onMouseDown={(e) => e.stopPropagation()}
        className="w-full max-w-3xl h-[80vh] flex flex-col bg-dark-800 border border-slate-700 rounded-2xl shadow-2xl overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-800 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-amber-500/20 border border-amber-500/40 flex items-center justify-center text-amber-300"><Bell size={16} /></div>
            <div>
              <div className="text-sm font-bold text-white">Alerts</div>
              <div className="text-[11px] text-slate-400">Price alerts, strategy scripts that fire BUY / SELL on every closed candle, and where they reach you</div>
            </div>
          </div>
          <button onClick={onClose} className="p-1 rounded text-slate-400 hover:text-white hover:bg-slate-700" aria-label="Close"><X size={16} /></button>
        </div>

        <div className="px-5 pt-3 flex gap-2 border-b border-slate-800">
          {[['price', 'Price alerts'], ['alerts', `Strategy alerts${alerts ? ` (${alerts.length})` : ''}`], ['log', `Alert log${events?.length ? ` (${events.length})` : ''}`], ['notify', 'Notifications']].map(([k, l]) => (
            <button key={k} onClick={() => setTab(k)}
              className={`px-3 py-2 text-xs font-semibold border-b-2 -mb-px ${tab === k ? 'border-amber-400 text-white' : 'border-transparent text-slate-400 hover:text-slate-200'}`}>{l}</button>
          ))}
        </div>

        <div className="flex-1 overflow-y-auto p-4 text-xs">
          {error && <div className="mb-3 text-rose-300 bg-rose-950/40 border border-rose-800/60 rounded-lg p-2.5">{error}</div>}

          {tab === 'price' && <PriceAlertsTab symbol={symbol} ltp={ltp} />}
          {tab === 'notify' && <NotificationsTab />}
          {tab === 'alerts' && (
            <>
              {!alerts && <div className="flex items-center gap-2 text-slate-400"><Loader2 size={14} className="animate-spin" /> Loading…</div>}
              {alerts && alerts.length === 0 && (
                <div className="text-center py-10 text-slate-400">
                  <Bell size={28} className="mx-auto mb-3 text-slate-600" />
                  <p className="mb-1 text-slate-200 font-semibold">No alerts yet</p>
                  <p className="mb-4">Build a strategy in Strategy Lab (preset, your own rules or a Python script), backtest it, then press <b>Create alert</b>.</p>
                  {onOpenStrategyLab && <button onClick={onOpenStrategyLab} className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-semibold">Open Strategy Lab</button>}
                </div>
              )}
              <div className="space-y-2">
                {(alerts || []).map((a) => (
                  <div key={a.id} className={`rounded-xl border p-3 ${a.active ? 'border-slate-700 bg-dark-900/60' : 'border-slate-800 bg-dark-900/30 opacity-70'}`}>
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className={`w-2 h-2 rounded-full ${a.active ? (a.last_error ? 'bg-amber-400' : 'bg-emerald-400 animate-pulse') : 'bg-slate-500'}`} />
                          <span className="font-bold text-white truncate">{a.name}</span>
                          <span className="font-mono text-[10px] text-slate-300 bg-slate-800 px-1.5 rounded">{a.symbol} · {a.interval}</span>
                          <span className={`text-[10px] px-1.5 rounded border ${a.action === 'paper' ? 'text-amber-300 border-amber-500/40' : 'text-slate-300 border-slate-600'}`}>
                            {a.action === 'paper' ? `Paper trade ×${a.quantity} ${a.product_type}` : 'Notify'}
                          </span>
                          {a.webhook && <span className="text-[10px] text-violet-300 flex items-center gap-0.5"><Webhook size={10} /> webhook</span>}
                        </div>
                        <div className="mt-1 text-[11px] text-slate-400 font-mono truncate">
                          {a.mode === 'preset' ? `Preset ${a.preset}` : a.mode === 'python' ? 'Python script' : `entry: ${a.entry_rule}`}
                          {a.settings?.stop_loss_pct ? ` · SL ${a.settings.stop_loss_pct}%` : ''}
                          {a.settings?.take_profit_pct ? ` · TP ${a.settings.take_profit_pct}%` : ''}
                          {a.settings?.direction && a.settings.direction !== 'long' ? ` · ${a.settings.direction}` : ''}
                        </div>
                        <div className="mt-1 text-[10px] text-slate-500">
                          Strategy now <b className={a.position > 0 ? 'text-emerald-400' : a.position < 0 ? 'text-orange-400' : 'text-slate-300'}>
                            {a.position > 0 ? 'LONG' : a.position < 0 ? 'SHORT' : 'FLAT'}</b> · fired {a.trigger_count}× · checked {ago(a.last_checked_at)}
                        </div>
                        {a.last_error && <div className="mt-1 text-[10px] text-amber-300 flex items-start gap-1"><AlertTriangle size={11} className="shrink-0 mt-0.5" />{a.last_error}</div>}
                      </div>
                      <div className="flex items-center gap-1 shrink-0">
                        {busy === a.id && <Loader2 size={14} className="animate-spin text-slate-400" />}
                        <button title="Show signals on chart" onClick={() => showOnChart(a)} className="p-1.5 rounded-md text-slate-300 hover:text-white hover:bg-slate-700"><LineChart size={14} /></button>
                        <button title={a.active ? 'Pause' : 'Resume'} onClick={() => act(a.id, () => apiFetch(`/api/alerts/${a.id}`, { method: 'PATCH', body: { active: !a.active } }))}
                          className="p-1.5 rounded-md text-slate-300 hover:text-white hover:bg-slate-700">{a.active ? <Pause size={14} /> : <Play size={14} />}</button>
                        <button title="Delete" onClick={() => window.confirm(`Delete alert "${a.name}" and its log?`) && act(a.id, () => apiFetch(`/api/alerts/${a.id}`, { method: 'DELETE' }))}
                          className="p-1.5 rounded-md text-slate-400 hover:text-rose-300 hover:bg-rose-950/50"><Trash2 size={14} /></button>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
              {alerts && alerts.length > 0 && (
                <p className="mt-4 text-[10px] text-slate-500 leading-relaxed">
                  Alerts run on the server. Intraday alerts are checked during market hours (09:15-15:30 IST, plus the final bar);
                  daily alerts after 15:35 IST. On Render's free plan the server sleeps after ~15 minutes without visitors - keep
                  StockGPT open, or point a free uptime monitor (e.g. UptimeRobot or cron-job.org) at <span className="font-mono">/api/health</span> every 10 minutes
                  for 24/7 alerts.
                </p>
              )}
            </>
          )}

          {tab === 'log' && (
            <div className="space-y-1.5">
              {(!events || events.length === 0) && <div className="text-center py-10 text-slate-400">No alerts have fired yet.</div>}
              {(events || []).map((e) => (
                <div key={e.id} className="rounded-lg border border-slate-800 bg-dark-900/60 p-2.5">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded border ${ACTION_STYLE[e.action] || ''}`}>{ACTION_LABEL[e.action] || e.action.replace(/_/g, ' ')}</span>
                    <span className="font-mono font-bold text-white">{e.symbol}</span>
                    <span className="font-mono text-slate-200">@ {e.price}</span>
                    {e.price_alert_id && <span className="text-[10px] text-slate-500">price alert</span>}
                    <span className="text-[10px] text-slate-500 ml-auto">{new Date(e.created_at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}</span>
                  </div>
                  <div className="mt-1 text-[11px] text-slate-300">{e.message}</div>
                  {(e.order_status || e.webhook_status) && (
                    <div className="mt-1 text-[10px] font-mono text-slate-500">
                      {e.order_status && <span className={e.order_status.startsWith('placed') ? 'text-emerald-400' : 'text-amber-300'}>Paper: {e.order_status}</span>}
                      {e.webhook_status && <span className="ml-3 text-violet-300">Webhook: {e.webhook_status}</span>}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
