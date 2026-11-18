import { useCallback, useEffect, useRef, useState } from 'react';
import { apiFetch } from '../api';

const POLL_MS = 10000;

function beep(up) {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const o = ctx.createOscillator();
    const g = ctx.createGain();
    o.type = 'sine';
    o.frequency.setValueAtTime(up ? 660 : 440, ctx.currentTime);
    o.frequency.linearRampToValueAtTime(up ? 990 : 300, ctx.currentTime + 0.25);
    g.gain.setValueAtTime(0.15, ctx.currentTime);
    g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.4);
    o.connect(g).connect(ctx.destination);
    o.start();
    o.stop(ctx.currentTime + 0.4);
  } catch { /* audio blocked */ }
}

/**
 * Polls the strategy-alert feed while a user is logged in. New events raise in-app toasts, a sound and a browser
 * notification, and trigger `onOrder` when an alert placed a paper order (so the portfolio refreshes).
 * Polling also keeps a sleeping free-tier server awake while the app is open.
 */
export default function useAlertFeed(user, onOrder) {
  const [events, setEvents] = useState([]);
  const [unread, setUnread] = useState(0);
  const [toasts, setToasts] = useState([]);
  const lastIdRef = useRef(0);
  const primedRef = useRef(false);
  const onOrderRef = useRef(onOrder);
  onOrderRef.current = onOrder;

  const dismiss = useCallback((id) => setToasts((t) => t.filter((x) => x.id !== id)), []);

  useEffect(() => {
    lastIdRef.current = 0;
    primedRef.current = false;
    setEvents([]);
    setUnread(0);
    if (!user?.token) return undefined;
    let stopped = false;
    const poll = async () => {
      try {
        const res = await apiFetch(`/api/alert-events?after_id=${lastIdRef.current}&limit=100`);
        if (stopped) return;
        setUnread(res.unread || 0);
        const fresh = res.events || [];
        if (fresh.length) {
          lastIdRef.current = Math.max(lastIdRef.current, ...fresh.map((e) => e.id));
          setEvents((prev) => [...fresh, ...prev].slice(0, 200));
          if (primedRef.current) {
            const live = fresh.filter((e) => !e.read);
            live.forEach((e) => {
              const up = e.action === 'BUY' || e.action === 'BUY_TO_COVER';
              beep(up);
              setToasts((t) => [...t, { id: e.id, ...e }].slice(-4));
              setTimeout(() => dismiss(e.id), 15000);
              try {
                if ('Notification' in window && Notification.permission === 'granted') {
                  new Notification(`${e.action.replace(/_/g, ' ')} ${e.symbol} @ ${e.price}`, { body: e.message, tag: `alert-${e.id}` });
                }
              } catch { /* ignore */ }
            });
            if (live.some((e) => e.order_id)) onOrderRef.current?.();
          }
        }
        primedRef.current = true;
      } catch { /* offline / waking: try again next tick */ }
    };
    poll();
    const id = setInterval(poll, POLL_MS);
    return () => { stopped = true; clearInterval(id); };
  }, [user?.token, dismiss]);

  const markRead = useCallback(async () => {
    try {
      await apiFetch('/api/alert-events/read', { method: 'POST' });
      setUnread(0);
      setEvents((ev) => ev.map((e) => ({ ...e, read: true })));
    } catch { /* ignore */ }
  }, []);

  return { events, unread, toasts, dismiss, markRead };
}
