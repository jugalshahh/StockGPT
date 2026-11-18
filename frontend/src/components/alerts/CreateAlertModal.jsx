import React, { useState } from 'react';
import { Bell, X, Loader2, FlaskConical, CheckCircle, AlertCircle, Webhook, ShieldCheck } from 'lucide-react';
import { apiFetch } from '../../api';

const INTERVALS = ['1m', '5m', '15m', '30m', '1h', '1d'];
const ACTION_COLOR = { BUY: 'text-emerald-400', SELL: 'text-rose-400', SELL_SHORT: 'text-orange-400', BUY_TO_COVER: 'text-cyan-400' };

/**
 * Turns the strategy currently set up in Strategy Lab into a live alert.
 * `strategy` = { symbol, interval, mode, preset, entry_rule, exit_rule, short_entry_rule, short_exit_rule, code, settings, label }
 */
export default function CreateAlertModal({ strategy, onClose, onCreated, onShowOnChart }) {
  const [name, setName] = useState(`${strategy.label || 'Strategy'} · ${strategy.symbol}`);
  const [interval, setInterval] = useState(INTERVALS.includes(strategy.interval) ? strategy.interval : '15m');
  const [action, setAction] = useState('notify');
  const [quantity, setQuantity] = useState(10);
  const [product, setProduct] = useState('MIS');
  const [webhook, setWebhook] = useState('');
  const [secret, setSecret] = useState('');
  const [showWebhook, setShowWebhook] = useState(false);
  const [preview, setPreview] = useState(null);
  const [loading, setLoading] = useState('');
  const [error, setError] = useState('');
  const [created, setCreated] = useState(null);

  const body = () => ({
    name, symbol: strategy.symbol, interval, mode: strategy.mode, preset: strategy.preset,
    entry_rule: strategy.entry_rule || '', exit_rule: strategy.exit_rule || '',
    short_entry_rule: strategy.short_entry_rule || '', short_exit_rule: strategy.short_exit_rule || '',
    code: strategy.code || '', settings: strategy.settings || {}, action, quantity: Number(quantity) || 1,
    product_type: product, webhook_url: webhook.trim(), webhook_secret: secret,
  });

  const test = async () => {
    setLoading('test'); setError('');
    try {
      setPreview(await apiFetch('/api/alerts/preview', { method: 'POST', body: body(), timeoutMs: 90000 }));
    } catch (e) { setError(e.message); } finally { setLoading(''); }
  };

  const create = async () => {
    setLoading('create'); setError('');
    try {
      // Ask once for browser notifications so alerts can pop up even when the tab is in the background
      try { if ('Notification' in window && Notification.permission === 'default') await Notification.requestPermission(); } catch { /* ignore */ }
      const res = await apiFetch('/api/alerts', { method: 'POST', body: body(), timeoutMs: 90000 });
      setCreated(res.alert);
      setPreview(res.preview);
      onCreated?.(res.alert);
    } catch (e) { setError(e.message); } finally { setLoading(''); }
  };

  const sigs = preview?.signals || [];

  return (
    <div className="fixed inset-0 z-[70] bg-black/60 backdrop-blur-sm flex items-center justify-center p-4" onMouseDown={onClose}>
      <div role="dialog" aria-label="Create strategy alert" onMouseDown={(e) => e.stopPropagation()}
        className="w-full max-w-2xl max-h-[92vh] overflow-y-auto bg-dark-800 border border-slate-700 rounded-2xl shadow-2xl">
        <div className="px-5 py-4 border-b border-slate-800 flex items-center justify-between sticky top-0 bg-dark-800 z-10">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-amber-500/20 border border-amber-500/40 flex items-center justify-center text-amber-300"><Bell size={16} /></div>
            <div>
              <div className="text-sm font-bold text-white">Create strategy alert</div>
              <div className="text-[11px] text-slate-400">{strategy.symbol} · {strategy.label} · checked on every closed {interval} candle</div>
            </div>
          </div>
          <button onClick={onClose} className="p-1 rounded text-slate-400 hover:text-white hover:bg-slate-700" aria-label="Close"><X size={16} /></button>
        </div>

        <div className="p-5 space-y-4 text-xs">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="block">
              <span className="text-[10px] uppercase tracking-wider text-slate-400 font-semibold">Alert name</span>
              <input value={name} onChange={(e) => setName(e.target.value)} maxLength={80}
                className="mt-1 w-full bg-dark-900 border border-slate-700 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-amber-500" />
            </label>
            <label className="block">
              <span className="text-[10px] uppercase tracking-wider text-slate-400 font-semibold">Timeframe (candle close)</span>
              <select value={interval} onChange={(e) => { setInterval(e.target.value); setPreview(null); }}
                className="mt-1 w-full bg-dark-900 border border-slate-700 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-amber-500">
                {INTERVALS.map((i) => <option key={i} value={i}>{i}</option>)}
              </select>
            </label>
          </div>

          <div>
            <span className="text-[10px] uppercase tracking-wider text-slate-400 font-semibold">When the strategy signals</span>
            <div className="mt-1 grid grid-cols-2 gap-2">
              {[['notify', 'Notify me', 'In-app pop-up, sound & browser notification'],
                ['paper', 'Notify + paper trade', 'Also places the order on your paper terminal (long side, with this strategy\'s SL/target)']].map(([v, t, d]) => (
                <button key={v} type="button" onClick={() => setAction(v)}
                  className={`text-left p-2.5 rounded-lg border transition-colors ${action === v ? 'border-amber-500 bg-amber-500/10' : 'border-slate-700 bg-dark-900 hover:border-slate-500'}`}>
                  <div className="font-semibold text-white">{t}</div>
                  <div className="text-[10px] text-slate-400 mt-0.5">{d}</div>
                </button>
              ))}
            </div>
          </div>

          {action === 'paper' && (
            <div className="grid grid-cols-2 gap-3">
              <label className="block">
                <span className="text-[10px] uppercase tracking-wider text-slate-400 font-semibold">Quantity per trade</span>
                <input type="number" min={1} value={quantity} onChange={(e) => setQuantity(e.target.value)}
                  className="mt-1 w-full bg-dark-900 border border-slate-700 rounded-lg px-3 py-2 text-white font-mono focus:outline-none focus:border-amber-500" />
              </label>
              <label className="block">
                <span className="text-[10px] uppercase tracking-wider text-slate-400 font-semibold">Product</span>
                <select value={product} onChange={(e) => setProduct(e.target.value)}
                  className="mt-1 w-full bg-dark-900 border border-slate-700 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-amber-500">
                  <option value="MIS">MIS (intraday)</option>
                  <option value="CNC">CNC (delivery)</option>
                </select>
              </label>
            </div>
          )}

          <div>
            <button type="button" onClick={() => setShowWebhook((v) => !v)} className="flex items-center gap-1.5 text-[11px] text-slate-300 hover:text-white">
              <Webhook size={13} /> Webhook (optional) - send each alert as JSON to your own URL {showWebhook ? '▴' : '▾'}
            </button>
            {showWebhook && (
              <div className="mt-2 grid grid-cols-1 sm:grid-cols-3 gap-2">
                <input value={webhook} onChange={(e) => setWebhook(e.target.value)} placeholder="https://your-server.com/stockgpt-alert"
                  className="sm:col-span-2 bg-dark-900 border border-slate-700 rounded-lg px-3 py-2 text-white font-mono focus:outline-none focus:border-amber-500" />
                <input value={secret} onChange={(e) => setSecret(e.target.value)} placeholder="secret (optional)"
                  className="bg-dark-900 border border-slate-700 rounded-lg px-3 py-2 text-white font-mono focus:outline-none focus:border-amber-500" />
                <p className="sm:col-span-3 text-[10px] text-slate-500">
                  Payload: {'{'}alert, symbol, action (BUY/SELL/SELL_SHORT/BUY_TO_COVER), price, reason, interval, bar_time, strategy, quantity, secret{'}'}.
                  Like TradingView webhooks: connect it to your own broker bridge to go live. StockGPT itself never places real-money orders.
                </p>
              </div>
            )}
          </div>

          <div className="flex items-start gap-2 text-[11px] text-slate-400 bg-dark-900/70 border border-slate-800 rounded-lg p-2.5">
            <ShieldCheck size={14} className="text-emerald-400 shrink-0 mt-0.5" />
            <span>Uses the exact same engine as the backtester (verified trade-for-trade), evaluates only <b>closed</b> candles so
              signals never repaint, and never trades on old signals if the server was asleep.</span>
          </div>

          {error && <div className="flex items-start gap-2 text-rose-300 bg-rose-950/40 border border-rose-800/60 rounded-lg p-2.5"><AlertCircle size={14} className="shrink-0 mt-0.5" /> {error}</div>}
          {created && (
            <div className="flex items-start gap-2 text-emerald-300 bg-emerald-950/40 border border-emerald-800/60 rounded-lg p-2.5">
              <CheckCircle size={14} className="shrink-0 mt-0.5" />
              <span>Alert <b>{created.name}</b> is live. It armed on the last closed candle and will fire on the next signal. Manage it from the 🔔 bell in the top bar.</span>
            </div>
          )}

          <div className="flex flex-wrap gap-2">
            <button onClick={test} disabled={!!loading}
              className="flex items-center gap-1.5 px-3 py-2 rounded-lg bg-slate-700 hover:bg-slate-600 disabled:opacity-60 text-white font-semibold">
              {loading === 'test' ? <Loader2 size={13} className="animate-spin" /> : <FlaskConical size={13} />} Test on recent candles
            </button>
            {!created && (
              <button onClick={create} disabled={!!loading}
                className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-amber-500 hover:bg-amber-400 disabled:opacity-60 text-amber-950 font-bold">
                {loading === 'create' ? <Loader2 size={13} className="animate-spin" /> : <Bell size={13} />} Create alert
              </button>
            )}
            {preview && onShowOnChart && (
              <button onClick={() => onShowOnChart(preview)} className="px-3 py-2 rounded-lg border border-slate-600 hover:border-slate-400 text-slate-200">
                Show signals on chart
              </button>
            )}
          </div>

          {preview && (
            <div className="border border-slate-800 rounded-lg overflow-hidden">
              <div className="px-3 py-2 bg-dark-900/80 text-[11px] text-slate-300 flex flex-wrap gap-x-4 gap-y-1">
                <span>{preview.strategy}</span>
                <span>{preview.bars} closed {preview.interval} bars</span>
                <span>last closed: {preview.last_closed_bar}</span>
                <span>strategy now: <b className={preview.position > 0 ? 'text-emerald-400' : preview.position < 0 ? 'text-orange-400' : 'text-slate-300'}>
                  {preview.position > 0 ? 'LONG' : preview.position < 0 ? 'SHORT' : 'FLAT'}</b></span>
              </div>
              <div className="max-h-56 overflow-y-auto divide-y divide-slate-800/80">
                {sigs.length === 0 && <div className="px-3 py-3 text-slate-500">No signals on the recent candles.</div>}
                {[...sigs].reverse().slice(0, 25).map((s, i) => (
                  <div key={i} className="px-3 py-1.5 flex items-center gap-3 font-mono text-[11px]">
                    <span className="text-slate-500 w-36 shrink-0">{s.time_ist}</span>
                    <span className={`font-bold w-28 shrink-0 ${ACTION_COLOR[s.action] || ''}`}>{s.action.replace(/_/g, ' ')}</span>
                    <span className="text-slate-200 w-24 shrink-0">{s.price}</span>
                    <span className="text-slate-500 truncate">{s.reason}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
