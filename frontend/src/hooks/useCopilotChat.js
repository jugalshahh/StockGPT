import { useState, useRef, useCallback, useEffect } from 'react';
import { API_BASE_URL } from '../config';
import { getToken } from '../api';

const REQUEST_TIMEOUT_MS = 90000; // Render free tier can need ~45s to wake + model time
const SLOW_HINT_MS = 9000;
const HISTORY_TURNS = 8;

const nowLabel = () =>
  new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' });

let idCounter = 0;
const nextId = () => `${Date.now()}-${++idCounter}`;

const storageKey = (symbol) => `stockgpt_copilot_chat_${symbol}`;

function loadSaved(symbol) {
  try {
    const raw = sessionStorage.getItem(storageKey(symbol));
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) && parsed.length ? parsed : null;
  } catch {
    return null;
  }
}

function welcomeMessage(symbol, timeframe) {
  return {
    id: 'welcome',
    sender: 'ai',
    text: `**Hi, I'm your StockGPT Copilot.** I see the whole site live, not just the **${symbol} · ${timeframe}** chart: prices and technicals for any stock or index, the News Screener, the earnings calendar, market & sector moves, your portfolio, trades (any period) and journal, and how every feature works.\n\nTry *"INFY price?"*, *"How's the market today?"*, *"Top news"*, *"Earnings this week"*, *"My trades summary last month"* or *"How many TCS shares with 1% risk, stop 2350?"*`,
    timestamp: nowLabel()
  };
}

/**
 * Shared chat state for the floating and docked copilot panels.
 * Keeps per-symbol chat history in sessionStorage, sends recent turns for follow-up questions,
 * supports cancel/retry and surfaces a "server waking up" hint on slow requests.
 */
