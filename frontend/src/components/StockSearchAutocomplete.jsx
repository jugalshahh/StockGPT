import React, { useState, useEffect, useRef } from 'react';
import { Search, Loader2 } from 'lucide-react';
import { API_BASE_URL } from '../config';

export default function StockSearchAutocomplete({
  value = '',
  onChange,
  onSelect,
  placeholder = 'Search NSE stock (e.g. RELIANCE, MARUTI)',
  className = '',
  autoFocus = false,
  showDropdownDirectly = false
}) {
  const [query, setQuery] = useState(value);
  const [suggestions, setSuggestions] = useState([]);
  const [isOpen, setIsOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [selectedIndex, setSelectedIndex] = useState(-1);
  const wrapperRef = useRef(null);
  const inputRef = useRef(null);
  // Only open the dropdown for text the user typed (not on page load or after picking a result)
  const userTypedRef = useRef(false);
  const queryRef = useRef(value);

  // Sync internal query when the parent changes the value (e.g. clears it after adding a stock). The parent also
  // echoes back every letter the user types; that echo must not count as an outside change, or the "user is
  // typing" flag resets and the suggestions dropdown never opens.
  useEffect(() => {
    if (value === queryRef.current) return;
    userTypedRef.current = false;
    queryRef.current = value;
    setQuery(value);
  }, [value]);

  // Debounced fetch for recommendations
  useEffect(() => {
    const trimmed = query.trim();
    if (!trimmed) {
      setSuggestions([]);
      setIsOpen(false);
      return;
    }

    setLoading(true);
    const timer = setTimeout(async () => {
      try {
        const res = await fetch(`${API_BASE_URL}/api/market/search?q=${encodeURIComponent(trimmed)}&limit=10`);
        if (res.ok) {
          const data = await res.json();
          setSuggestions(data);
          setIsOpen(userTypedRef.current);
          setSelectedIndex(-1);
        }
      } catch (err) {
        console.error('Failed to fetch symbol suggestions:', err);
      } finally {
        setLoading(false);
      }
    }, 180); // Quick debounce for responsive typing experience

    return () => clearTimeout(timer);
  }, [query]);

  // Handle outside click to close dropdown
  useEffect(() => {
    const handleClickOutside = (e) => {
      if (wrapperRef.current && !wrapperRef.current.contains(e.target)) {
        setIsOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  const handleSelect = (item) => {
    userTypedRef.current = false;
    queryRef.current = item.symbol;
    setQuery(item.symbol);
    setIsOpen(false);
    if (onChange) onChange(item.symbol);
    if (onSelect) onSelect(item);
  };

  const handleKeyDown = (e) => {
    if (!isOpen || suggestions.length === 0) {
      if (e.key === 'Enter') {
        if (query.trim() && onSelect) {
          // "NIFTY 50" -> "NIFTY50": symbols never contain spaces
          const sym = query.trim().toUpperCase().replace(/\s+/g, '');
          userTypedRef.current = false;
          onSelect({ symbol: sym, name: sym });
        }
      }
      return;
    }

    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setSelectedIndex((prev) => (prev < suggestions.length - 1 ? prev + 1 : 0));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setSelectedIndex((prev) => (prev > 0 ? prev - 1 : suggestions.length - 1));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (selectedIndex >= 0 && selectedIndex < suggestions.length) {
        handleSelect(suggestions[selectedIndex]);
      } else if (suggestions.length > 0) {
        handleSelect(suggestions[0]);
      }
    } else if (e.key === 'Escape') {
      setIsOpen(false);
    }
  };

  return (
    <div ref={wrapperRef} className={`relative ${className}`}>
      <div className="relative flex items-center">
        <Search size={14} className="absolute left-2.5 text-slate-400 pointer-events-none" />
        <input
          ref={inputRef}
          type="text"
          value={query}
          autoFocus={autoFocus}
          placeholder={placeholder}
          onChange={(e) => {
            const val = e.target.value.toUpperCase();
            userTypedRef.current = true;
            queryRef.current = val;
            setQuery(val);
            if (onChange) onChange(val);
          }}
          onFocus={() => {
            if (suggestions.length > 0) setIsOpen(true);
          }}
          onKeyDown={handleKeyDown}
          className="w-full bg-dark-900 border border-slate-700 rounded-lg pl-8 pr-8 py-1.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500 uppercase font-mono tracking-wider transition-colors"
        />
        {loading && (
          <Loader2 size={13} className="absolute right-2.5 text-blue-400 animate-spin" />
        )}
      </div>

      {/* Autocomplete Dropdown List */}
      {isOpen && suggestions.length > 0 && (
        <div className="absolute left-0 right-0 top-full mt-1.5 bg-dark-900 border border-slate-700/80 rounded-lg shadow-2xl z-50 max-h-64 overflow-y-auto divide-y divide-slate-800/80 backdrop-blur-md">
          {suggestions.map((item, index) => {
            const isHighlighted = index === selectedIndex;
            return (
              <div
                key={item.symbol}
                onMouseEnter={() => setSelectedIndex(index)}
                onClick={() => handleSelect(item)}
                className={`px-3 py-2 cursor-pointer flex items-center justify-between text-left transition-colors ${
                  isHighlighted ? 'bg-blue-600/25 border-l-2 border-blue-500' : 'hover:bg-slate-800/60'
                }`}
              >
                <div className="flex flex-col min-w-0 pr-2">
                  <div className="flex items-center gap-2">
                    <span className="font-bold text-xs text-white font-mono tracking-wider">
                      {item.symbol}
                    </span>
                    <span className="text-[10px] px-1.5 py-0.2 rounded bg-slate-800 text-slate-400 border border-slate-700 font-mono">
                      {item.exchange || 'NSE'}
                    </span>
                  </div>
                  <span className="text-[11px] text-slate-400 truncate mt-0.5">
                    {item.name}
                  </span>
                </div>
                {item.type === 'INDEX' ? (
                  <div className="shrink-0 text-[10px] font-mono uppercase text-amber-400/90" title="Indices can be charted but not traded">
                    INDEX
                  </div>
                ) : (
                  <div className="shrink-0 text-[10px] text-slate-500 font-mono uppercase">
                    EQUITY
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
