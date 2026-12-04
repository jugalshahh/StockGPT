import React, { useState, useEffect, useMemo } from 'react';
import {
  Search,
  Plus,
  Trash2,
  TrendingUp,
  TrendingDown,
  GripVertical,
  ChevronDown,
  Edit2,
  Check,
  FolderPlus,
  X
} from 'lucide-react';
import StockSearchAutocomplete from './StockSearchAutocomplete';
import { API_BASE_URL } from '../config';

const DEFAULT_WATCHLISTS = [
  {
    id: 'default',
    name: 'Main Watchlist',
    symbols: ['RELIANCE', 'TCS', 'HDFCBANK', 'INFY', 'ICICIBANK', 'MARUTI', 'SBIN', 'BHARTIARTL', 'ITC', 'LT']
  }
];

function Watchlist({
  activeSymbol = 'RELIANCE',
  onSelectSymbol,
  ticks = {},
  backendWatchlist = [],
  onSymbolsChange,
}) {
  // Load watchlists from localStorage or initialize with defaults
  const [watchlists, setWatchlists] = useState(() => {
    try {
      const saved = localStorage.getItem('trading_watchlists');
      if (saved) {
        const parsed = JSON.parse(saved);
        if (Array.isArray(parsed) && parsed.length > 0) return parsed;
      }
    } catch (e) {
      console.error('Error loading watchlists:', e);
    }
    return DEFAULT_WATCHLISTS;
  });

  const [activeWatchlistId, setActiveWatchlistId] = useState(() => {
    try {
      const savedId = localStorage.getItem('active_watchlist_id');
      if (savedId) return savedId;
    } catch (e) {}
    return 'default';
  });

  const [isEditingName, setIsEditingName] = useState(false);
  const [editedName, setEditedName] = useState('');
  const [isDropdownOpen, setIsDropdownOpen] = useState(false);
  const [newWatchlistModal, setNewWatchlistModal] = useState(false);
  const [newWatchlistTitle, setNewWatchlistTitle] = useState('');
  const [newSymbolInput, setNewSymbolInput] = useState('');
  const [searchTerm, setSearchTerm] = useState('');

  // Drag and drop state
  const [draggedIndex, setDraggedIndex] = useState(null);
  const [dragOverIndex, setDragOverIndex] = useState(null);

  // Sync if backend watchlist has symbols and user has never saved before
  useEffect(() => {
    if (backendWatchlist && backendWatchlist.length > 0) {
      setWatchlists((prev) => {
        const defaultWl = prev.find((w) => w.id === 'default');
        if (defaultWl && defaultWl.symbols.length === DEFAULT_WATCHLISTS[0].symbols.length) {
          const backendSymbols = backendWatchlist.map((b) => b.symbol);
          const merged = Array.from(new Set([...backendSymbols, ...defaultWl.symbols]));
          const updated = prev.map((w) => (w.id === 'default' ? { ...w, symbols: merged } : w));
          localStorage.setItem('trading_watchlists', JSON.stringify(updated));
          return updated;
        }
        return prev;
      });
    }
  }, [backendWatchlist]);

  // Persist watchlists
  const persistWatchlists = (newLists) => {
    setWatchlists(newLists);
    try {
      localStorage.setItem('trading_watchlists', JSON.stringify(newLists));
    } catch (e) {
      console.error('Failed to save watchlists:', e);
    }
  };

  const currentWatchlist = watchlists.find((w) => w.id === activeWatchlistId) || watchlists[0] || { id: 'default', name: 'Main Watchlist', symbols: [] };

  // Create new watchlist
  const handleCreateWatchlist = (e) => {
    if (e) e.preventDefault();
    const title = newWatchlistTitle.trim() || `Watchlist ${watchlists.length + 1}`;
    const newId = 'wl_' + Date.now();
    const newList = {
      id: newId,
      name: title,
      symbols: ['RELIANCE', 'TCS', 'INFY']
    };
    const updated = [...watchlists, newList];
    persistWatchlists(updated);
    setActiveWatchlistId(newId);
    try {
      localStorage.setItem('active_watchlist_id', newId);
    } catch (e) {}
    setNewWatchlistTitle('');
    setNewWatchlistModal(false);
    setIsDropdownOpen(false);
  };

  // Delete watchlist
  const handleDeleteWatchlist = (id, e) => {
    if (e) e.stopPropagation();
    if (watchlists.length <= 1) {
      alert('You must keep at least one watchlist.');
      return;
    }
    if (window.confirm('Are you sure you want to delete this watchlist?')) {
      const updated = watchlists.filter((w) => w.id !== id);
      persistWatchlists(updated);
      if (activeWatchlistId === id) {
        const nextId = updated[0].id;
        setActiveWatchlistId(nextId);
        try {
          localStorage.setItem('active_watchlist_id', nextId);
        } catch (e) {}
      }
    }
  };

  // Rename current watchlist
  const handleSaveName = () => {
    if (!editedName.trim()) {
      setIsEditingName(false);
      return;
    }
    const updated = watchlists.map((w) =>
      w.id === currentWatchlist.id ? { ...w, name: editedName.trim() } : w
    );
    persistWatchlists(updated);
    setIsEditingName(false);
  };

  // Add symbol to current watchlist
  const handleAddSymbol = (sym) => {
    if (!sym) return;
    const cleanSym = sym.trim().toUpperCase();
    if (!currentWatchlist.symbols.includes(cleanSym)) {
      const updatedSymbols = [cleanSym, ...currentWatchlist.symbols];
      const updated = watchlists.map((w) =>
        w.id === currentWatchlist.id ? { ...w, symbols: updatedSymbols } : w
      );
      persistWatchlists(updated);
    }
    setNewSymbolInput('');
  };

  // Remove symbol from current watchlist
  const handleRemoveSymbol = (sym, e) => {
    if (e) e.stopPropagation();
    const updatedSymbols = currentWatchlist.symbols.filter((s) => s !== sym);
    const updated = watchlists.map((w) =>
      w.id === currentWatchlist.id ? { ...w, symbols: updatedSymbols } : w
    );
    persistWatchlists(updated);
  };

  // Drag and Drop reordering
  const handleDragStart = (index, e) => {
    setDraggedIndex(index);
    e.dataTransfer.effectAllowed = 'move';
  };

  const handleDragOver = (index, e) => {
    e.preventDefault();
    if (draggedIndex === null || draggedIndex === index) return;
    setDragOverIndex(index);
  };

  const handleDragLeave = () => {
    setDragOverIndex(null);
  };

  const handleDrop = (index, e) => {
    e.preventDefault();
    if (draggedIndex === null || draggedIndex === index) {
      setDraggedIndex(null);
      setDragOverIndex(null);
      return;
    }

    const newSymbols = [...currentWatchlist.symbols];
    const [movedItem] = newSymbols.splice(draggedIndex, 1);
    newSymbols.splice(index, 0, movedItem);

    const updated = watchlists.map((w) =>
      w.id === currentWatchlist.id ? { ...w, symbols: newSymbols } : w
    );
    persistWatchlists(updated);
    setDraggedIndex(null);
    setDragOverIndex(null);
  };

  const handleDragEnd = () => {
    setDraggedIndex(null);
    setDragOverIndex(null);
  };

  // Last-known quotes (closing prices when the market is shut, or symbols the socket hasn't ticked yet)
  const [fallbackQuotes, setFallbackQuotes] = useState({});
  const backendQuotes = useMemo(() => {
    const map = {};
    (backendWatchlist || []).forEach((w) => { if (w && w.symbol && w.ltp) map[w.symbol] = w; });
    return map;
  }, [backendWatchlist]);

  const symbolsKey = currentWatchlist.symbols.join(',');
  // Tell the app which symbols this list shows, so the live feed streams them too (not only the server-side
  // default watchlist). Without this, stocks you add yourself got one price and then never updated.
  useEffect(() => {
    if (onSymbolsChange) onSymbolsChange(currentWatchlist.symbols);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [symbolsKey]);
  useEffect(() => {
    const missing = currentWatchlist.symbols.filter(
      (sym) => !ticks[sym]?.ltp && !backendQuotes[sym] && !fallbackQuotes[sym]
    );
    if (!missing.length) return;
    let cancelled = false;
    Promise.all(
      missing.slice(0, 25).map((sym) =>
        fetch(`${API_BASE_URL}/api/market/quote/${encodeURIComponent(sym)}`)
          .then((r) => (r.ok ? r.json() : null))
          .then((q) => (q && q.ltp ? [sym, q] : null))
          .catch(() => null)
      )
    ).then((results) => {
      if (cancelled) return;
      const found = Object.fromEntries(results.filter(Boolean));
      if (Object.keys(found).length) setFallbackQuotes((prev) => ({ ...prev, ...found }));
    });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [symbolsKey, backendQuotes]);

  const quoteFor = (sym) => (ticks[sym]?.ltp ? ticks[sym] : backendQuotes[sym] || fallbackQuotes[sym] || {});

  // Filter symbols by search term
  const filteredSymbols = currentWatchlist.symbols.filter((sym) =>
    sym.toLowerCase().includes(searchTerm.toLowerCase())
  );

  return (
    <div className="flex flex-col h-full bg-dark-800 select-none">
      {/* Header: Watchlist Switcher & Rename */}
      <div className="p-3 border-b border-slate-800 space-y-2">
        <div className="flex items-center justify-between relative">
          {/* Watchlist Name or Edit Input */}
          {isEditingName ? (
            <div className="flex items-center gap-1 flex-1 mr-2">
              <input
                type="text"
                value={editedName}
                autoFocus
                onChange={(e) => setEditedName(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') handleSaveName();
                  if (e.key === 'Escape') setIsEditingName(false);
                }}
                className="bg-dark-900 border border-blue-500 rounded px-2 py-0.5 text-xs text-white font-bold w-full focus:outline-none"
              />
              <button
                onClick={handleSaveName}
                className="p-1 hover:bg-slate-700 text-emerald-400 rounded"
                title="Save name"
              >
                <Check size={14} />
              </button>
              <button
                onClick={() => setIsEditingName(false)}
                className="p-1 hover:bg-slate-700 text-slate-400 rounded"
                title="Cancel"
              >
                <X size={14} />
              </button>
            </div>
          ) : (
            <div className="flex items-center gap-1.5 flex-1 min-w-0">
              <button
                onClick={() => setIsDropdownOpen(!isDropdownOpen)}
                className="flex items-center gap-1.5 text-xs font-bold text-white uppercase tracking-wider hover:text-blue-400 transition-colors truncate"
              >
                <span className="truncate">{currentWatchlist.name}</span>
                <ChevronDown size={14} className="shrink-0 text-slate-400" />
              </button>
              <button
                onClick={() => {
                  setEditedName(currentWatchlist.name);
                  setIsEditingName(true);
                }}
                className="p-1 text-slate-500 hover:text-slate-300 rounded hover:bg-slate-800 transition-colors"
                title="Rename Watchlist"
              >
                <Edit2 size={12} />
              </button>
            </div>
          )}

          <div className="flex items-center gap-1 shrink-0">
            <span className="text-[11px] font-mono text-slate-500">
              {currentWatchlist.symbols.length} STOCKS
            </span>
            <button
              onClick={() => setNewWatchlistModal(true)}
              className="p-1 text-slate-400 hover:text-white hover:bg-slate-700 rounded transition-colors ml-1"
              title="Create New Watchlist"
            >
              <FolderPlus size={15} />
            </button>
          </div>

          {/* Watchlists Switcher Dropdown */}
          {isDropdownOpen && (
            <div className="absolute left-0 top-full mt-2 w-64 bg-dark-900 border border-slate-700 rounded-lg shadow-2xl z-50 py-1 divide-y divide-slate-800">
              <div className="px-3 py-1.5 text-[10px] uppercase font-bold tracking-wider text-slate-500">
                Your Watchlists
              </div>
              <div className="max-h-48 overflow-y-auto">
                {watchlists.map((wl) => (
                  <div
                    key={wl.id}
                    onClick={() => {
                      setActiveWatchlistId(wl.id);
                      try {
                        localStorage.setItem('active_watchlist_id', wl.id);
                      } catch (e) {}
                      setIsDropdownOpen(false);
                    }}
                    className={`px-3 py-2 text-xs flex items-center justify-between cursor-pointer hover:bg-slate-800/70 transition-colors ${
                      wl.id === currentWatchlist.id ? 'bg-blue-600/20 text-blue-400 font-semibold' : 'text-slate-300'
                    }`}
                  >
                    <span className="truncate">{wl.name}</span>
                    <div className="flex items-center gap-2">
                      <span className="text-[10px] font-mono text-slate-500">{wl.symbols.length}</span>
                      {watchlists.length > 1 && (
                        <button
                          onClick={(e) => handleDeleteWatchlist(wl.id, e)}
                          className="text-slate-500 hover:text-rose-400 p-0.5 rounded"
                          title="Delete Watchlist"
                        >
                          <Trash2 size={12} />
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
              <div className="p-1.5">
                <button
                  onClick={() => {
                    setIsDropdownOpen(false);
                    setNewWatchlistModal(true);
                  }}
                  className="w-full flex items-center justify-center gap-1.5 py-1.5 bg-blue-600/20 hover:bg-blue-600/30 text-blue-400 rounded text-xs font-semibold transition-colors"
                >
                  <Plus size={14} /> New Watchlist
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Add Symbol Input with Autocomplete */}
        <div className="flex gap-1.5 items-center">
          <StockSearchAutocomplete
            value={newSymbolInput}
            onChange={setNewSymbolInput}
            onSelect={(item) => handleAddSymbol(item.symbol)}
            placeholder="Add stock or index (e.g. NIFTY 50)..."
            className="flex-1"
          />
          <button
            onClick={() => handleAddSymbol(newSymbolInput)}
            className="bg-blue-600 hover:bg-blue-500 text-white p-1.5 rounded-lg shrink-0 h-[30px] w-[30px] flex items-center justify-center transition-colors"
            title="Add to Watchlist"
          >
            <Plus size={16} />
          </button>
        </div>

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

      {/* Stocks List with Drag-and-Drop Reordering */}
      <div className="flex-1 overflow-y-auto divide-y divide-slate-800/60">
        {filteredSymbols.length === 0 ? (
          <div className="p-6 text-center text-xs text-slate-500">
            No stocks found in this watchlist.
          </div>
        ) : (
          filteredSymbols.map((sym, index) => {
            const tick = quoteFor(sym);
            const ltp = tick.ltp;
            const change = tick.change;
            const changePct = tick.change_percent;
            const isPositive = (change || 0) >= 0;
            const isSelected = sym === activeSymbol;
            const isDragging = draggedIndex === index;
            const isOver = dragOverIndex === index;

            return (
              <div
                key={sym}
                draggable
                onDragStart={(e) => handleDragStart(index, e)}
                onDragOver={(e) => handleDragOver(index, e)}
                onDragLeave={handleDragLeave}
                onDrop={(e) => handleDrop(index, e)}
                onDragEnd={handleDragEnd}
                onClick={() => onSelectSymbol(sym)}
                className={`p-2.5 cursor-pointer flex items-center justify-between group transition-all ${
                  isSelected ? 'bg-slate-800/90 border-r-2 border-blue-500' : 'hover:bg-slate-800/40'
                } ${isDragging ? 'opacity-30 bg-slate-900 border border-dashed border-blue-500' : ''} ${
                  isOver ? 'border-t-2 border-blue-400 bg-blue-950/20' : ''
                }`}
              >
                {/* Drag Handle & Symbol */}
                <div className="flex items-center gap-1.5 min-w-0 pr-2">
                  <div
                    className="text-slate-600 group-hover:text-slate-400 cursor-grab active:cursor-grabbing p-0.5"
                    title="Drag to reorder"
                  >
                    <GripVertical size={13} />
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className={`font-bold text-xs ${isSelected ? 'text-blue-400' : 'text-white'}`}>
                        {sym}
                      </span>
                      {tick.is_index
                        ? <span className="text-[9px] text-amber-400/90 font-mono" title="Index: chart only, can't be traded">INDEX</span>
                        : <span className="text-[9px] text-slate-500 font-mono">NSE</span>}
                    </div>
                  </div>
                </div>

                {/* Price & Change */}
                <div className="text-right shrink-0 flex items-center gap-2">
                  <div>
                    <div className="font-mono text-xs font-semibold text-white">
                      {tick.price_unavailable ? <span className="text-slate-500" title="Live price unavailable (symbol may be delisted or renamed)">N/A</span> : `₹${ltp ? Number(ltp).toFixed(2) : '---'}`}
                    </div>
                    {ltp && !tick.price_unavailable && (
                      <div className={`text-[10px] font-mono flex items-center justify-end gap-0.5 ${
                        isPositive ? 'text-trade-green' : 'text-trade-red'
                      }`}>
                        {isPositive ? <TrendingUp size={10} /> : <TrendingDown size={10} />}
                        <span>{isPositive ? '+' : ''}{change ? Number(change).toFixed(2) : '0.00'}</span>
                        <span>({isPositive ? '+' : ''}{changePct ? Number(changePct).toFixed(2) : '0.00'}%)</span>
                      </div>
                    )}
                  </div>

                  {/* Remove button */}
                  <button
                    type="button"
                    onClick={(e) => handleRemoveSymbol(sym, e)}
                    className="opacity-0 group-hover:opacity-100 text-slate-500 hover:text-rose-400 p-1 rounded transition-opacity"
                    title="Remove from Watchlist"
                  >
                    <Trash2 size={13} />
                  </button>
                </div>
              </div>
            );
          })
        )}
      </div>

      {/* Modal: Create New Watchlist */}
      {newWatchlistModal && (
        <div className="fixed inset-0 bg-black/60 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="bg-dark-900 border border-slate-700 rounded-xl p-5 w-full max-w-sm shadow-2xl">
            <h3 className="text-sm font-bold text-white mb-3">Create New Watchlist</h3>
            <form onSubmit={handleCreateWatchlist} className="space-y-4">
              <input
                type="text"
                autoFocus
                placeholder="Watchlist Name (e.g. Banking, IT Stocks)"
                value={newWatchlistTitle}
                onChange={(e) => setNewWatchlistTitle(e.target.value)}
                className="w-full bg-dark-800 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500"
              />
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setNewWatchlistModal(false)}
                  className="px-3 py-1.5 text-xs text-slate-400 hover:text-white rounded-lg hover:bg-slate-800"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="px-4 py-1.5 text-xs bg-blue-600 hover:bg-blue-500 text-white font-semibold rounded-lg shadow-md"
                >
                  Create
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

export default React.memo(Watchlist);
