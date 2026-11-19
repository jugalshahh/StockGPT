import React, { useEffect, useRef, useState } from 'react';
import { Send, Square, Copy, Check, RotateCcw, Zap, Target, AlertTriangle, Sparkles, BookOpen, ExternalLink, Database } from 'lucide-react';
import CopilotMarkdown from './CopilotMarkdown';
import { buildQuickPrompts } from '../../hooks/useCopilotChat';

function CopyButton({ text }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        } catch { /* clipboard blocked */ }
      }}
      className="p-1 rounded text-slate-500 hover:text-white hover:bg-slate-700/70 transition-colors"
      title="Copy answer"
      aria-label="Copy answer"
    >
      {copied ? <Check size={11} className="text-emerald-400" /> : <Copy size={11} />}
    </button>
  );
}

function SourceBadge({ data }) {
  if (!data?.source) return null;
  if (data.source === 'gemini') {
    const name = (data.model || 'gemini').replace('gemini-', 'Gemini ').replace(/-/g, ' ');
    return <span className="text-[9px] font-mono text-indigo-300/80 bg-indigo-500/10 border border-indigo-500/20 px-1.5 rounded">{name}</span>;
  }
  return <span className="text-[9px] font-mono text-amber-300/90 bg-amber-500/10 border border-amber-500/25 px-1.5 rounded" title="AI model was unavailable — this answer was built directly from chart indicators and the local knowledge base">⚡ Instant answer</span>;
}

function DataUsed({ rows }) {
  const [open, setOpen] = useState(false);
  if (!rows?.length) return null;
  return (
    <div className="mt-2 pt-2 border-t border-slate-700/60">
      <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open}
        className="text-[10px] uppercase font-mono tracking-wider text-slate-400 hover:text-slate-200 flex items-center gap-1 font-semibold">
        <Database size={11} /> Data used ({rows.length}) <span className="normal-case font-normal text-slate-500 ml-1">{open ? 'hide' : 'show the numbers'}</span>
      </button>
      {open && (
        <dl className="mt-1.5 grid grid-cols-[auto,1fr] gap-x-3 gap-y-0.5 text-[11px]">
          {rows.map(([k, v]) => (
            <React.Fragment key={k}>
              <dt className="text-slate-500 whitespace-nowrap">{k}</dt>
              <dd className="text-slate-200 font-mono break-words">{v}</dd>
            </React.Fragment>
          ))}
        </dl>
      )}
    </div>
  );
}

function VerifyBadge({ v }) {
  if (!v || !v.checked) return null;
  const ok = !v.unsupported?.length;
  return (
    <span
      className={`text-[9px] font-mono px-1.5 rounded border ${ok ? 'text-emerald-300/90 bg-emerald-500/10 border-emerald-500/25' : 'text-amber-300/90 bg-amber-500/10 border-amber-500/25'}`}
      title={ok
        ? `Every figure in this answer (${v.checked}) matches the live data and sources${v.corrected ? ' (auto-corrected once)' : ''}.`
        : `Could not confirm: ${v.unsupported.join(', ')} - double-check these against the chart.`}
    >
      {ok ? `✓ ${v.checked} figure${v.checked === 1 ? '' : 's'} verified` : `⚠ ${v.supported}/${v.checked} figures verified`}
    </span>
  );
}

function PatternButtons({ patterns, onHighlightPattern }) {
  if (!patterns?.length) return null;
  return (
    <div className="mt-2 pt-2 border-t border-slate-700/60 space-y-1.5">
      <div className="text-[10px] uppercase font-mono tracking-wider text-blue-400 flex items-center gap-1 font-semibold">
        <Target size={11} /> Patterns on chart
        <span className="ml-auto text-[9px] text-slate-500 normal-case font-normal">tap to highlight</span>
      </div>
      {patterns.slice(0, 3).map((pat, idx) => (
        <button
          key={idx}
          type="button"
          onClick={() => onHighlightPattern?.(pat)}
          className="w-full flex flex-col text-left bg-slate-900/90 hover:bg-blue-900/40 border border-blue-800/60 hover:border-blue-400 p-2 rounded-lg text-[11px] font-mono transition-all group"
        >
          <span className="flex items-center gap-1 font-bold text-white group-hover:text-amber-300">
            <Zap size={11} className="text-amber-400" />
            {pat.name} · ₹{pat.price_level}
          </span>
          {(pat.time_range_ist || pat.time_start_formatted) && (
            <span className="text-[10px] text-slate-400 mt-0.5">
              {pat.time_range_ist || `${pat.time_start_formatted} → ${pat.time_end_formatted}`}
            </span>
          )}
        </button>
      ))}
    </div>
  );
}

