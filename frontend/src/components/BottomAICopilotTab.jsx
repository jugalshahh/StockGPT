import React from 'react';
import { Trash2 } from 'lucide-react';
import useCopilotChat from '../hooks/useCopilotChat';
import CopilotChatView from './copilot/CopilotChatView';

const biasClass = (bias) =>
  bias === 'BULLISH'
    ? 'bg-emerald-950/80 text-emerald-400 border border-emerald-800/60'
    : bias === 'BEARISH'
    ? 'bg-rose-950/80 text-rose-400 border border-rose-800/60'
    : 'bg-amber-950/80 text-amber-400 border border-amber-800/60';

export default function BottomAICopilotTab({ symbol, timeframe, candles, onHighlightPattern }) {
  const chat = useCopilotChat({ symbol, timeframe, candles });
  const analysis = chat.lastAnalysis;

  return (
    <div className="flex flex-col h-full bg-dark-900 overflow-hidden select-text">
      <div className="px-3 py-1.5 bg-dark-950/80 border-b border-slate-800 flex items-center gap-2 text-[11px] font-mono shrink-0">
        <span className="text-slate-400">
          Context: <strong className="text-white">{symbol} · {timeframe}</strong>
        </span>
        {analysis?.trend_bias && (
          <span className={`px-1.5 rounded text-[10px] font-bold ${biasClass(analysis.trend_bias)}`}>{analysis.trend_bias}</span>
        )}
        {analysis?.rsi != null && <span className="text-slate-500">RSI <span className="text-slate-300">{analysis.rsi}</span></span>}
        {analysis?.macro_multi_tf?.macro_bias && (
          <span className="text-slate-500">
            Higher TF{' '}
            <span className={analysis.macro_multi_tf.macro_bias === 'BULLISH' ? 'text-emerald-400' : 'text-rose-400'}>
              {analysis.macro_multi_tf.macro_bias}
            </span>
          </span>
        )}
        <button
          onClick={chat.clear}
          className="ml-auto p-1 rounded text-slate-500 hover:text-white hover:bg-slate-800 transition-colors"
          title="Clear conversation"
          aria-label="Clear conversation"
        >
          <Trash2 size={12} />
        </button>
      </div>

      <CopilotChatView
        chat={chat}
        symbol={symbol}
        timeframe={timeframe}
        onHighlightPattern={onHighlightPattern}
        compact
      />
    </div>
  );
}
