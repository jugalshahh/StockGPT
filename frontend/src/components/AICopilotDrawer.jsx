import React, { useState, useRef, useEffect } from 'react';
import {
  Sparkles,
  Send,
  X,
  TrendingUp,
  TrendingDown,
  Layers,
  ShieldAlert,
  Target,
  Maximize2,
  Minimize2,
  Compass,
  Zap,
  BarChart2
} from 'lucide-react';
import { API_BASE_URL } from '../config';

export default function AICopilotDrawer({
  symbol,
  timeframe,
  candles,
  isOpen,
  onClose,
  onHighlightPattern,
  onFillOrder
}) {
  const [messages, setMessages] = useState([
    {
      id: 'welcome',
      sender: 'ai',
      text: `👋 **Hello! I am your StockGPT AI Copilot.**\n\nI have live quantitative access to **${symbol} (${timeframe})**, including calculated EMA 9/21/50, RSI (14), VWAP, swing levels, and macro 1h/1d multi-timeframe trends.\n\nAsk me anything in natural language, or tap one of the quick prompts below!`,
      timestamp: new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })
    }
  ]);

  const [inputQuery, setInputQuery] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [activeAnalysisData, setActiveAnalysisData] = useState(null);
  const messagesEndRef = useRef(null);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages, isLoading]);

  // When symbol or timeframe changes, add a subtle notification or update greeting
  useEffect(() => {
    setMessages(prev => [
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
    const userMsg = {
      id: userMessageId,
      sender: 'user',
      text: query,
      timestamp: new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })
    };

    setMessages(prev => [...prev, userMsg]);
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

        setMessages(prev => [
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
        setMessages(prev => [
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
      setMessages(prev => [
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
    { label: 'Trend & Confluence', query: `What is the current trend on ${timeframe} and how does it align with the 1h/1d macro trend?` },
    { label: 'RSI & Momentum', query: `Analyze RSI and VWAP conditions for ${symbol} right now. Any signs of divergence?` },
    { label: 'Chart Patterns', query: `Detect chart patterns (Double Tops, Double Bottoms, Rejections) visible on the chart and give their levels.` },
    { label: 'Trade Plan & SL/Target', query: `Give me an actionable trade setup with exact Support, Resistance, Stoploss and Target levels.` }
  ];

  if (!isOpen) return null;

  return (
    <div className="absolute top-0 right-0 bottom-0 w-96 max-w-[95vw] bg-dark-900/95 backdrop-blur-xl border-l border-slate-700/80 shadow-2xl z-40 flex flex-col transition-all duration-300">
      {/* Header */}
      <div className="h-12 border-b border-slate-800 px-4 flex items-center justify-between shrink-0 bg-dark-800/80">
        <div className="flex items-center gap-2">
          <div className="w-7 h-7 rounded-lg bg-gradient-to-tr from-blue-600 to-indigo-500 flex items-center justify-center text-white shadow-md shadow-blue-900/40">
            <Sparkles size={15} />
          </div>
          <div>
            <div className="flex items-center gap-1.5">
              <span className="font-bold text-xs text-white tracking-wide">StockGPT Copilot</span>
              <span className="text-[10px] bg-blue-500/20 text-blue-400 px-1.5 py-0.2 rounded font-mono font-medium">Gemini 2.5</span>
            </div>
            <div className="text-[10px] font-mono text-slate-400">
              {symbol} • {timeframe}
            </div>
          </div>
        </div>

        <button
          onClick={onClose}
          className="p-1 rounded-md text-slate-400 hover:text-white hover:bg-slate-800 transition-colors"
          title="Close AI Copilot"
        >
          <X size={16} />
        </button>
      </div>

      {/* Quick Context Summary Pill Bar */}
      {activeAnalysisData && (
        <div className="bg-dark-950/60 border-b border-slate-800/80 px-3 py-1.5 flex items-center justify-between text-[11px] font-mono shrink-0">
          <div className="flex items-center gap-2">
            <span className="text-slate-500">Bias:</span>
            <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${
              activeAnalysisData.trend_bias === 'BULLISH'
                ? 'bg-emerald-950/80 text-emerald-400 border border-emerald-800/60'
                : activeAnalysisData.trend_bias === 'BEARISH'
                ? 'bg-rose-950/80 text-rose-400 border border-rose-800/60'
                : 'bg-amber-950/80 text-amber-400 border border-amber-800/60'
            }`}>
              {activeAnalysisData.trend_bias || 'NEUTRAL'}
            </span>
          </div>

          {activeAnalysisData.macro_multi_tf && (
            <div className="flex items-center gap-1 text-[10px] text-slate-400">
              <span>Macro (1h):</span>
              <strong className={activeAnalysisData.macro_multi_tf.macro_bias === 'BULLISH' ? 'text-emerald-400' : 'text-rose-400'}>
                {activeAnalysisData.macro_multi_tf.macro_bias}
              </strong>
            </div>
          )}
        </div>
      )}

      {/* Messages Scroll Area */}
      <div className="flex-1 overflow-y-auto p-3 space-y-3.5 text-xs">
        {messages.map((msg) => (
          <div
            key={msg.id}
            className={`flex flex-col ${
              msg.sender === 'user' ? 'items-end' : msg.sender === 'system' ? 'items-center' : 'items-start'
            }`}
          >
            {msg.sender === 'system' ? (
              <div className="text-[10px] font-mono text-slate-500 bg-dark-950/60 px-2.5 py-1 rounded-full border border-slate-800 my-1">
                {msg.text.replace(/\*\*/g, '')}
              </div>
            ) : (
              <div
                className={`max-w-[92%] rounded-xl px-3.5 py-2.5 shadow-md ${
                  msg.sender === 'user'
                    ? 'bg-blue-600 text-white font-medium rounded-tr-none'
                    : 'bg-dark-800/90 text-slate-200 border border-slate-700/70 rounded-tl-none leading-relaxed'
                }`}
              >
                {/* Message Body */}
                <div className="whitespace-pre-wrap font-sans text-[12px] space-y-1">
                  {msg.text.split('\n').map((line, idx) => {
                    // Bold text parsing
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

                {/* Interactive Chart Action Buttons for Patterns (Points 1 & 3) */}
                {msg.data?.patterns && msg.data.patterns.length > 0 && (
                  <div className="mt-3 pt-2.5 border-t border-slate-700/60 space-y-1.5">
                    <div className="text-[10px] uppercase font-mono tracking-wider text-slate-400 flex items-center gap-1 font-semibold">
                      <Target size={11} className="text-blue-400" />
                      Detected Patterns on Chart:
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {msg.data.patterns.slice(0, 3).map((pat, pIdx) => (
                        <button
                          key={pIdx}
                          onClick={() => onHighlightPattern?.(pat)}
                          className="flex items-center gap-1 bg-slate-900/90 hover:bg-blue-900/60 text-blue-300 hover:text-white border border-blue-800/60 hover:border-blue-500 px-2 py-1 rounded text-[11px] font-mono transition-all group"
                          title="Click to highlight this pattern directly on the chart canvas"
                        >
                          <Zap size={11} className="text-amber-400 group-hover:scale-110 transition-transform" />
                          <span>{pat.name.split(' ')[0]} (₹{pat.price_level})</span>
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                <div
                  className={`text-[9px] font-mono mt-1 ${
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
          <div className="flex items-start gap-2 max-w-[85%] bg-dark-800/90 rounded-xl rounded-tl-none p-3 border border-slate-700/70">
            <div className="w-2 h-2 rounded-full bg-blue-500 animate-ping mt-1" />
            <div className="space-y-1 text-slate-300">
              <span className="font-mono text-[11px] font-semibold text-blue-400">
                Auditing {symbol} {timeframe} candles & indicators...
              </span>
              <p className="text-[10px] text-slate-500">
                Running EMA stacks, RSI momentum, and higher-timeframe confluence with Gemini 2.5.
              </p>
            </div>
          </div>
        )}
        <div ref={messagesEndRef} />
      </div>

      {/* Quick Suggestion Chips */}
      <div className="p-2 border-t border-slate-800 bg-dark-950/60 flex items-center gap-1.5 overflow-x-auto no-scrollbar shrink-0">
        {quickPrompts.map((qp, idx) => (
          <button
            key={idx}
            disabled={isLoading}
            onClick={() => handleSend(qp.query)}
            className="whitespace-nowrap px-2.5 py-1 rounded-full bg-dark-800 hover:bg-slate-700/80 border border-slate-700 text-[10px] font-mono text-slate-300 hover:text-white transition-colors disabled:opacity-50"
          >
            {qp.label}
          </button>
        ))}
      </div>

      {/* Input Bar */}
      <div className="p-3 border-t border-slate-800 bg-dark-800/90 shrink-0">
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
            placeholder={`Ask about ${symbol} trend, patterns, RSI...`}
            disabled={isLoading}
            className="w-full bg-dark-950 border border-slate-700 rounded-lg pl-3 pr-10 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500 disabled:opacity-50 font-sans"
          />
          <button
            type="submit"
            disabled={!inputQuery.trim() || isLoading}
            className="absolute right-1.5 p-1.5 bg-blue-600 hover:bg-blue-500 disabled:bg-slate-800 text-white disabled:text-slate-600 rounded-md transition-all shadow-sm"
          >
            <Send size={13} />
          </button>
        </form>
      </div>
    </div>
  );
}