const KIND_LABEL = {
  news: 'News', company: 'Company', earnings: 'Earnings', help: 'Guide', concept: 'Concept',
  trade: 'Your trade', position: 'Position', order: 'Order', watchlist: 'Watchlist',
  strategy: 'Strategy', stats: 'Your stats',
  quote: 'Live price', snapshot: 'Technicals', market: 'Market', movers: 'Movers', status: 'Market status',
  screener: 'Screener', trades_report: 'Trade report', portfolio: 'Portfolio', calc: 'Calculator',
  candle: 'Candle data', trade_summary: 'Trade review', backtest: 'Backtest', alerts: 'Alerts', fundamentals: 'Fundamentals'
};
const LIVE_STYLE = 'text-cyan-300 border-cyan-500/30 bg-cyan-500/10';
const KIND_STYLE = {
  quote: LIVE_STYLE, snapshot: LIVE_STYLE, market: LIVE_STYLE, movers: LIVE_STYLE, status: LIVE_STYLE, candle: LIVE_STYLE,
  backtest: 'text-violet-300 border-violet-500/30 bg-violet-500/10',
  screener: 'text-sky-300 border-sky-500/30 bg-sky-500/10',
  fundamentals: 'text-emerald-300 border-emerald-500/30 bg-emerald-500/10',
  calc: 'text-violet-300 border-violet-500/30 bg-violet-500/10',
  news: 'text-sky-300 border-sky-500/30 bg-sky-500/10',
  earnings: 'text-amber-300 border-amber-500/30 bg-amber-500/10',
  company: 'text-slate-300 border-slate-500/30 bg-slate-500/10',
  help: 'text-violet-300 border-violet-500/30 bg-violet-500/10',
  concept: 'text-violet-300 border-violet-500/30 bg-violet-500/10',
};
const PERSONAL_STYLE = 'text-emerald-300 border-emerald-500/30 bg-emerald-500/10';