export default function useCopilotChat({ symbol, timeframe, candles }) {
  const [messages, setMessages] = useState(() => loadSaved(symbol) || [welcomeMessage(symbol, timeframe)]);
  const [isLoading, setIsLoading] = useState(false);
  const [isSlow, setIsSlow] = useState(false);
  const [lastAnalysis, setLastAnalysis] = useState(null);
  const abortRef = useRef(null);
  const lastQueryRef = useRef('');
  const prevContextRef = useRef({ symbol, timeframe });
  const candlesRef = useRef(candles);
  candlesRef.current = candles;
  const messagesRef = useRef(messages);
  messagesRef.current = messages;
  const loadingRef = useRef(false);

  // Persist chat for this symbol (session only)
  useEffect(() => {
    try {
      sessionStorage.setItem(storageKey(symbol), JSON.stringify(messages.slice(-40)));
    } catch {
      /* storage full or blocked: ignore */
    }
  }, [messages, symbol]);

  // Context switch: load that symbol's chat, or note a timeframe change inline
  useEffect(() => {
    const prev = prevContextRef.current;
    if (prev.symbol === symbol && prev.timeframe === timeframe) return;
    prevContextRef.current = { symbol, timeframe };
    abortRef.current?.abort();

    if (prev.symbol !== symbol) {
      setLastAnalysis(null);
      setMessages(loadSaved(symbol) || [welcomeMessage(symbol, timeframe)]);
    } else {
      setMessages((m) => [
        ...m,
        { id: nextId(), sender: 'system', text: `Now analysing ${symbol} on ${timeframe}`, timestamp: nowLabel() }
      ]);
    }
  }, [symbol, timeframe]);

  useEffect(() => () => abortRef.current?.abort(), []);

  const send = useCallback(
    async (rawQuery) => {
      const query = (rawQuery || '').trim();
      if (!query || loadingRef.current) return;
      loadingRef.current = true;
      lastQueryRef.current = query;

      // Build history from previous real turns (exclude welcome/system/error bubbles)
      const history = messagesRef.current
        .filter((m) => (m.sender === 'user' || m.sender === 'ai') && m.id !== 'welcome' && !m.isError)
        .slice(-HISTORY_TURNS)
        .map((m) => ({ role: m.sender === 'user' ? 'user' : 'assistant', content: m.text }));

      setMessages((m) => [...m, { id: nextId(), sender: 'user', text: query, timestamp: nowLabel() }]);
      setIsLoading(true);
      setIsSlow(false);

      const controller = new AbortController();
      abortRef.current = controller;
      const timeoutId = setTimeout(() => controller.abort('timeout'), REQUEST_TIMEOUT_MS);
      const slowId = setTimeout(() => setIsSlow(true), SLOW_HINT_MS);

      try {
        const visible = candlesRef.current;
        const body = JSON.stringify({
          symbol,
          timeframe,
          query,
          history,
          visible_candles: visible && visible.length > 0 ? visible.slice(-120) : null
        });
        // Token lets the copilot read this user's own trades, journal and portfolio (works logged-out too)
        const headers = {
          'Content-Type': 'application/json',
          ...(getToken() ? { Authorization: `Bearer ${getToken()}` } : {})
        };

        // 1) Streaming (Server-Sent Events): the answer appears word by word as the model writes it
        const aiId = nextId();
        let streamed = false;
        try {
          const res = await fetch(`${API_BASE_URL}/api/ai/copilot/stream`, { method: 'POST', headers, body, signal: controller.signal });
          if (res.status === 429 || res.status === 422) {   // rate limit / bad input: show it, don't retry
            const j = await res.json().catch(() => ({}));
            throw Object.assign(new Error(typeof j.detail === 'string' ? j.detail : 'Please wait a moment and try again.'), { fromServer: true });
          }
          if (!res.ok || !res.body) throw new Error(`stream HTTP ${res.status}`);
          const reader = res.body.getReader();
          const decoder = new TextDecoder();
          let buf = '';
          let data = {};
          let text = '';
          let started = false;
          const upsert = (patch) => setMessages((m) => {
            const i = m.findIndex((x) => x.id === aiId);
            if (i === -1) return [...m, { id: aiId, sender: 'ai', text: '', data: {}, timestamp: nowLabel(), streaming: true, ...patch }];
            const copy = m.slice();
            copy[i] = { ...copy[i], ...patch };
            return copy;
          });
          for (;;) {
            const { value, done } = await reader.read();
            if (done) break;
            buf += decoder.decode(value, { stream: true });
            let cut;
            while ((cut = buf.indexOf('\n\n')) !== -1) {
              const block = buf.slice(0, cut);
              buf = buf.slice(cut + 2);
              const evLine = block.split('\n').find((l) => l.startsWith('event: '));
              const dataLine = block.split('\n').find((l) => l.startsWith('data: '));
              if (!evLine || !dataLine) continue;
              const ev = evLine.slice(7).trim();
              let payload = {};
              try { payload = JSON.parse(dataLine.slice(6)); } catch { continue; }
              if (ev === 'meta') { data = { ...data, ...payload }; setLastAnalysis(data); }
              else if (ev === 'delta') {
                text += payload.text || '';
                streamed = true;
                if (!started) { started = true; setIsLoading(false); }
                upsert({ text, data });
              } else if (ev === 'replace') { text = payload.text || text; streamed = true; upsert({ text, data }); }
              else if (ev === 'done') { data = { ...data, ...payload, answer: text }; upsert({ text, data, streaming: false }); }
              else if (ev === 'error') throw Object.assign(new Error(payload.detail || 'Copilot error'), { fromServer: true });
            }
          }
          if (!streamed) throw new Error('empty stream');
          setLastAnalysis(data);
          return;
        } catch (streamErr) {
          if (controller.signal.aborted) throw streamErr;
          if (streamed || streamErr?.fromServer) {
            if (streamErr?.fromServer) {
              setMessages((m) => [...m.filter((x) => x.id !== aiId),
                { id: nextId(), sender: 'ai', isError: true, text: streamErr.message, retryQuery: query, timestamp: nowLabel() }]);
            }
            return;
          }
          // fall through to the classic request (e.g. a proxy that buffers or blocks streaming)
        }

        // 2) Classic JSON request (fallback)
        const response = await fetch(`${API_BASE_URL}/api/ai/copilot`, {
          method: 'POST',
          headers,
          signal: controller.signal,
          body
        });

        let resData = null;
        try {
          resData = await response.json();
        } catch {
          /* non-JSON (e.g. proxy error page) */
        }

        if (response.ok && resData?.status === 'SUCCESS') {
          const payload = resData.data;
          setLastAnalysis(payload);
          setMessages((m) => [
            ...m,
            { id: nextId(), sender: 'ai', text: payload.answer, data: payload, timestamp: nowLabel() }
          ]);
        } else {
          const detail =
            resData?.detail ||
            (response.status === 502 || response.status === 504
              ? 'The server took too long to respond. It may be waking up — please retry.'
              : `Request failed (HTTP ${response.status}).`);
          setMessages((m) => [
            ...m,
            { id: nextId(), sender: 'ai', isError: true, text: detail, retryQuery: query, timestamp: nowLabel() }
          ]);
        }
      } catch (err) {
        const aborted = err?.name === 'AbortError' || controller.signal.aborted;
        const reason = controller.signal.reason;
        if (aborted && reason !== 'timeout') {
          setMessages((m) => [
            ...m,
            { id: nextId(), sender: 'system', text: 'Stopped', timestamp: nowLabel() }
          ]);
        } else {
          setMessages((m) => [
            ...m,
            {
              id: nextId(),
              sender: 'ai',
              isError: true,
              retryQuery: query,
              text:
                reason === 'timeout'
                  ? 'This took too long. The server may be waking up from sleep — tap Retry in a few seconds.'
                  : "Couldn't reach the StockGPT server. Check your connection and tap Retry.",
              timestamp: nowLabel()
            }
          ]);
        }
      } finally {
        clearTimeout(timeoutId);
        clearTimeout(slowId);
        if (abortRef.current === controller) abortRef.current = null;
        loadingRef.current = false;
        setIsLoading(false);
        setIsSlow(false);
      }
    },
    [symbol, timeframe]
  );

  const stop = useCallback(() => abortRef.current?.abort('user'), []);

  const retry = useCallback(
    (query) => {
      const q = query || lastQueryRef.current;
      if (!q) return;
      if (loadingRef.current) return;
      // Drop the failed bubble + its user message, then resend
      const copy = [...messagesRef.current];
      if (copy.length && copy[copy.length - 1].isError) copy.pop();
      if (copy.length && copy[copy.length - 1].sender === 'user' && copy[copy.length - 1].text === q) copy.pop();
      messagesRef.current = copy;
      setMessages(copy);
      send(q);
    },
    [send]
  );

  const clear = useCallback(() => {
    abortRef.current?.abort('user');
    setLastAnalysis(null);
    setMessages([welcomeMessage(symbol, timeframe)]);
  }, [symbol, timeframe]);

  return { messages, isLoading, isSlow, lastAnalysis, send, stop, retry, clear };
}

