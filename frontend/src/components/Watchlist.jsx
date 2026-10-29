import React, { useState } from 'react';
import { Search, Plus, Trash2, TrendingUp, TrendingDown } from 'lucide-react';
import StockSearchAutocomplete from './StockSearchAutocomplete';

export default function Watchlist({
  watchlist = [],
  activeSymbol = 'RELIANCE',
  onSelectSymbol,
  onAddSymbol,
  onRemoveSymbol,
  ticks = {}
}) {
  const [newSymbolInput, setNewSymbolInput] = useState('');
  const [searchTerm, setSearchTerm] = useState('');

  const handleAdd = (e) => {
    if (e && e.preventDefault) e.preventDefault();
    if (!newSymbolInput.trim()) return;
    onAddSymbol(newSymbolInput.trim().toUpperCase());
    setNewSymbolInput('');
  };

  const handleAutocompleteSelect = (item) => {
    if (item && item.symbol) {
      onAddSymbol(item.symbol.toUpperCase());
      setNewSymbolInput('');
    }
  };

  const filtered = watchlist.filter((item) =>
    item.symbol.toLowerCase().includes(searchTerm.toLowerCase()) ||
    (item.name && item.name.toLowerCase().includes(searchTerm.toLowerCase()))
  );

  return (
    <div className="flex flex-col h-full bg-dark-800 border-r border-slate-800 w-80 shrink-0">
      {/* Header & Search */}
      <div className="p-3 border-b border-slate-800 space-y-2">
        <div className="flex items-center justify-between">
          <span className="text-xs font-bold uppercase tracking-wider text-slate-400">NSE Watchlist</span>
          <span className="text-[11px] font-mono text-slate-500">{watchlist.length} STOCKS</span>
        </div>

        {/* Add Symbol Input with Autocomplete */}
        <form onSubmit={handleAdd} className="flex gap-1.5 items-center">
          <StockSearchAutocomplete
            value={newSymbolInput}
            onChange={setNewSymbolInput}
            onSelect={handleAutocompleteSelect}
            placeholder="Search & Add NSE Stock..."
            className="flex-1"
          />
          <button
            type="submit"
            className="bg-blue-600 hover:bg-blue-500 text-white p-1.5 rounded-lg shrink-0 h-[30px] w-[30px] flex items-center justify-center transition-colors"
            title="Add to Watchlist"
          >
            <Plus size={16} />
          </button>
        </form>

        {/* Filter input */}
        <div className="relative">
          <Search size={14} className="absolute left-2.5 top-2.5 text-slate-500" />
          <input
            type="text"
            placeholder="Filter list..."
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="w-full bg-dark-900/60 border border-slate-800 rounded-lg pl-8 pr-2.5 py-1 text-xs text-slate-300 placeholder-slate-600 focus:outline-none"
          />
        </div>
      </div>

      {/* Stocks List */}
      <div className="flex-1 overflow-y-auto divide-y divide-slate-800/60">
        {filtered.map((item) => {
          const tick = ticks[item.symbol];
          const ltp = tick ? tick.ltp : item.ltp;
          const change = tick ? tick.change : item.change;
          const changePct = tick ? tick.change_percent : item.change_percent;
          const isPositive = change >= 0;
          const isSelected = item.symbol === activeSymbol;

          return (
            <div
              key={item.id || item.symbol}
              onClick={() => onSelectSymbol(item.symbol)}
              className={`p-3 cursor-pointer flex items-center justify-between group transition-colors ${
                isSelected ? 'bg-slate-800/80 border-l-2 border-blue-500' : 'hover:bg-slate-800/40'
              }`}
            >
              <div>
                <div className="flex items-center gap-1.5">
                  <span className={`font-bold text-sm ${isSelected ? 'text-blue-400' : 'text-white'}`}>
                    {item.symbol}
                  </span>
                  <span className="text-[10px] text-slate-500 font-mono">NSE</span>
                </div>
                <div className="text-[11px] text-slate-400 truncate max-w-[130px]">
                  {item.name || item.symbol}
                </div>
              </div>

              <div className="text-right">
                <div className="font-mono text-sm font-semibold text-white">
                  ₹{ltp ? Number(ltp).toFixed(2) : '0.00'}
                </div>
                <div className={`text-xs font-mono flex items-center justify-end gap-0.5 ${
                  isPositive ? 'text-trade-green' : 'text-trade-red'
                }`}>
                  {isPositive ? <TrendingUp size={11} /> : <TrendingDown size={11} />}
                  <span>{isPositive ? '+' : ''}{change ? Number(change).toFixed(2) : '0.00'}</span>
                  <span>({isPositive ? '+' : ''}{changePct ? Number(changePct).toFixed(2) : '0.00'}%)</span>
                </div>
              </div>

              {/* Remove button visible on hover */}
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  onRemoveSymbol(item.id);
                }}
                className="opacity-0 group-hover:opacity-100 text-slate-500 hover:text-rose-400 ml-2 p-1 rounded transition-opacity"
                title="Remove"
              >
                <Trash2 size={13} />
              </button>
            </div>
          );
        })}
      </div>
    </div>
  );
}
