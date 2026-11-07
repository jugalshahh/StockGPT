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
  BarChart2,
  Move,
  GripHorizontal,
  Dock
} from 'lucide-react';
import { API_BASE_URL } from '../config';

export default function AICopilotDrawer({
  symbol,
  timeframe,
  candles,
  isOpen,
  onClose,
  onHighlightPattern,
  onFillOrder,
  onDockToBottom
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

  // Floating window geometry state (position & size)
  const [windowState, setWindowState] = useState(() => {
    try {
      const saved = localStorage.getItem('stockgpt_copilot_window_state');
      if (saved) return JSON.parse(saved);
    } catch (e) {}
    // Default initial window: right side of viewport, floating
    const initW = 440;
    const initH = 540;
    const initX = Math.max(20, window.innerWidth - initW - 340);
    const initY = 70;
    return { x: initX, y: initY, width: initW, height: initH };
  });

  const [isDragging, setIsDragging] = useState(false);
  const [isResizing, setIsResizing] = useState(false);
  const dragRef = useRef({ startX: 0, startY: 0, initialX: 0, initialY: 0 });
  const resizeRef = useRef({ edge: '', startX: 0, startY: 0, initW: 0, initH: 0, initX: 0, initY: 0 });

  // Save geometry to localStorage
  useEffect(() => {
    try {
      localStorage.setItem('stockgpt_copilot_window_state', JSON.stringify(windowState));
    } catch (e) {}
  }, [windowState]);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages, isLoading]);

  // When symbol or timeframe changes, update greeting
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

  // Handle Dragging
  const handleDragStart = (e) => {
    if (e.target.closest('button') || e.target.closest('input')) return;
    e.preventDefault();
    setIsDragging(true);
    dragRef.current = {
      startX: e.clientX,
      startY: e.clientY,
      initialX: windowState.x,
      initialY: windowState.y
    };
    document.body.style.userSelect = 'none';
  };

  // Handle Resizing Start
  const handleResizeStart = (e, edge) => {
    e.preventDefault();
    e.stopPropagation();
    setIsResizing(true);
    resizeRef.current = {
      edge,
      startX: e.clientX,
      startY: e.clientY,
      initW: windowState.width,
      initH: windowState.height,
      initX: windowState.x,
      initY: windowState.y
    };
    document.body.style.userSelect = 'none';
  };

  // Global Mouse Move & Up Listeners for drag and resize
  useEffect(() => {
    const handleMouseMove = (e) => {
      if (isDragging) {
        const deltaX = e.clientX - dragRef.current.startX;
        const deltaY = e.clientY - dragRef.current.startY;
        
        // Bounds checking
        const newX = Math.min(Math.max(10, dragRef.current.initialX + deltaX), window.innerWidth - 100);
        const newY = Math.min(Math.max(10, dragRef.current.initialY + deltaY), window.innerHeight - 80);

        setWindowState(prev => ({ ...prev, x: newX, y: newY }));
      } else if (isResizing) {
        const { edge, startX, startY, initW, initH, initX, initY } = resizeRef.current;
        const deltaX = e.clientX - startX;
        const deltaY = e.clientY - startY;

        let nextW = initW;
        let nextH = initH;
        let nextX = initX;
        let nextY = initY;

        // Width & Horizontal pos
        if (edge.includes('e')) {
          nextW = Math.max(340, Math.min(window.innerWidth - initX - 20, initW + deltaX));
        }
        if (edge.includes('w')) {
          const maxLeftDiff = initW - 340;
          const actualDeltaX = Math.min(maxLeftDiff, deltaX);
          nextW = initW - actualDeltaX;
          nextX = initX + actualDeltaX;
        }

        // Height & Vertical pos
        if (edge.includes('s')) {
          nextH = Math.max(260, Math.min(window.innerHeight - initY - 20, initH + deltaY));
        }
        if (edge.includes('n')) {
          const maxTopDiff = initH - 260;
          const actualDeltaY = Math.min(maxTopDiff, deltaY);
          nextH = initH - actualDeltaY;
          nextY = initY + actualDeltaY;
        }

        setWindowState({ x: nextX, y: nextY, width: nextW, height: nextH });
      }
    };

    const handleMouseUp = () => {
      if (isDragging) setIsDragging(false);
      if (isResizing) setIsResizing(false);
      document.body.style.userSelect = '';
    };

    if (isDragging || isResizing) {
      window.addEventListener('mousemove', handleMouseMove);
      window.addEventListener('mouseup', handleMouseUp);
    }

    return () => {
      window.removeEventListener('mousemove', handleMouseMove);
      window.removeEventListener('mouseup', handleMouseUp);
    };
  }, [isDragging, isResizing]);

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
    { label: 'Trend & Macro Alignment', query: `What is the current trend on ${timeframe} and how does it align with the 1h/1d macro trend?` },
    { label: 'RSI & Momentum', query: `Analyze RSI and VWAP conditions for ${symbol} right now. Any signs of divergence?` },
    { label: 'Key Supports & Resistances', query: `What are the critical horizontal support and resistance levels for ${symbol}?` },
    { label: 'Check Double Bottoms/Tops', query: `Can you check if any reliable double bottoms or double tops were formed on ${symbol} (${timeframe})? Mention the exact time and date if any.` }
  ];

  if (!isOpen) return null;

  return (
    <div
      style={{
        left: `${windowState.x}px`,
        top: `${windowState.y}px`,
        width: `${windowState.width}px`,
        height: `${windowState.height}px`
      }}
      className={`fixed z-50 flex flex-col bg-dark-900/95 backdrop-blur-2xl border border-blue-500/40 rounded-xl shadow-2xl shadow-blue-950/50 overflow-hidden ${
        isDragging ? 'opacity-90 ring-2 ring-blue-500 shadow-blue-500/30' : ''
      }`}
    >
      {/* 4-Side & Corner Resize Handles */}
      <div onMouseDown={(e) => handleResizeStart(e, 'n')} className="absolute top-0 left-2 right-2 h-2 cursor-ns-resize z-50 hover:bg-blue-500/30" />
      <div onMouseDown={(e) => handleResizeStart(e, 's')} className="absolute bottom-0 left-2 right-2 h-2 cursor-ns-resize z-50 hover:bg-blue-500/30" />
      <div onMouseDown={(e) => handleResizeStart(e, 'w')} className="absolute top-2 bottom-2 left-0 w-2 cursor-ew-resize z-50 hover:bg-blue-500/30" />
      <div onMouseDown={(e) => handleResizeStart(e, 'e')} className="absolute top-2 bottom-2 right-0 w-2 cursor-ew-resize z-50 hover:bg-blue-500/30" />
      <div onMouseDown={(e) => handleResizeStart(e, 'nw')} className="absolute top-0 left-0 w-3 h-3 cursor-nwse-resize z-50 hover:bg-blue-500/50" />
      <div onMouseDown={(e) => handleResizeStart(e, 'ne')} className="absolute top-0 right-0 w-3 h-3 cursor-nesw-resize z-50 hover:bg-blue-500/50" />
      <div onMouseDown={(e) => handleResizeStart(e, 'sw')} className="absolute bottom-0 left-0 w-3 h-3 cursor-nesw-resize z-50 hover:bg-blue-500/50" />
      <div onMouseDown={(e) => handleResizeStart(e, 'se')} className="absolute bottom-0 right-0 w-3.5 h-3.5 cursor-nwse-resize z-50 hover:bg-blue-500/50 flex items-center justify-center text-slate-500">
        <svg viewBox="0 0 6 6" className="w-2.5 h-2.5 text-slate-500 pointer-events-none fill-current">
          <circle cx="5" cy="5" r="1" />
          <circle cx="5" cy="2" r="1" />
          <circle cx="2" cy="5" r="1" />
        </svg>
      </div>

      {/* Draggable Title Header */}
      <div
        onMouseDown={handleDragStart}
        className="h-11 border-b border-slate-800 px-3 flex items-center justify-between shrink-0 bg-dark-800/90 cursor-move select-none"
      >
        <div className="flex items-center gap-2 pointer-events-none">
          <div className="w-6 h-6 rounded-lg bg-gradient-to-tr from-blue-600 to-indigo-500 flex items-center justify-center text-white shadow-md shadow-blue-900/40">
            <Sparkles size={13} />
          </div>
          <div>
            <div className="flex items-center gap-1.5 leading-none">
              <span className="font-bold text-xs text-white tracking-wide">StockGPT Copilot</span>
              <span className="text-[9px] bg-blue-500/20 text-blue-400 px-1.5 py-0.5 rounded font-mono font-medium">Gemini</span>
            </div>
            <div className="text-[10px] font-mono text-slate-400 leading-none mt-1">
              {symbol} • {timeframe}
            </div>
          </div>
        </div>

        {/* Window action controls */}
        <div className="flex items-center gap-1">
          {onDockToBottom && (
            <button
              onClick={onDockToBottom}
              className="flex items-center gap-1 px-2 py-1 rounded text-[10px] font-mono font-semibold text-cyan-300 hover:text-white bg-cyan-950/40 hover:bg-cyan-900/60 border border-cyan-800/50 transition-colors"
              title="Dock Copilot below chart next to Positions & Tradebook"
            >
              <Dock size={12} />
              <span>Dock Below Chart</span>
            </button>
          )}

          <button
            onClick={onClose}
            className="p-1 rounded-md text-slate-400 hover:text-white hover:bg-slate-800 transition-colors"
            title="Close AI Copilot Window"
          >
            <X size={15} />
          </button>
        </div>
      </div>

      {/* Quick Context Summary Pill Bar */}
      {activeAnalysisData && (
        <div className="bg-dark-950/70 border-b border-slate-800/80 px-3 py-1 flex items-center justify-between text-[11px] font-mono shrink-0">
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
      <div className="flex-1 overflow-y-auto p-3 space-y-3 text-xs bg-dark-950/30">
        {messages.map((msg) => (
          <div
            key={msg.id}
            className={`flex flex-col ${
              msg.sender === 'user' ? 'items-end' : msg.sender === 'system' ? 'items-center' : 'items-start'
            }`}
          >
            {msg.sender === 'system' ? (
              <div className="text-[10px] font-mono text-slate-500 bg-dark-950/80 px-2.5 py-0.5 rounded-full border border-slate-800 my-0.5">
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

                {/* Interactive Chart Action Buttons for Patterns */}
                {msg.data?.patterns && msg.data.patterns.length > 0 && (
                  <div className="mt-2.5 pt-2 border-t border-slate-700/60 space-y-1.5">
                    <div className="text-[10px] uppercase font-mono tracking-wider text-slate-400 flex items-center justify-between font-semibold">
                      <span className="flex items-center gap-1 text-blue-400">
                        <Target size={11} />
                        Detected Patterns on Chart:
                      </span>
                      <span className="text-[9px] text-slate-500 font-normal lowercase">click to highlight (5s)</span>
                    </div>
                    <div className="flex flex-col gap-1.5">
                      {msg.data.patterns.slice(0, 3).map((pat, pIdx) => (
                        <button
                          key={pIdx}
                          onClick={() => onHighlightPattern?.(pat)}
                          className="flex flex-col text-left bg-slate-900/90 hover:bg-blue-900/40 text-blue-300 hover:text-white border border-blue-800/60 hover:border-blue-400 p-2 rounded-lg text-[11px] font-mono transition-all group shadow-sm"
                          title="Click to highlight this pattern on chart for 5 seconds"
                        >
                          <div className="flex items-center justify-between w-full">
                            <span className="flex items-center gap-1 font-bold text-white group-hover:text-amber-300">
                              <Zap size={11} className="text-amber-400 group-hover:scale-125 transition-transform" />
                              {pat.name} (₹{pat.price_level})
                            </span>
                            <span className="text-[9px] bg-blue-500/20 text-cyan-300 px-1.5 py-0.2 rounded font-sans font-medium">
                              Highlight on Chart
                            </span>
                          </div>
                          {(pat.time_range_ist || pat.time_start_formatted) && (
                            <span className="text-[10px] text-slate-400 mt-1 font-mono">
                              ⏱ {pat.time_range_ist || `From ${pat.time_start_formatted} to ${pat.time_end_formatted}`}
                            </span>
                          )}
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
                Evaluating EMA alignment, RSI momentum, and higher-timeframe confluence with Gemini.
              </p>
            </div>
          </div>
        )}
        <div ref={messagesEndRef} />
      </div>

      {/* Quick Suggestion Chips */}
      <div className="px-2 py-1.5 border-t border-slate-800 bg-dark-950/60 flex items-center gap-1.5 overflow-x-auto no-scrollbar shrink-0">
        {quickPrompts.map((qp, idx) => (
          <button
            key={idx}
            disabled={isLoading}
            onClick={() => handleSend(qp.query)}
            className="whitespace-nowrap px-2 py-0.5 rounded-full bg-dark-800 hover:bg-slate-700/80 border border-slate-700 text-[10px] font-mono text-slate-300 hover:text-white transition-colors disabled:opacity-50"
          >
            {qp.label}
          </button>
        ))}
      </div>

      {/* Input Bar */}
      <div className="p-2.5 border-t border-slate-800 bg-dark-800/90 shrink-0">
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
            className="w-full bg-dark-950 border border-slate-700 rounded-lg pl-3 pr-10 py-1.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500 disabled:opacity-50 font-sans"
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
