import React, { useEffect, useRef, useState } from 'react';
import { Loader2, WifiOff, CheckCircle2 } from 'lucide-react';
import { API_BASE_URL } from '../config';

// The backend runs on a free tier that sleeps when idle; the first request can take ~30-60s.
// This banner explains the wait instead of leaving users staring at empty panels,
// and calls onReady() once the server answers so the app can refetch data.
export default function ServerStatusBanner({ onReady }) {
  const [state, setState] = useState('checking'); // checking | waking | offline | ready | hidden
  const onReadyRef = useRef(onReady);
  onReadyRef.current = onReady;

  useEffect(() => {
    let cancelled = false;
    let slowTimer;
    let retryTimer;
    let wasSlow = false;
    let failures = 0;

    const ping = async () => {
      const controller = new AbortController();
      const abortTimer = setTimeout(() => controller.abort(), 70000);
      try {
        const res = await fetch(`${API_BASE_URL}/api/health`, { signal: controller.signal, cache: 'no-store' });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        if (cancelled) return;
        clearTimeout(slowTimer);
        if (wasSlow) {
          setState('ready');
          onReadyRef.current?.();
          setTimeout(() => !cancelled && setState('hidden'), 2500);
        } else {
          setState('hidden');
        }
      } catch {
        if (cancelled) return;
        failures += 1;
        wasSlow = true;
        setState(failures >= 2 ? 'offline' : 'waking');
        retryTimer = setTimeout(ping, 5000);
      } finally {
        clearTimeout(abortTimer);
      }
    };

    slowTimer = setTimeout(() => {
      if (!cancelled) {
        wasSlow = true;
        setState('waking');
      }
    }, 3500);
    ping();

    return () => {
      cancelled = true;
      clearTimeout(slowTimer);
      clearTimeout(retryTimer);
    };
  }, []);

  if (state === 'checking' || state === 'hidden') return null;

  const styles = {
    waking: 'bg-amber-500/10 border-amber-500/30 text-amber-200',
    offline: 'bg-rose-500/10 border-rose-500/30 text-rose-200',
    ready: 'bg-emerald-500/10 border-emerald-500/30 text-emerald-200'
  }[state];

  return (
    <div role="status" className={`shrink-0 border-b ${styles} px-4 py-1.5 text-xs flex items-center justify-center gap-2`}>
      {state === 'waking' && (
        <>
          <Loader2 size={13} className="animate-spin" />
          <span>Waking up the market server — this can take up to a minute on first load. Live data will appear automatically.</span>
        </>
      )}
      {state === 'offline' && (
        <>
          <WifiOff size={13} />
          <span>Can't reach the market server yet. Retrying every few seconds…</span>
        </>
      )}
      {state === 'ready' && (
        <>
          <CheckCircle2 size={13} />
          <span>Connected. Loading live data…</span>
        </>
      )}
    </div>
  );
}