export function buildQuickPrompts(symbol, timeframe) {
  return [
    { label: 'Quick summary', query: `Give me a quick technical summary of ${symbol} on ${timeframe} right now.` },
    { label: 'Market today', query: "How's the market today? Indices, VIX, sector leaders and laggards, and the key news." },
    { label: 'Top news', query: 'What are the top news stories from the News Screener right now?' },
    { label: 'My trades this week', query: 'Give me a detailed summary of my trades this week with coaching tips.' },
    { label: 'Review last trade', query: 'Summarise my last trade: entry, exit, P&L, what went well and what to improve.' },
    { label: 'Why is it moving?', query: `Why is ${symbol} moving today? Use the latest news.` },
    { label: 'Earnings this week', query: 'Which companies have results this week?' },
    { label: 'Watchlist movers', query: 'Top gainers and losers in my watchlist today?' },
    { label: 'My performance', query: 'How am I doing with my trades? Review my performance and journal and tell me what to improve.' },
    { label: 'Buy or wait?', query: `Is this a good spot to enter ${symbol}? Give me the bull case, bear case and what would confirm each.` },
    { label: 'Trend vs higher TF', query: `What is the current trend on ${timeframe} and does it align with the higher-timeframe trend?` },
    { label: 'Support & resistance', query: `What are the key support and resistance levels for ${symbol} and how close is price to them?` },
    { label: 'Stoploss & target', query: `If I go long on ${symbol} now, where should my stoploss and target be? Include risk:reward.` },
    { label: 'Momentum / RSI', query: `Analyse RSI, VWAP and volume for ${symbol}. Is momentum strengthening or fading?` },
    { label: 'Chart patterns', query: `Did any double tops or double bottoms form on ${symbol} (${timeframe})? Mention exact times if so.` },
    { label: 'How do I…', query: 'How do I backtest my own strategy in StockGPT?' }
  ];
}
