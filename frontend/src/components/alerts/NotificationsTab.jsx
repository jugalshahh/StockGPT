import React, { useCallback, useEffect, useState } from 'react';
import { Loader2, Send, BellRing } from 'lucide-react';
import { apiFetch } from '../../api';

/** Where alerts are delivered: this browser (notifications + sound) and Telegram. */
export default function NotificationsTab() {
  const [tg, setTg] = useState(null);
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const [perm, setPerm] = useState(() => ('Notification' in window ? Notification.permission : 'unsupported'));

  const load = useCallback(async () => {
    try { setTg(await apiFetch('/api/notify/telegram')); } catch (e) { setMsg({ err: true, text: e.message }); }
  }, []);
  useEffect(() => { load(); }, [load]);
  // While waiting for the user to press Start in Telegram, check every few seconds
  useEffect(() => {
    if (!tg || tg.linked || !tg.pending) return undefined;
    const id = setInterval(load, 4000);
    return () => clearInterval(id);
  }, [tg, load]);

  const run = async (fn) => {
    setBusy(true); setMsg(null);
    try { await fn(); } catch (e) { setMsg({ err: true, text: e.message }); } finally { setBusy(false); }
  };
  const connect = () => run(async () => {
    const r = await apiFetch('/api/notify/telegram/link', { method: 'POST' });
    window.open(r.url, '_blank', 'noopener');
    setTg((t) => ({ ...t, pending: true }));
    setMsg({ text: `Telegram opened. Press Start in the chat with @${r.bot} (the link works for ${r.expires_in_minutes} minutes).` });
  });

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-slate-700 bg-dark-900/60 p-3">
        <div className="flex items-center gap-2 text-slate-100 font-semibold"><BellRing size={14} className="text-amber-300" /> This browser</div>
        <p className="mt-1 text-[11px] text-slate-400">Pop-up notifications and a sound while StockGPT is open in any tab.</p>
        <div className="mt-2 flex items-center gap-2">
          {perm === 'granted' && <span className="text-[11px] text-emerald-300">Enabled</span>}
          {perm === 'denied' && <span className="text-[11px] text-amber-300">Blocked: allow notifications for this site in the browser's address-bar settings.</span>}
          {perm === 'unsupported' && <span className="text-[11px] text-slate-500">Not supported in this browser.</span>}
          {perm === 'default' && (
            <button onClick={async () => setPerm(await Notification.requestPermission())} className="px-3 py-1.5 rounded bg-slate-700 hover:bg-slate-600 text-white text-xs">Enable browser notifications</button>
          )}
        </div>
      </div>

      <div className="rounded-xl border border-slate-700 bg-dark-900/60 p-3">
        <div className="flex items-center gap-2 text-slate-100 font-semibold"><Send size={14} className="text-sky-400" /> Telegram</div>
        <p className="mt-1 text-[11px] text-slate-400">Price alerts, strategy signals and order fills on your phone, even when StockGPT is closed.</p>
        {!tg && <div className="mt-2 flex items-center gap-2 text-slate-400"><Loader2 size={13} className="animate-spin" /> Checking…</div>}
        {tg && !tg.enabled && (
          <p className="mt-2 text-[11px] text-amber-300 leading-relaxed">
            Not set up on this server yet. The site owner creates a bot with @BotFather in Telegram and sets the
            <span className="font-mono"> TELEGRAM_BOT_TOKEN</span> environment variable, then restarts the server.
          </p>
        )}
        {tg?.enabled && !tg.linked && (
          <button disabled={busy} onClick={connect} className="mt-2 px-3 py-1.5 rounded bg-sky-600 hover:bg-sky-500 text-white text-xs font-semibold flex items-center gap-1.5 disabled:opacity-60">
            {busy ? <Loader2 size={12} className="animate-spin" /> : <Send size={12} />} Connect Telegram
          </button>
        )}
        {tg?.linked && (
          <div className="mt-2 space-y-2">
            <div className="text-[11px] text-emerald-300">Connected{tg.tg_username ? ` as @${tg.tg_username}` : ''}{tg.bot ? ` via @${tg.bot}` : ''}.</div>
            <label className="flex items-center gap-2 text-[11px] text-slate-300">
              <input type="checkbox" checked={tg.notify_orders} onChange={(e) => run(async () => { await apiFetch('/api/notify/telegram', { method: 'PATCH', body: { notify_orders: e.target.checked } }); await load(); })} />
              Also send order fills (limit, stop-loss, GTT, square-off)
            </label>
            <div className="flex gap-2">
              <button disabled={busy} onClick={() => run(async () => setMsg({ text: (await apiFetch('/api/notify/telegram/test', { method: 'POST' })).message }))} className="px-3 py-1.5 rounded bg-slate-700 hover:bg-slate-600 text-white text-xs">Send test</button>
              <button disabled={busy} onClick={() => run(async () => { await apiFetch('/api/notify/telegram', { method: 'DELETE' }); await load(); })} className="px-3 py-1.5 rounded border border-slate-600 text-slate-300 hover:text-rose-300 text-xs">Disconnect</button>
            </div>
          </div>
        )}
      </div>
      {msg && <div className={`text-[11px] rounded-lg p-2 border ${msg.err ? 'text-rose-300 border-rose-800/60 bg-rose-950/40' : 'text-emerald-300 border-emerald-800/60 bg-emerald-950/30'}`}>{msg.text}</div>}
    </div>
  );
}
