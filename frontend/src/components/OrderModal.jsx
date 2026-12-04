import React, { useState, useMemo, useRef } from 'react';
import { X, ShieldAlert, ArrowUpRight, ArrowDownRight, Info } from 'lucide-react';
import { apiFetch } from '../api';

export default function OrderModal({
  isOpen,
  onClose,
  symbol,
  currentPrice = 1000,
  cashBalance = 1000000,
  defaultAction = 'BUY',
  initialProductType = 'CNC',
  initialQuantity = 10,
  userPositions = [],
  onOrderPlaced,
  marketOpen = true,
  misCutoffPassed = false,
}) {

  const [orderType, setOrderType] = useState(defaultAction); // BUY or SELL
  const [productType, setProductType] = useState(initialProductType); // CNC or MIS
  const [orderCategory, setOrderCategory] = useState('MARKET'); // MARKET | LIMIT | SL | SL-M
  const [variety, setVariety] = useState('REGULAR');             // REGULAR | AMO | GTT
  const [triggerPrice, setTriggerPrice] = useState('');
  const [quantity, setQuantity] = useState(initialQuantity);
  const [limitPrice, setLimitPrice] = useState(currentPrice);
  const [enableStoploss, setEnableStoploss] = useState(false);
  const [stoplossPrice, setStoplossPrice] = useState('');
  const [enableTarget, setEnableTarget] = useState(false);
  const [targetPrice, setTargetPrice] = useState('');
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  // Track if user has explicitly typed or touched the inputs
  const userEditedSlRef = useRef(false);
  const userEditedTgtRef = useRef(false);

  // Find user's holdings for this stock (if any)
  const currentHolding = useMemo(() => {
    return userPositions.find(
      (p) => p.symbol.toUpperCase() === symbol.toUpperCase() && p.product_type === productType
    );
  }, [userPositions, symbol, productType]);

  // Any holding across any product type for this symbol
  const anyHolding = useMemo(() => {
    return userPositions.find(
      (p) => p.symbol.toUpperCase() === symbol.toUpperCase() && p.quantity > 0
    );
  }, [userPositions, symbol]);

  // Initialize form when modal opens (ONLY when modal opens, do NOT overwrite while user is typing!)
  React.useEffect(() => {
    if (isOpen) {
      setOrderType(defaultAction);
      setProductType(initialProductType);
      setQuantity(initialQuantity);
      setLimitPrice(currentPrice);
      setTriggerPrice('');
      setVariety(marketOpen ? 'REGULAR' : 'AMO');
      setOrderCategory('MARKET');
      setErrorMsg('');
      userEditedSlRef.current = false;
      userEditedTgtRef.current = false;
      // Initialize with default reference only if empty
      setStoplossPrice((prev) => (prev !== '' ? prev : (Math.round(currentPrice * 0.98 * 100) / 100).toString()));
      setTargetPrice((prev) => (prev !== '' ? prev : (Math.round(currentPrice * 1.04 * 100) / 100).toString()));
    }
  }, [isOpen]);

  // When switching to SELL, if user has holding in the other product type, auto-switch to that holding's product
  const handleSwitchAction = (action) => {
    setOrderType(action);
    setErrorMsg('');
    if (action === 'SELL' && anyHolding) {
      setProductType(anyHolding.product_type);
      setQuantity(anyHolding.quantity);
    }
  };

  const isGtt = variety === 'GTT';
  const needsTrigger = isGtt || orderCategory === 'SL' || orderCategory === 'SL-M';
  const usesLimit = isGtt || orderCategory === 'LIMIT' || orderCategory === 'SL';
  const execPrice = usesLimit ? Number(limitPrice) : (orderCategory === 'SL-M' ? Number(triggerPrice) || currentPrice : currentPrice);
  const showBracket = orderType === 'BUY' && !isGtt && (orderCategory === 'MARKET' || orderCategory === 'LIMIT');
  const fmt = (v) => `₹${Number(v || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  const explain = (() => {
    const t = Number(triggerPrice);
    const l = Number(limitPrice);
    if (isGtt) return `GTT: stays active up to 1 year. When ${symbol} ${t > currentPrice ? 'rises to' : 'falls to'} ${fmt(t)}, a limit ${orderType.toLowerCase()} at ${fmt(l)} is placed.`;
    const amo = variety === 'AMO' ? ' It is queued as an After-Market Order and runs at the next open (09:15 IST).' : '';
    if (orderCategory === 'MARKET') return `Fills immediately at the market price (about ${fmt(currentPrice)}).${amo}`;
    if (orderCategory === 'LIMIT') return `${orderType === 'BUY' ? 'Buys' : 'Sells'} only at ${fmt(l)} or better. ${(orderType === 'BUY' ? currentPrice <= l : currentPrice >= l) ? 'The market is already there, so it fills now.' : 'It waits until the price reaches your limit; unfilled day orders expire at 15:30.'}${amo}`;
    if (orderCategory === 'SL') return `Stop-limit: when the price ${orderType === 'SELL' ? 'falls to' : 'rises to'} ${fmt(t)}, a limit order at ${fmt(l)} is placed (it may not fill if the price gaps past it).`;
    return `Stop-market (SL-M): when the price ${orderType === 'SELL' ? 'falls to' : 'rises to'} ${fmt(t)}, it sells at market - guaranteed exit, price not guaranteed.`;
  })();
  const turnover = Math.round(quantity * execPrice * 100) / 100;

  // Indian tax and charges calculation preview
  const estimatedCharges = useMemo(() => {
    let brokerage = 0.0;
    let stt = 0.0;
    let stampDuty = 0.0;

    if (productType === 'CNC') {
      brokerage = 0.0; // Zerodha Equity Delivery Brokerage is flat ₹0
      stt = Math.round(turnover * 0.001 * 100) / 100; // 0.1%
      stampDuty = orderType === 'BUY' ? Math.round(turnover * 0.00015 * 100) / 100 : 0.0; // 0.015%
    } else {
      brokerage = Math.min(20, Math.round(turnover * 0.0003 * 100) / 100); // 0.03% or ₹20
      stt = orderType === 'SELL' ? Math.round(turnover * 0.00025 * 100) / 100 : 0.0; // 0.025% on sell
      stampDuty = orderType === 'BUY' ? Math.round(turnover * 0.00003 * 100) / 100 : 0.0;
    }

    const exchangeCharges = Math.round(turnover * 0.0000307 * 100) / 100;   // NSE 0.00307%
    const sebiCharges = Math.round(turnover * 0.000001 * 100) / 100;
    const gst = Math.round((brokerage + exchangeCharges + sebiCharges) * 0.18 * 100) / 100;
    const totalCharges = Math.round((brokerage + stt + exchangeCharges + sebiCharges + stampDuty + gst) * 100) / 100;
    const totalAmount = orderType === 'BUY' ? turnover + totalCharges : turnover - totalCharges;

    return {
      turnover,
      brokerage,
      stt,
      exchangeCharges,
      gst,
      stampDuty,
      totalCharges,
      totalAmount: Math.round(totalAmount * 100) / 100,
    };
  }, [turnover, productType, orderType, execPrice]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setErrorMsg('');
    if (quantity <= 0) {
      setErrorMsg('Quantity must be greater than zero.');
      return;
    }
    if (orderType === 'BUY' && !isGtt && estimatedCharges.totalAmount > cashBalance) {
      setErrorMsg(`Insufficient virtual cash: Required ₹${estimatedCharges.totalAmount.toLocaleString('en-IN')}, Available ₹${cashBalance.toLocaleString('en-IN')}`);
      return;
    }
    if (needsTrigger && !(Number(triggerPrice) > 0)) {
      setErrorMsg('Enter a trigger price.');
      return;
    }

    setLoading(true);
    try {
      const payload = {
        symbol,
        quantity: Number(quantity),
        order_type: orderType,
        price: usesLimit ? Number(limitPrice) : null,
        product_type: isGtt ? 'CNC' : productType,
        category: isGtt ? 'LIMIT' : (orderCategory === 'SL-M' ? 'SL' : orderCategory),
        sl_market: orderCategory === 'SL-M',
        variety,
      };
      if (needsTrigger) payload.trigger_price = Number(triggerPrice);
      if (showBracket && enableStoploss && stoplossPrice) payload.trigger_price = Number(stoplossPrice);
      if (showBracket && enableTarget && targetPrice) payload.target_price = Number(targetPrice);

      const data = await apiFetch('/api/orders', { method: 'POST', body: payload });

      onOrderPlaced(data.order, data.message);
      onClose();
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setLoading(false);
    }
  };

  // Early return only after all hooks have run (rules of hooks)
  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 backdrop-blur-sm p-4">
      {/* Capped to the screen height: header + BUY/SELL stay put, the form scrolls, the submit button stays visible */}
      <div className="bg-dark-800 border border-slate-700 w-full max-w-md max-h-[calc(100dvh-2rem)] flex flex-col rounded-xl shadow-2xl overflow-hidden animate-in fade-in zoom-in-95 duration-150">
        {/* Header */}
        <div className="shrink-0 flex items-center justify-between px-5 py-3 border-b border-slate-700 bg-dark-900">
          <div>
            <div className="flex items-center gap-2">
              <span className="font-bold text-lg text-white">{symbol}</span>
              <span className="text-xs bg-slate-800 text-slate-300 px-2 py-0.5 rounded font-mono">NSE EQ</span>
            </div>
            <div className="text-xs text-slate-400 mt-0.5">
              Live LTP: <span className="font-semibold text-white">₹{currentPrice.toFixed(2)}</span>
            </div>
          </div>
          <button onClick={onClose} className="text-slate-400 hover:text-white p-1 rounded-lg hover:bg-slate-800">
            <X size={20} />
          </button>
        </div>

        {/* Action Toggle (BUY / SELL) */}
        <div className="shrink-0 grid grid-cols-2 p-2.5 bg-dark-900/50 gap-2 border-b border-slate-800">
          <button
            type="button"
            onClick={() => handleSwitchAction('BUY')}
            className={`py-2 rounded-lg font-semibold text-sm flex items-center justify-center gap-1.5 transition-all ${
              orderType === 'BUY'
                ? 'bg-trade-green text-white shadow-lg shadow-emerald-900/40'
                : 'text-slate-400 hover:text-white hover:bg-slate-800'
            }`}
          >
            <ArrowUpRight size={16} /> BUY
          </button>
          <button
            type="button"
            onClick={() => handleSwitchAction('SELL')}
            className={`py-2 rounded-lg font-semibold text-sm flex items-center justify-center gap-1.5 transition-all ${
              orderType === 'SELL'
                ? 'bg-trade-red text-white shadow-lg shadow-rose-900/40'
                : 'text-slate-400 hover:text-white hover:bg-slate-800'
            }`}
          >
            <ArrowDownRight size={16} /> SELL
          </button>
        </div>

        {/* Current Holding Banner if in SELL mode */}
        {orderType === 'SELL' && (
          <div className="shrink-0 px-5 pt-3 pb-0">
            {currentHolding ? (
              <div className="p-2.5 bg-blue-950/40 border border-blue-800/60 rounded-lg flex items-center justify-between text-xs">
                <div>
                  <span className="text-slate-400">Available to Sell: </span>
                  <span className="font-bold text-white font-mono">{currentHolding.quantity} Shares</span>
                  <span className="text-[10px] text-blue-400 ml-1.5 font-sans font-semibold">({currentHolding.product_type})</span>
                </div>
                <button
                  type="button"
                  onClick={() => setQuantity(currentHolding.quantity)}
                  className="px-2 py-0.5 bg-blue-600 hover:bg-blue-500 text-white rounded text-[11px] font-semibold"
                >
                  Sell All ({currentHolding.quantity})
                </button>
              </div>
            ) : anyHolding ? (
              <div className="p-2.5 bg-amber-950/40 border border-amber-800/60 rounded-lg flex items-center justify-between text-xs text-amber-300">
                <span>
                  You hold <strong>{anyHolding.quantity}</strong> shares in <strong>{anyHolding.product_type}</strong>.
                </span>
                <button
                  type="button"
                  onClick={() => {
                    setProductType(anyHolding.product_type);
                    setQuantity(anyHolding.quantity);
                  }}
                  className="px-2 py-0.5 bg-amber-600 hover:bg-amber-500 text-black font-semibold rounded text-[11px]"
                >
                  Switch to {anyHolding.product_type}
                </button>
              </div>
            ) : (
              <div className="p-2 bg-slate-900/60 border border-slate-800 rounded-lg text-xs text-slate-400">
                You currently hold 0 shares of {symbol}.
              </div>
            )}
          </div>
        )}

        <form onSubmit={handleSubmit} className="flex-1 min-h-0 overflow-y-auto overscroll-contain px-5 pt-4 pb-0 space-y-3">
          {errorMsg && (
            <div className="p-3 bg-rose-950/60 border border-rose-800 text-rose-300 text-xs rounded-lg flex items-start gap-2">
              <ShieldAlert size={16} className="shrink-0 mt-0.5" />
              <span>{errorMsg}</span>
            </div>
          )}

          {/* Variety: Regular / AMO / GTT */}
          <div>
            <div className="grid grid-cols-3 bg-dark-900 p-1 rounded-lg border border-slate-700">
              {[['REGULAR', 'Regular'], ['AMO', 'AMO'], ['GTT', 'GTT']].map(([v, l]) => (
                <button key={v} type="button" onClick={() => { setVariety(v); if (v === 'GTT') { setProductType('CNC'); setOrderCategory('LIMIT'); if (!triggerPrice) setTriggerPrice((Math.round(currentPrice * (orderType === 'BUY' ? 0.97 : 1.05) * 20) / 20).toFixed(2)); } if (v === 'AMO' && (orderCategory === 'SL' || orderCategory === 'SL-M')) setOrderCategory('MARKET'); }}
                  className={`py-1 text-xs rounded font-medium ${variety === v ? 'bg-slate-700 text-white' : 'text-slate-400'}`}
                  title={v === 'AMO' ? 'After-market order: queued while the market is closed, runs at 09:15' : v === 'GTT' ? 'Good-till-triggered: waits up to 1 year for a trigger price' : 'Regular day order'}>
                  {l}
                </button>
              ))}
            </div>
            {!marketOpen && variety === 'REGULAR' && (
              <p className="mt-1 text-[10px] text-amber-300">Market is closed - this will be placed as an After-Market Order (AMO) and run at 09:15.</p>
            )}
            {productType === 'MIS' && misCutoffPassed && orderType === 'BUY' && (
              <p className="mt-1 text-[10px] text-rose-300">After 15:20 new intraday (MIS) positions are blocked and open ones are squared off.</p>
            )}
          </div>

          {/* Product Type & Order Category Tabs */}
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-xs text-slate-400 block mb-1.5 font-medium">Product</label>
              <div className="grid grid-cols-2 bg-dark-900 p-1 rounded-lg border border-slate-700">
                <button
                  type="button"
                  onClick={() => setProductType('CNC')}
                  className={`py-1 text-xs rounded font-medium ${
                    productType === 'CNC' ? 'bg-slate-700 text-white' : 'text-slate-400'
                  }`}
                >
                  CNC (Delivery)
                </button>
                <button
                  type="button"
                  disabled={isGtt}
                  onClick={() => setProductType('MIS')}
                  className={`py-1 text-xs rounded font-medium disabled:opacity-40 ${
                    productType === 'MIS' ? 'bg-slate-700 text-white' : 'text-slate-400'
                  }`}
                >
                  MIS (Intraday)
                </button>
              </div>
            </div>

            <div>
              <label className="text-xs text-slate-400 block mb-1.5 font-medium">Order Type</label>
              <div className="grid grid-cols-4 bg-dark-900 p-1 rounded-lg border border-slate-700">
                {['MARKET', 'LIMIT', 'SL', 'SL-M'].map((c) => {
                  const off = isGtt ? c !== 'LIMIT' : (variety === 'AMO' && (c === 'SL' || c === 'SL-M'));
                  return (
                    <button key={c} type="button" disabled={off} onClick={() => { if (orderCategory === 'MARKET' && c !== 'MARKET') setLimitPrice(currentPrice); setOrderCategory(c); }}
                      className={`py-1 text-[10px] rounded font-medium disabled:opacity-30 ${orderCategory === c ? 'bg-slate-700 text-white' : 'text-slate-400'}`}
                      title={{ MARKET: 'Market', LIMIT: 'Limit', SL: 'Stop-loss limit', 'SL-M': 'Stop-loss market' }[c]}>
                      {c === 'MARKET' ? 'Mkt' : c === 'LIMIT' ? 'Limit' : c}
                    </button>
                  );
                })}
              </div>
            </div>
          </div>

          {/* Quantity and Price Inputs */}
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-xs text-slate-400 block mb-1.5 font-medium">Quantity (Shares)</label>
              <input
                type="number"
                min="1"
                value={quantity}
                onChange={(e) => setQuantity(Math.max(1, parseInt(e.target.value) || 1))}
                className="w-full bg-dark-900 border border-slate-700 rounded-lg px-3 py-2 text-white font-mono text-sm focus:outline-none focus:border-blue-500"
              />
              <div className="flex gap-1.5 mt-1.5">
                {[10, 25, 50, 100].map((q) => (
                  <button
                    key={q}
                    type="button"
                    onClick={() => setQuantity(q)}
                    className="text-[10px] bg-dark-900 border border-slate-800 text-slate-400 hover:text-white px-1.5 py-0.5 rounded"
                  >
                    +{q}
                  </button>
                ))}
              </div>
            </div>

            <div>
              <label className="text-xs text-slate-400 block mb-1.5 font-medium">
                {usesLimit ? 'Limit price (₹)' : 'Price (₹)'} {!usesLimit && <span className="text-slate-500 font-normal">(At Market)</span>}
              </label>
              <input
                type="number"
                step="0.05"
                disabled={!usesLimit}
                value={!usesLimit ? currentPrice.toFixed(2) : limitPrice}
                onChange={(e) => setLimitPrice(parseFloat(e.target.value) || currentPrice)}
                className={`w-full bg-dark-900 border border-slate-700 rounded-lg px-3 py-2 font-mono text-sm focus:outline-none focus:border-blue-500 ${
                  !usesLimit ? 'text-slate-500 bg-slate-900/50 cursor-not-allowed' : 'text-white'
                }`}
              />
            </div>
          </div>

          {needsTrigger && (
            <div>
              <label className="text-xs text-slate-400 block mb-1.5 font-medium">Trigger price (₹)</label>
              <input type="number" step="0.05" value={triggerPrice} onChange={(e) => setTriggerPrice(e.target.value)}
                placeholder={orderType === 'SELL' && !isGtt ? `below ${currentPrice.toFixed(2)}` : `e.g. ${currentPrice.toFixed(2)}`}
                className="w-full bg-dark-900 border border-amber-600/60 rounded-lg px-3 py-2 text-white font-mono text-sm focus:outline-none focus:border-amber-500" />
            </div>
          )}

          <p className="text-[11px] leading-relaxed text-slate-300 bg-blue-950/30 border border-blue-800/40 rounded-lg px-3 py-2">
            <Info size={12} className="inline mr-1 -mt-0.5 text-blue-400" />{explain}
          </p>

          {/* Zerodha-Style Stoploss & Target (GTT / Protection) */}
          {showBracket && <div className="bg-dark-900/90 border border-slate-700/80 rounded-lg p-3 space-y-3">
            <div className="flex items-center justify-between text-xs border-b border-slate-800 pb-2">
              <span className="font-semibold text-slate-300 flex items-center gap-1.5">
                <ShieldAlert size={14} className="text-amber-400" />
                Stoploss & Target (Risk Management)
              </span>
              <span className="text-[10px] text-slate-500 font-mono">Zerodha Style GTT</span>
            </div>

            <div className="grid grid-cols-2 gap-3">
              {/* Stoploss Option */}
              <div className={`p-2.5 rounded-lg border transition-all ${
                enableStoploss ? 'bg-rose-950/20 border-rose-800/80' : 'bg-dark-900 border-slate-800'
              }`}>
                <label className="flex items-center gap-2 cursor-pointer mb-2">
                  <input
                    type="checkbox"
                    checked={enableStoploss}
                    onChange={(e) => {
                      setEnableStoploss(e.target.checked);
                      if (e.target.checked && !stoplossPrice) {
                        setStoplossPrice((Math.round(execPrice * 0.98 * 100) / 100).toString());
                      }
                    }}
                    className="rounded border-slate-700 text-rose-500 focus:ring-rose-500 bg-dark-800"
                  />
                  <span className={`text-xs font-semibold ${enableStoploss ? 'text-rose-300' : 'text-slate-400'}`}>
                    Stoploss (SL)
                  </span>
                </label>
                {enableStoploss && (
                  <div>
                    <div className="text-[10px] text-slate-400 mb-1">Trigger Price (₹)</div>
                    <input
                      type="number"
                      step="0.05"
                      value={stoplossPrice}
                      onChange={(e) => {
                        userEditedSlRef.current = true;
                        setStoplossPrice(e.target.value);
                      }}
                      className="w-full bg-dark-800 border border-rose-800/60 rounded px-2 py-1 text-xs text-rose-200 font-mono focus:outline-none focus:border-rose-500"
                      placeholder="Enter custom SL price"
                    />
                    {Number(stoplossPrice) > 0 && (
                      <div className="text-[10px] text-rose-400/80 mt-1 font-mono">
                        Risk: ₹{Math.abs(Math.round((execPrice - Number(stoplossPrice)) * quantity * 100) / 100)} ({(((Number(stoplossPrice) - execPrice) / execPrice) * 100).toFixed(1)}%)
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Target Option */}
              <div className={`p-2.5 rounded-lg border transition-all ${
                enableTarget ? 'bg-emerald-950/20 border-emerald-800/80' : 'bg-dark-900 border-slate-800'
              }`}>
                <label className="flex items-center gap-2 cursor-pointer mb-2">
                  <input
                    type="checkbox"
                    checked={enableTarget}
                    onChange={(e) => {
                      setEnableTarget(e.target.checked);
                      if (e.target.checked && !targetPrice) {
                        setTargetPrice((Math.round(execPrice * 1.04 * 100) / 100).toString());
                      }
                    }}
                    className="rounded border-slate-700 text-emerald-500 focus:ring-emerald-500 bg-dark-800"
                  />
                  <span className={`text-xs font-semibold ${enableTarget ? 'text-emerald-300' : 'text-slate-400'}`}>
                    Target (Profit)
                  </span>
                </label>
                {enableTarget && (
                  <div>
                    <div className="text-[10px] text-slate-400 mb-1">Target Price (₹)</div>
                    <input
                      type="number"
                      step="0.05"
                      value={targetPrice}
                      onChange={(e) => {
                        userEditedTgtRef.current = true;
                        setTargetPrice(e.target.value);
                      }}
                      className="w-full bg-dark-800 border border-emerald-800/60 rounded px-2 py-1 text-xs text-emerald-200 font-mono focus:outline-none focus:border-emerald-500"
                      placeholder="Enter custom Target price"
                    />
                    {Number(targetPrice) > 0 && (
                      <div className="text-[10px] text-emerald-400/80 mt-1 font-mono">
                        Reward: ₹{Math.abs(Math.round((Number(targetPrice) - execPrice) * quantity * 100) / 100)} ({(((Number(targetPrice) - execPrice) / execPrice) * 100).toFixed(1)}%)
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>}

          {/* Indian Charges & Tax Preview Breakdown */}
          <div className="bg-dark-900/70 border border-slate-800 rounded-lg p-3 text-xs space-y-1.5">
            <div className="flex justify-between text-slate-400">
              <span>Gross Turnover:</span>
              <span className="font-mono text-white">₹{estimatedCharges.turnover.toLocaleString('en-IN', { minimumFractionDigits: 2 })}</span>
            </div>
            <div className="flex justify-between text-slate-400">
              <span>STT (0.1%):</span>
              <span className="font-mono text-white">₹{estimatedCharges.stt.toFixed(2)}</span>
            </div>
            <div className="flex justify-between text-slate-400">
              <span>Brokerage + GST:</span>
              <span className="font-mono text-white">₹{(estimatedCharges.brokerage + estimatedCharges.gst).toFixed(2)}</span>
            </div>
            <div className="flex justify-between text-slate-400">
              <span>Exchange & Stamp Duty:</span>
              <span className="font-mono text-white">₹{(estimatedCharges.exchangeCharges + estimatedCharges.stampDuty).toFixed(2)}</span>
            </div>
            {orderType === 'SELL' && productType === 'CNC' && (
              <div className="flex justify-between text-slate-500 text-[10px]">
                <span>DP charge (settled holdings, once per stock per day):</span>
                <span className="font-mono">₹15.34</span>
              </div>
            )}
            <div className="border-t border-slate-800 pt-1.5 flex justify-between font-semibold">
              <span className="text-slate-300">Total {orderType === 'BUY' ? 'Payable' : 'Receivable'}:</span>
              <span className={`font-mono text-sm ${orderType === 'BUY' ? 'text-emerald-400' : 'text-blue-400'}`}>
                ₹{estimatedCharges.totalAmount.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
              </span>
            </div>
          </div>

          {/* Submit Button (sticks to the bottom of the box while the form scrolls) */}
          <div className="sticky bottom-0 -mx-5 px-5 pt-2 pb-4 bg-slate-900">
          <button
            type="submit"
            disabled={loading}
            className={`w-full py-3 rounded-lg font-bold text-sm tracking-wide transition-all shadow-lg ${
              orderType === 'BUY'
                ? 'bg-trade-green hover:bg-emerald-600 text-white shadow-emerald-950/60'
                : 'bg-trade-red hover:bg-rose-600 text-white shadow-rose-950/60'
            } ${loading ? 'opacity-50 cursor-not-allowed' : ''}`}
          >
            {loading ? 'PLACING ORDER...' : `${isGtt ? 'CREATE GTT · ' : variety === 'AMO' ? 'PLACE AMO · ' : ''}${orderType} ${quantity} ${symbol}${orderCategory === 'MARKET' && !isGtt ? ' @ MARKET' : ` @ ₹${(execPrice || 0).toFixed(2)}`}`}
          </button>
          </div>
        </form>
      </div>
    </div>
  );
}
