import React, { useEffect, useState } from 'react';
import { X, BookOpen, Star, Save, Trash2, Loader2 } from 'lucide-react';
import { apiFetch } from '../../api';

const SETUPS = ['Breakout', 'Pullback', 'Reversal', 'Trend follow', 'Range trade', 'Gap play', 'News / Event', 'Scalp'];
const EMOTIONS = ['Calm', 'Confident', 'FOMO', 'Fear', 'Greed', 'Revenge', 'Bored', 'Anxious'];

const EMPTY = {
  setup: '', thesis: '', emotion: '', rating: 0, followed_plan: null,
  mistakes: '', lessons: '', tags: '', notes: ''
};

function Chip({ active, onClick, children, tone = 'blue' }) {
  const tones = {
    blue: active ? 'bg-blue-600 border-blue-500 text-white' : 'border-slate-700 text-slate-300 hover:border-blue-500/60',
    amber: active ? 'bg-amber-600 border-amber-500 text-white' : 'border-slate-700 text-slate-300 hover:border-amber-500/60'
  };
  return (
    <button type="button" onClick={onClick} className={`px-2.5 py-1 rounded-full border text-[11px] transition-colors ${tones[tone]}`}>
      {children}
    </button>
  );
}

function Field({ label, children, hint }) {
  return (
    <label className="block">
      <span className="text-[11px] font-semibold text-slate-300 uppercase tracking-wide">{label}</span>
      {hint && <span className="text-[10px] text-slate-500 ml-1.5">{hint}</span>}
      <div className="mt-1">{children}</div>
    </label>
  );
}

const inputCls = 'w-full bg-dark-950 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white placeholder-slate-600 focus:outline-none focus:border-blue-500';

