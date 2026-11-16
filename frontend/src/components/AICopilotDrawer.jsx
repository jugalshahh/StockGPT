import React, { useState, useRef, useEffect } from 'react';
import { Sparkles, X, Dock, Trash2 } from 'lucide-react';
import useCopilotChat from '../hooks/useCopilotChat';
import CopilotChatView from './copilot/CopilotChatView';

const clampWindow = (st) => {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const width = Math.min(Math.max(340, st.width || 440), vw - 20);
  const height = Math.min(Math.max(300, st.height || 560), vh - 20);
  const x = Math.min(Math.max(10, st.x ?? vw - width - 340), Math.max(10, vw - width - 10));
  const y = Math.min(Math.max(10, st.y ?? 70), Math.max(10, vh - height - 10));
  return { x, y, width, height };
};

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
  const chat = useCopilotChat({ symbol, timeframe, candles });
  const activeAnalysisData = chat.lastAnalysis;
  const [isMobile, setIsMobile] = useState(() => window.innerWidth < 640);

  // Floating window geometry state (position & size)
  const [windowState, setWindowState] = useState(() => {
    try {
      const saved = localStorage.getItem('stockgpt_copilot_window_state');
      if (saved) return clampWindow(JSON.parse(saved));
    } catch (e) {}
    // Default initial window: right side of viewport, floating
    const initW = 440;
    const initH = Math.min(580, window.innerHeight - 90);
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

  // Keep the window on-screen when the browser is resized; switch to sheet layout on phones
  useEffect(() => {
    const onResize = () => {
      setIsMobile(window.innerWidth < 640);
      setWindowState((prev) => clampWindow(prev));
    };
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  // Close on Escape
  useEffect(() => {
    if (!isOpen) return;
    const onKey = (e) => { if (e.key === 'Escape') onClose?.(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [isOpen, onClose]);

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

  if (!isOpen) return null;

  return (
    <div
      role="dialog"
      aria-label="StockGPT AI Copilot"
      style={isMobile ? { left: 0, top: 0, width: '100vw', height: '100dvh' } : {
        left: `${windowState.x}px`,
        top: `${windowState.y}px`,
        width: `${windowState.width}px`,
        height: `${windowState.height}px`
      }}
      className={`fixed z-50 flex flex-col bg-dark-900/95 backdrop-blur-2xl border border-blue-500/40 ${isMobile ? '' : 'rounded-xl'} shadow-2xl shadow-blue-950/50 overflow-hidden ${
        isDragging ? 'opacity-90 ring-2 ring-blue-500 shadow-blue-500/30' : ''
      }`}
    >
      {/* 4-Side & Corner Resize Handles */}
      {!isMobile && (<>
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
      </>)}

      {/* Draggable Title Header */}
      <div
        onMouseDown={isMobile ? undefined : handleDragStart}
        className="h-11 border-b border-slate-800 px-3 flex items-center justify-between shrink-0 bg-dark-800/90 cursor-move select-none"
      >
        <div className="flex items-center gap-2 pointer-events-none">
          <div className="w-6 h-6 rounded-lg bg-gradient-to-tr from-blue-600 to-indigo-500 flex items-center justify-center text-white shadow-md shadow-blue-900/40">
            <Sparkles size={13} />
          </div>
          <div>
            <div className="flex items-center gap-1.5 leading-none">
              <span className="font-bold text-xs text-white tracking-wide">StockGPT Copilot</span>
              <span className="text-[9px] bg-blue-500/20 text-blue-400 px-1.5 py-0.5 rounded font-mono font-medium">AI</span>
            </div>
            <div className="text-[10px] font-mono text-slate-400 leading-none mt-1">
              {symbol} • {timeframe}
            </div>
          </div>
        </div>

        {/* Window action controls */}
        <div className="flex items-center gap-1">
          <button
            onClick={chat.clear}
            className="p-1 rounded-md text-slate-400 hover:text-white hover:bg-slate-800 transition-colors"
            title="Clear conversation"
            aria-label="Clear conversation"
          >
            <Trash2 size={13} />
          </button>
          {onDockToBottom && !isMobile && (
            <button
              onClick={onDockToBottom}
              className="flex items-center gap-1 px-2 py-1 rounded text-[10px] font-mono font-semibold text-cyan-300 hover:text-white bg-cyan-950/40 hover:bg-cyan-900/60 border border-cyan-800/50 transition-colors"
              title="Dock Copilot below chart next to Positions & Tradebook"
            >
              <Dock size={12} />
              <span>Dock</span>
            </button>
          )}

          <button
            onClick={onClose}
            className="p-1 rounded-md text-slate-400 hover:text-white hover:bg-slate-800 transition-colors"
            title="Close (Esc)"
            aria-label="Close copilot"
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
              <span>Higher TF:</span>
              <strong className={activeAnalysisData.macro_multi_tf.macro_bias === 'BULLISH' ? 'text-emerald-400' : 'text-rose-400'}>
                {activeAnalysisData.macro_multi_tf.macro_bias}
              </strong>
            </div>
          )}
        </div>
      )}

      <CopilotChatView
        chat={chat}
        symbol={symbol}
        timeframe={timeframe}
        onHighlightPattern={onHighlightPattern}
      />
    </div>
  );
}