function SourceList({ sources }) {
  const [open, setOpen] = useState(false);
  if (!sources?.length) return null;
  const shown = open ? sources : sources.slice(0, 3);
  return (
    <div className="mt-2 pt-2 border-t border-slate-700/60">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="text-[10px] uppercase font-mono tracking-wider text-slate-400 hover:text-slate-200 flex items-center gap-1 font-semibold"
        aria-expanded={open}
      >
        <BookOpen size={11} /> Sources ({sources.length}){sources.length > 3 && <span className="normal-case font-normal text-slate-500 ml-1">{open ? 'show less' : 'show all'}</span>}
      </button>
      <ol className="mt-1.5 space-y-1">
        {shown.map((s) => {
          const style = KIND_STYLE[s.kind] || PERSONAL_STYLE;
          const body = (
            <>
              <span className="shrink-0 font-mono text-[10px] text-slate-500 w-4 text-right">{s.n}</span>
              <span className={`shrink-0 text-[9px] font-mono px-1 rounded border ${style}`}>{KIND_LABEL[s.kind] || s.kind}</span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-slate-200 group-hover:text-white" title={s.title}>{s.title}</span>
                {(s.source || s.date) && (
                  <span className="block text-[9px] text-slate-500 truncate">
                    {[s.source, s.date].filter(Boolean).join(' · ')}
                  </span>
                )}
              </span>
              {s.url && <ExternalLink size={10} className="shrink-0 mt-0.5 text-slate-500 group-hover:text-sky-300" />}
            </>
          );
          return (
            <li key={s.n}>
              {s.url ? (
                <a href={s.url} target="_blank" rel="noopener noreferrer" className="group flex items-start gap-1.5 text-[11px] rounded px-1 py-0.5 hover:bg-slate-800/70">
                  {body}
                </a>
              ) : (
                <div className="group flex items-start gap-1.5 text-[11px] px-1 py-0.5">{body}</div>
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

export default function CopilotChatView({ chat, symbol, timeframe, onHighlightPattern, compact = false }) {
  const { messages, isLoading, isSlow, send, stop, retry } = chat;
  const [input, setInput] = useState('');
  const scrollRef = useRef(null);
  const textareaRef = useRef(null);
  const stickToBottomRef = useRef(true);
  const quickPrompts = buildQuickPrompts(symbol, timeframe);
  const isFresh = messages.filter((m) => m.sender === 'user').length === 0;

  // Only auto-scroll if the user hasn't scrolled up to read older messages
  const handleScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    stickToBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  };
  useEffect(() => {
    const el = scrollRef.current;
    if (el && stickToBottomRef.current) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
  }, [messages, isLoading, isSlow]);

  // Auto-grow textarea
  useEffect(() => {
    const ta = textareaRef.current;
    if (!ta) return;
    ta.style.height = 'auto';
    ta.style.height = `${Math.min(ta.scrollHeight, 110)}px`;
  }, [input]);

  const submit = (q) => {
    const text = (q ?? input).trim();
    if (!text || isLoading) return;
    stickToBottomRef.current = true;
    send(text);
    if (q === undefined) setInput('');
  };

  return (
    <>
      {/* Messages */}
      <div
        ref={scrollRef}
        onScroll={handleScroll}
        className="flex-1 overflow-y-auto p-3 space-y-3 text-xs bg-dark-950/30"
        aria-live="polite"
      >
        {messages.map((msg) => {
          if (msg.sender === 'system') {
            return (
              <div key={msg.id} className="flex justify-center">
                <span className="text-[10px] font-mono text-slate-500 bg-dark-950/80 px-2.5 py-0.5 rounded-full border border-slate-800">
                  {msg.text}
                </span>
              </div>
            );
          }
          const isUser = msg.sender === 'user';
          return (
            <div key={msg.id} className={`flex ${isUser ? 'justify-end' : 'justify-start'} gap-2`}>
              {!isUser && (
                <div className={`shrink-0 w-6 h-6 rounded-lg flex items-center justify-center mt-0.5 ${msg.isError ? 'bg-rose-500/15 text-rose-400' : 'bg-gradient-to-tr from-blue-600 to-indigo-500 text-white'}`}>
                  {msg.isError ? <AlertTriangle size={12} /> : <Sparkles size={12} />}
                </div>
              )}
              <div
                className={`${compact ? 'max-w-[88%]' : 'max-w-[86%]'} rounded-xl px-3 py-2 shadow-md text-[12px] leading-relaxed ${
                  isUser
                    ? 'bg-blue-600 text-white rounded-tr-sm whitespace-pre-wrap'
                    : msg.isError
                    ? 'bg-rose-950/40 text-rose-100 border border-rose-800/60 rounded-tl-sm'
                    : 'bg-dark-800/90 text-slate-200 border border-slate-700/70 rounded-tl-sm'
                }`}
              >
                {isUser ? msg.text : <CopilotMarkdown text={msg.text} />}
                {msg.streaming && <span className="inline-block w-1.5 h-3.5 align-middle bg-blue-400 animate-pulse ml-0.5" aria-hidden="true" />}

                {msg.isError && (
                  <button
                    type="button"
                    onClick={() => retry(msg.retryQuery)}
                    disabled={isLoading}
                    className="mt-2 inline-flex items-center gap-1 px-2 py-1 rounded-md bg-rose-600/80 hover:bg-rose-500 text-white text-[11px] font-semibold disabled:opacity-50"
                  >
                    <RotateCcw size={11} /> Retry
                  </button>
                )}

                {!isUser && <PatternButtons patterns={msg.data?.patterns} onHighlightPattern={onHighlightPattern} />}
                {!isUser && !msg.streaming && <SourceList sources={msg.data?.sources} />}
                {!isUser && !msg.streaming && <DataUsed rows={msg.data?.data_used} />}

                <div className={`flex items-center gap-1.5 mt-1 text-[9px] font-mono ${isUser ? 'justify-end text-blue-200' : 'text-slate-500'}`}>
                  {!isUser && <SourceBadge data={msg.data} />}
                  {!isUser && <VerifyBadge v={msg.data?.verification} />}
                  <span>{msg.timestamp}</span>
                  {!isUser && !msg.isError && msg.id !== 'welcome' && (
                    <span className="ml-auto"><CopyButton text={msg.text} /></span>
                  )}
                </div>
              </div>
            </div>
          );
        })}

        {/* Starter prompts on a fresh chat */}
        {isFresh && !isLoading && (
          <div className={`grid ${compact ? 'grid-cols-2 md:grid-cols-4' : 'grid-cols-2'} gap-1.5 pt-1`}>
            {quickPrompts.slice(0, 4).map((qp) => (
              <button
                key={qp.label}
                type="button"
                onClick={() => submit(qp.query)}
                className="text-left px-2.5 py-2 rounded-lg bg-dark-800/70 hover:bg-blue-900/30 border border-slate-700/80 hover:border-blue-500/60 text-[11px] text-slate-300 hover:text-white transition-colors"
              >
                {qp.label}
              </button>
            ))}
          </div>
        )}

        {isLoading && (
          <div className="flex items-start gap-2">
            <div className="shrink-0 w-6 h-6 rounded-lg bg-gradient-to-tr from-blue-600 to-indigo-500 text-white flex items-center justify-center">
              <Sparkles size={12} className="animate-pulse" />
            </div>
            <div className="bg-dark-800/90 rounded-xl rounded-tl-sm px-3 py-2 border border-slate-700/70">
              <div className="flex items-center gap-1" aria-label="Copilot is thinking">
                <span className="w-1.5 h-1.5 rounded-full bg-blue-400 animate-bounce [animation-delay:-0.3s]" />
                <span className="w-1.5 h-1.5 rounded-full bg-blue-400 animate-bounce [animation-delay:-0.15s]" />
                <span className="w-1.5 h-1.5 rounded-full bg-blue-400 animate-bounce" />
                <span className="ml-2 text-[11px] text-slate-400">Searching knowledge base & reading {symbol} {timeframe} chart…</span>
              </div>
              {isSlow && (
                <p className="text-[10px] text-amber-300/80 mt-1">
                  Taking longer than usual — the server may be waking up. Hang tight.
                </p>
              )}
            </div>
          </div>
        )}
      </div>

      {/* Quick prompt chips (after the first question) */}
      {!isFresh && (
        <div className="px-2 py-1.5 border-t border-slate-800 bg-dark-950/60 flex items-center gap-1.5 overflow-x-auto no-scrollbar shrink-0">
          {quickPrompts.map((qp) => (
            <button
              key={qp.label}
              type="button"
              disabled={isLoading}
              onClick={() => submit(qp.query)}
              className="whitespace-nowrap px-2 py-0.5 rounded-full bg-dark-800 hover:bg-slate-700/80 border border-slate-700 text-[10px] text-slate-300 hover:text-white transition-colors disabled:opacity-40"
            >
              {qp.label}
            </button>
          ))}
        </div>
      )}

      {/* Input */}
      <div className="p-2 border-t border-slate-800 bg-dark-800/90 shrink-0">
        <form
          onSubmit={(e) => { e.preventDefault(); submit(); }}
          className="flex items-end gap-1.5 bg-dark-950 border border-slate-700 rounded-lg focus-within:border-blue-500 focus-within:ring-1 focus-within:ring-blue-500/60 transition-colors"
        >
          <textarea
            ref={textareaRef}
            rows={1}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                submit();
              }
            }}
            maxLength={1000}
            placeholder={`Ask about ${symbol}… (Enter to send, Shift+Enter for new line)`}
            className="flex-1 resize-none bg-transparent pl-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none font-sans leading-snug"
            aria-label="Ask the copilot"
          />
          {isLoading ? (
            <button
              type="button"
              onClick={stop}
              className="m-1 p-1.5 rounded-md bg-slate-700 hover:bg-slate-600 text-white transition-colors"
              title="Stop"
              aria-label="Stop generating"
            >
              <Square size={12} />
            </button>
          ) : (
            <button
              type="submit"
              disabled={!input.trim()}
              className="m-1 p-1.5 bg-blue-600 hover:bg-blue-500 disabled:bg-slate-800 text-white disabled:text-slate-600 rounded-md transition-colors"
              title="Send"
              aria-label="Send"
            >
              <Send size={12} />
            </button>
          )}
        </form>
      </div>
    </>
  );
}