export default function TradeJournalModal({ trade, onClose, onSaved }) {
  const [form, setForm] = useState(() => ({ ...EMPTY, ...(trade?.journal || {}) }));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  if (!trade) return null;
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));
  const pnl = trade.realized_pnl || 0;

  const save = async () => {
    setSaving(true);
    setError('');
    try {
      const payload = {};
      Object.keys(EMPTY).forEach((k) => { payload[k] = form[k] ?? EMPTY[k]; });
      const res = await apiFetch(`/api/journal/${trade.id}`, { method: 'PUT', body: payload });
      onSaved?.(trade.id, res.journal);
      onClose();
    } catch (e) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  };

  const remove = async () => {
    if (!window.confirm('Delete this journal entry?')) return;
    try {
      await apiFetch(`/api/journal/${trade.id}`, { method: 'DELETE' });
      onSaved?.(trade.id, null);
      onClose();
    } catch (e) {
      setError(e.message);
    }
  };

  return (
    <div className="fixed inset-0 z-[60] bg-black/75 backdrop-blur-sm flex items-center justify-center p-3" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div role="dialog" aria-label="Trade journal" className="bg-dark-900 border border-slate-700 rounded-2xl w-full max-w-2xl max-h-[92vh] flex flex-col shadow-2xl select-text">
        {/* Header */}
        <div className="px-5 py-3.5 border-b border-slate-800 flex items-center gap-3">
          <div className="w-8 h-8 rounded-lg bg-amber-500/15 text-amber-400 flex items-center justify-center"><BookOpen size={16} /></div>
          <div className="flex-1 min-w-0">
            <div className="text-sm font-bold text-white">Trade journal · {trade.symbol}</div>
            <div className="text-[11px] font-mono text-slate-400">
              <span className={trade.order_type === 'BUY' ? 'text-emerald-400' : 'text-rose-400'}>{trade.order_type}</span>
              {' '}{trade.quantity} @ ₹{Number(trade.price).toFixed(2)} · {new Date(trade.timestamp).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}
              {pnl !== 0 && <span className={`ml-2 font-bold ${pnl > 0 ? 'text-emerald-400' : 'text-rose-400'}`}>{pnl > 0 ? '+' : ''}₹{pnl.toFixed(2)}</span>}
            </div>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-md text-slate-400 hover:text-white hover:bg-slate-800" aria-label="Close"><X size={16} /></button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          <Field label="Setup">
            <div className="flex flex-wrap gap-1.5 mb-2">
              {SETUPS.map((s) => <Chip key={s} active={form.setup === s} onClick={() => set('setup', form.setup === s ? '' : s)}>{s}</Chip>)}
            </div>
            <input className={inputCls} value={form.setup} onChange={(e) => set('setup', e.target.value)} placeholder="Or type your own setup name" maxLength={200} />
          </Field>

          <Field label="Why did you take this trade?" hint="your thesis / entry reason">
            <textarea className={`${inputCls} min-h-[70px]`} value={form.thesis} onChange={(e) => set('thesis', e.target.value)} placeholder="e.g. Broke above 2-week range high on 2x volume, RSI 62, above VWAP" />
          </Field>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <Field label="Emotion at entry">
              <div className="flex flex-wrap gap-1.5">
                {EMOTIONS.map((e) => <Chip key={e} tone="amber" active={form.emotion === e} onClick={() => set('emotion', form.emotion === e ? '' : e)}>{e}</Chip>)}
              </div>
            </Field>
            <div className="space-y-3">
              <Field label="Execution rating">
                <div className="flex gap-1">
                  {[1, 2, 3, 4, 5].map((n) => (
                    <button key={n} type="button" onClick={() => set('rating', form.rating === n ? 0 : n)} aria-label={`${n} stars`}>
                      <Star size={20} className={n <= form.rating ? 'fill-amber-400 text-amber-400' : 'text-slate-600'} />
                    </button>
                  ))}
                </div>
              </Field>
              <Field label="Did you follow your plan?">
                <div className="flex gap-1.5">
                  <Chip active={form.followed_plan === true} onClick={() => set('followed_plan', form.followed_plan === true ? null : true)}>Yes</Chip>
                  <Chip tone="amber" active={form.followed_plan === false} onClick={() => set('followed_plan', form.followed_plan === false ? null : false)}>No</Chip>
                </div>
              </Field>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <Field label="Mistakes">
              <textarea className={`${inputCls} min-h-[60px]`} value={form.mistakes} onChange={(e) => set('mistakes', e.target.value)} placeholder="Entered early, moved stop…" />
            </Field>
            <Field label="Lessons">
              <textarea className={`${inputCls} min-h-[60px]`} value={form.lessons} onChange={(e) => set('lessons', e.target.value)} placeholder="Wait for candle close above level" />
            </Field>
          </div>

          <Field label="Tags" hint="comma separated">
            <input className={inputCls} value={form.tags} onChange={(e) => set('tags', e.target.value)} placeholder="earnings, banknifty, morning" maxLength={200} />
          </Field>
          <Field label="Notes">
            <textarea className={`${inputCls} min-h-[60px]`} value={form.notes} onChange={(e) => set('notes', e.target.value)} />
          </Field>
          {error && <div className="text-xs text-rose-300 bg-rose-950/40 border border-rose-800/60 rounded-lg px-3 py-2">{error}</div>}
        </div>

        {/* Footer */}
        <div className="px-5 py-3 border-t border-slate-800 flex items-center gap-2">
          {trade.journal && (
            <button onClick={remove} className="flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs text-rose-300 hover:bg-rose-950/50">
              <Trash2 size={13} /> Delete
            </button>
          )}
          <div className="flex-1" />
          <button onClick={onClose} className="px-3 py-1.5 rounded-lg text-xs text-slate-300 hover:bg-slate-800">Cancel</button>
          <button onClick={save} disabled={saving} className="flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-xs font-semibold bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-60">
            {saving ? <Loader2 size={13} className="animate-spin" /> : <Save size={13} />} Save entry
          </button>
        </div>
      </div>
    </div>
  );
}
