import React, { useEffect, useState } from 'react';
import { Wallet, X, Loader2, CheckCircle, AlertCircle } from 'lucide-react';
import { apiFetch } from '../api';

const PRESETS = [100000, 500000, 1000000, 2500000, 5000000];
const fmt = (n) => `₹${Number(n || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`;

/**
 * Top up virtual (paper) cash. Trades, positions, orders and journal entries are never touched;
 * the deposit is also added to account capital so it is never counted as profit.
 */
export default function AddFundsModal({ isOpen, onClose, cashBalance, onAdded }) {
  const [amount, setAmount] = useState(500000);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [done, setDone] = useState('');
  const [ledger, setLedger] = useState(null);

  useEffect(() => {
    if (!isOpen) return;
    setError('');
    setDone('');
    apiFetch('/api/portfolio/ledger').then(setLedger).catch(() => setLedger(null));
    const onKey = (e) => { if (e.key === 'Escape') onClose?.(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const submit = async (e) => {
    e?.preventDefault();
    setError('');
    setDone('');
    const value = Number(amount);
    if (!Number.isFinite(value) || value < 1000) {
      setError('Enter at least ₹1,000.');
      return;
    }
    setLoading(true);
    try {
      const res = await apiFetch('/api/portfolio/add-funds', { method: 'POST', body: { amount: value } });
      setDone(res.message || `Added ${fmt(value)}`);
      onAdded?.(res);
      apiFetch('/api/portfolio/ledger').then(setLedger).catch(() => {});
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const deposits = (ledger?.entries || []).filter((r) => r.kind === 'DEPOSIT').slice(0, 5);

  return (
    <div className="fixed inset-0 z-[60] bg-black/60 backdrop-blur-sm flex items-center justify-center p-4" onMouseDown={onClose}>
      <div
        role="dialog"
        aria-label="Add paper cash"
        onMouseDown={(e) => e.stopPropagation()}
        className="w-full max-w-md bg-dark-800 border border-slate-700 rounded-2xl shadow-2xl overflow-hidden"
      >
        <div className="px-5 py-4 border-b border-slate-800 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-emerald-600/20 border border-emerald-500/40 flex items-center justify-center text-emerald-300">
              <Wallet size={16} />
            </div>
            <div>
              <div className="text-sm font-bold text-white">Add paper cash</div>
              <div className="text-[11px] text-slate-400">Current cash {fmt(cashBalance)}</div>
            </div>
          </div>
          <button onClick={onClose} className="p-1 rounded text-slate-400 hover:text-white hover:bg-slate-700" aria-label="Close">
            <X size={16} />
          </button>
        </div>

        <form onSubmit={submit} className="p-5 space-y-4">
          <div className="grid grid-cols-5 gap-1.5">
            {PRESETS.map((p) => (
              <button
                key={p}
                type="button"
                onClick={() => setAmount(p)}
                className={`py-1.5 rounded-lg text-[11px] font-mono font-semibold border transition-colors ${
                  Number(amount) === p
                    ? 'bg-emerald-600/25 border-emerald-500 text-emerald-200'
                    : 'bg-dark-900 border-slate-700 text-slate-300 hover:border-slate-500'
                }`}
              >
                {p >= 100000 ? `${p / 100000}L` : fmt(p)}
              </button>
            ))}
          </div>

          <label className="block">
            <span className="text-[11px] uppercase tracking-wider text-slate-400 font-semibold">Amount (₹)</span>
            <input
              type="number"
              min={1000}
              max={10000000}
              step={1000}
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              className="mt-1 w-full bg-dark-900 border border-slate-700 rounded-lg px-3 py-2 text-sm font-mono text-white focus:outline-none focus:border-emerald-500"
            />
            <span className="text-[10px] text-slate-500">₹1,000 to ₹1 crore per top-up. New cash after top-up: {fmt((cashBalance || 0) + (Number(amount) || 0))}</span>
          </label>

          <p className="text-[11px] text-slate-400 leading-relaxed bg-dark-900/70 border border-slate-800 rounded-lg p-2.5">
            Your trades, open positions, orders and journal stay exactly as they are. The top-up is added to your
            account capital as well, so it is never shown as profit.
          </p>

          {error && (
            <div className="flex items-start gap-2 text-xs text-rose-300 bg-rose-950/40 border border-rose-800/60 rounded-lg p-2.5">
              <AlertCircle size={14} className="shrink-0 mt-0.5" /> {error}
            </div>
          )}
          {done && (
            <div className="flex items-start gap-2 text-xs text-emerald-300 bg-emerald-950/40 border border-emerald-800/60 rounded-lg p-2.5">
              <CheckCircle size={14} className="shrink-0 mt-0.5" /> {done}
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full py-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-60 text-white text-sm font-bold flex items-center justify-center gap-2"
          >
            {loading ? <Loader2 size={15} className="animate-spin" /> : <Wallet size={15} />}
            Add {fmt(amount)}
          </button>

          {ledger && (
            <div className="text-[11px] text-slate-400 border-t border-slate-800 pt-3">
              <div className="flex justify-between">
                <span>Account capital</span>
                <span className="font-mono text-slate-200">{fmt(ledger.capital)}</span>
              </div>
              <div className="flex justify-between">
                <span>Total top-ups</span>
                <span className="font-mono text-slate-200">{fmt(ledger.total_deposits)}</span>
              </div>
              {deposits.length > 0 && (
                <ul className="mt-2 space-y-0.5">
                  {deposits.map((d, i) => (
                    <li key={i} className="flex justify-between font-mono text-[10px] text-slate-500">
                      <span>{new Date(d.created_at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}</span>
                      <span className="text-emerald-400">+{fmt(d.amount)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </form>
      </div>
    </div>
  );
}
