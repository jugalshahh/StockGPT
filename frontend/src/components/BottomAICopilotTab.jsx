import React, { useState, useRef, useEffect } from 'react';
import {
  Sparkles,
  Send,
  X,
  Target,
  Zap,
  Bot
} from 'lucide-react';
import { API_BASE_URL } from '../config';

export default function BottomAICopilotTab({
  symbol,
  timeframe,
  candles,
  onHighlightPattern
}) {
  const [messages, setMessages] = useState([
    {
      id: 'welcome',
      sender: 'ai',
      text: `👋 **AI Copilot Live Ready.** Loaded quantitative indicators for **${symbol} (${timeframe})** (EMA 9/21/50, RSI 14, VWAP & macro 1h/1d confluence). Ask me questions or tap quick prompts!`,
      timestamp: new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })
    }
  ]);

  const [inputQuery, setInputQuery] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [activeAnalysisData, setActiveAnalysisData] = useState(null);
  const messagesEndRef = useRef(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isLoading]);

  useEffect(() => {
    setMessages((prev) => [
      ...prev,
      {
        id: String(Date.now()),
        sender: 'system',
        text: `Switched context to **${symbol}** (${timeframe}). Live technical snapshot updated.`,
        timestamp: new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })
      }
    ]);
  }, [symbol, timeframe]);

  const handleSend = async (queryText) => {
    const query = (queryText || inputQuery).trim();
    if (!query || isLoading) return;

    const userMessageId = String(Date.now());
    setMessages((prev) => [
      ...prev,
      {
        id: userMessageId,
        sender: 'user',
        text: query,
        timestamp: new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })
      }
    ]);
    setInputQuery('');
    setIsLoading(true);

    try {
      const response = await fetch(`${API_BASE_URL}/api/ai/copilot`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          symbol,
          timeframe,
          query,
          visible_candles: candles && candles.length > 0 ? candles.slice(-80) : null
        })
      });

      const resData = await response.json();

      if (response.ok && resData.status === 'SUCCESS') {
        const aiPayload = resData.data;
        setActiveAnalysisData(aiPayload);

        setMessages((prev) => [
          ...prev,
          {
            id: String(Date.now() + 1),
            sender: 'ai',
            text: aiPayload.answer,
            data: aiPayload,
            timestamp: new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })
          }
        ]);
      } else {
        setMessages((prev) => [
          ...prev,
          {
            id: String(Date.now() + 1),
            sender: 'ai',
            text: `⚠️ **Error**: ${resData.detail || 'Could not fetch AI analysis. Check backend.'}`,
            timestamp: new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })
          }
        ]);
      }
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          id: String(Date.now() + 1),
          sender: 'ai',
          text: `⚠️ **Connection Error**: ${err.message}. Make sure backend is running.`,
          timestamp: new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })
        }
      ]);
    } finally {
      setIsLoading(false);
    }
  };

  const quickPrompts = [
    { label: 'Trend & Macro Alignment', query: `What is the current trend on ${timeframe} and how does it align with the 1h/1d macro trend?` },
    { label: 'RSI & Momentum', query: `Analyze RSI and VWAP conditions for ${symbol} right now. Any signs of divergence?` },
    { label: 'Key Supports & Resistances', query: `What are the critical horizontal support and resistance levels for ${symbol}?` },
    { label: 'Check Double Bottoms/Tops', query: `Can you check if any reliable double bottoms or double tops were formed on ${symbol} (${timeframe})? Mention the exact time and date if any.` }
  ];

  return (
    <div className="flex flex-col h-full bg-dark-900 overflow-hidden select-text">
      {/* Top mini-bar showing analysis summary */}
      <div className="px-3 py-1.5 bg-dark-950/80 border-b border-slate-800 flex items-center justify-between text-[11px] font-mono shrink-0">
        <div className="flex items-center gap-2">
          <span className="text-slate-400">Context: <strong className="text-white">{symbol} ({timeframe})</strong></span>
          {activeAnalysisData && (
            <span
              className={`px-1.5 py-0.2 rounded text-[10px] font-bold ${
                activeAnalysisData.trend_bias === 'BULLISH'
                  ? 'bg-emerald-950/80 text-emerald-400 border border-emerald-800/60'
                  : activeAnalysisData.trend_bias === 'BEARISH'
                  ? 'bg-rose-950/80 text-rose-400 border border-rose-800/60'
                  : 'bg-amber-950/80 text-amber-400 border border-amber-800/60'
              }`}
            >
              {activeAnalysisData.trend_bias}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar">
          {quickPrompts.map((qp, idx) => (
            <button
              key={idx}
              disabled={isLoading}
              onClick={() => handleSend(qp.query)}
              className="whitespace-nowrap px-2 py-0.5 rounded bg-dark-800 hover:bg-slate-700/80 border border-slate-700 text-[10px] text-slate-300 hover:text-white transition-colors disabled:opacity-50"
            >
              {qp.label}
            </button>
          ))}
        </div>
      </div>

      {/* Messages Scroll Area */}
      <div className="flex-1 overflow-y-auto p-3 space-y-2.5 text-xs">
        {messages.map((msg) => (
          <div
            key={msg.id}
            className={`flex flex-col ${
              msg.sender === 'user' ? 'items-end' : msg.sender === 'system' ? 'items-center' : 'items-start'
            }`}
          >
            {msg.sender === 'system' ? (
              <div className="text-[10px] font-mono text-slate-500 bg-dark-950/60 px-2 py-0.5 rounded-full border border-slate-800">
                {msg.text.replace(/\*\*/g, '')}
              </div>
            ) : (
              <div
                className={`max-w-[85%] rounded-xl px-3 py-2 shadow-md ${
                  msg.sender === 'user'
                    ? 'bg-blue-600 text-white font-medium rounded-tr-none'
                    : 'bg-dark-800/90 text-slate-200 border border-slate-700/70 rounded-tl-none leading-relaxed'
                }`}
              >
                <div className="whitespace-pre-wrap font-sans text-[12px] space-y-1">
                  {msg.text.split('\n').map((line, idx) => {
                    const formatted = line.replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>');
                    return (
                      <p
                        key={idx}
                        className={line.startsWith('•') || line.startsWith('*') ? 'pl-2 text-slate-300' : ''}
                        dangerouslySetInnerHTML={{ __html: formatted }}
                      />
                    );
                  })}
                </div>

                {msg.data?.patterns && msg.data.patterns.length > 0 && (
                  <div className="mt-2.5 pt-2 border-t border-slate-700/60 space-y-1.5">
                    <div className="text-[10px] uppercase font-mono tracking-wider text-slate-400 flex items-center justify-between font-semibold">
                      <span className="flex items-center gap-1 text-blue-400">
                        <Target size={11} />
                        Detected Patterns:
                      </span>
                      <span className="text-[9px] text-slate-500 font-normal lowercase">click to highlight (5s)</span>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {msg.data.patterns.slice(0, 3).map((pat, pIdx) => (
                        <button
                          key={pIdx}
                          onClick={() => onHighlightPattern?.(pat)}
                          className="flex flex-col text-left bg-slate-900/90 hover:bg-blue-900/40 text-blue-300 hover:text-white border border-blue-800/60 hover:border-blue-400 px-2.5 py-1.5 rounded-lg text-[10px] font-mono transition-all group"
                          title="Click to highlight this pattern on chart for 5 seconds"
                        >
                          <div className="flex items-center gap-1 font-bold text-white group-hover:text-amber-300">
                            <Zap size={10} className="text-amber-400 group-hover:scale-125 transition-transform" />
                            <span>{pat.name} (₹{pat.price_level})</span>
                          </div>
                          {(pat.time_range_ist || pat.time_start_formatted) && (
                            <span className="text-[9px] text-slate-400 mt-0.5 font-mono">
                              ⏱ {pat.time_range_ist || `From ${pat.time_start_formatted} to ${pat.time_end_formatted}`}
                            </span>
                          )}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                <div
                  className={`text-[9px] font-mono mt-0.5 ${
                    msg.sender === 'user' ? 'text-blue-200 text-right' : 'text-slate-500 text-left'
                  }`}
                >
                  {msg.timestamp}
                </div>
              </div>
            )}
          </div>
        ))}

        {isLoading && (
          <div className="flex items-center gap-2 max-w-[60%] bg-dark-800/90 rounded-xl rounded-tl-none px-3 py-2 border border-slate-700/70">
            <div className="w-2 h-2 rounded-full bg-blue-500 animate-ping" />
            <span className="font-mono text-[11px] text-blue-400">Auditing {symbol} with Gemini...</span>
          </div>
        )}
        <div ref={messagesEndRef} />
      </div>

      {/* Input row */}
      <div className="p-2 border-t border-slate-800 bg-dark-800/90 shrink-0">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            handleSend();
          }}
          className="relative flex items-center"
        >
          <input
            type="text"
            value={inputQuery}
            onChange={(e) => setInputQuery(e.target.value)}
            placeholder={`Ask AI Copilot about ${symbol} trend, entry, stoploss...`}
            disabled={isLoading}
            className="w-full bg-dark-950 border border-slate-700 rounded-lg pl-3 pr-10 py-1.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500 font-sans"
          />
          <button
            type="submit"
            disabled={!inputQuery.trim() || isLoading}
            className="absolute right-1 p-1.5 bg-blue-600 hover:bg-blue-500 disabled:bg-slate-800 text-white disabled:text-slate-600 rounded-md transition-all shadow-sm"
          >
            <Send size={12} />
          </button>
        </form>
      </div>
    </div>
  );
}
