import React, { useState, useMemo, useRef } from 'react';
import { X, ShieldAlert, ArrowUpRight, ArrowDownRight, Info } from 'lucide-react';
import { API_BASE_URL } from '../config';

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
  username = 'trader'
}) {
  if (!isOpen) return null;

  const [orderType, setOrderType] = useState(defaultAction); // BUY or SELL
  const [productType, setProductType] = useState(initialProductType); // CNC or MIS
  const [orderCategory, setOrderCategory] = useState('MARKET'); // MARKET or LIMIT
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

  const execPrice = orderCategory === 'MARKET' ? currentPrice : Number(limitPrice);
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

    const exchangeCharges = Math.round(turnover * 0.0000297 * 100) / 100;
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
    if (orderType === 'BUY' && estimatedCharges.totalAmount > cashBalance) {
      setErrorMsg(`Insufficient virtual cash: Required ₹${estimatedCharges.totalAmount.toLocaleString('en-IN')}, Available ₹${cashBalance.toLocaleString('en-IN')}`);
      return;
    }

    setLoading(true);
    try {
      const payload = {
        symbol,
        quantity: Number(quantity),
        order_type: orderType,
        price: orderCategory === 'MARKET' ? null : Number(limitPrice),
        product_type: productType,
        category: orderCategory,
        username: username,
      };

      if (enableStoploss && stoplossPrice) {
        payload.trigger_price = Number(stoplossPrice);
      }
      if (enableTarget && targetPrice) {
        payload.target_price = Number(targetPrice);
      }

      const res = await fetch(`${API_BASE_URL}/api/orders`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });

      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || 'Order execution failed');
      }

      onOrderPlaced(data.order);
      onClose();
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 backdrop-blur-sm p-4">
      <div className="bg-dark-800 border border-slate-700 w-full max-w-md rounded-xl shadow-2xl overflow-hidden animate-in fade-in zoom-in-95 duration-150">
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-700 bg-dark-900">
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
        <div className="grid grid-cols-2 p-3 bg-dark-900/50 gap-2 border-b border-slate-800">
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
          <div className="px-6 pt-3 pb-0">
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

        <form onSubmit={handleSubmit} className="p-6 space-y-4">
          {errorMsg && (
            <div className="p-3 bg-rose-950/60 border border-rose-800 text-rose-300 text-xs rounded-lg flex items-start gap-2">
              <ShieldAlert size={16} className="shrink-0 mt-0.5" />
              <span>{errorMsg}</span>
            </div>
          )}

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
                  onClick={() => setProductType('MIS')}
                  className={`py-1 text-xs rounded font-medium ${
                    productType === 'MIS' ? 'bg-slate-700 text-white' : 'text-slate-400'
                  }`}
                >
                  MIS (Intraday)
                </button>
              </div>
            </div>

            <div>
              <label className="text-xs text-slate-400 block mb-1.5 font-medium">Order Type</label>
              <div className="grid grid-cols-2 bg-dark-900 p-1 rounded-lg border border-slate-700">
                <button
                  type="button"
                  onClick={() => setOrderCategory('MARKET')}
                  className={`py-1 text-xs rounded font-medium ${
                    orderCategory === 'MARKET' ? 'bg-slate-700 text-white' : 'text-slate-400'
                  }`}
                >
                  Market
                </button>
                <button
                  type="button"
                  onClick={() => setOrderCategory('LIMIT')}
                  className={`py-1 text-xs rounded font-medium ${
                    orderCategory === 'LIMIT' ? 'bg-slate-700 text-white' : 'text-slate-400'
                  }`}
                >
                  Limit
                </button>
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
                Price (₹) {orderCategory === 'MARKET' && <span className="text-slate-500 font-normal">(At Market)</span>}
              </label>
              <input
                type="number"
                step="0.05"
                disabled={orderCategory === 'MARKET'}
                value={orderCategory === 'MARKET' ? currentPrice.toFixed(2) : limitPrice}
                onChange={(e) => setLimitPrice(parseFloat(e.target.value) || currentPrice)}
                className={`w-full bg-dark-900 border border-slate-700 rounded-lg px-3 py-2 font-mono text-sm focus:outline-none focus:border-blue-500 ${
                  orderCategory === 'MARKET' ? 'text-slate-500 bg-slate-900/50 cursor-not-allowed' : 'text-white'
                }`}
              />
            </div>
          </div>

          {/* Zerodha-Style Stoploss & Target (GTT / Protection) */}
          <div className="bg-dark-900/90 border border-slate-700/80 rounded-lg p-3 space-y-3">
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
          </div>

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
            <div className="border-t border-slate-800 pt-1.5 flex justify-between font-semibold">
              <span className="text-slate-300">Total {orderType === 'BUY' ? 'Payable' : 'Receivable'}:</span>
              <span className={`font-mono text-sm ${orderType === 'BUY' ? 'text-emerald-400' : 'text-blue-400'}`}>
                ₹{estimatedCharges.totalAmount.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
              </span>
            </div>
          </div>

          {/* Submit Button */}
          <button
            type="submit"
            disabled={loading}
            className={`w-full py-3 rounded-lg font-bold text-sm tracking-wide transition-all shadow-lg ${
              orderType === 'BUY'
                ? 'bg-trade-green hover:bg-emerald-600 text-white shadow-emerald-950/60'
                : 'bg-trade-red hover:bg-rose-600 text-white shadow-rose-950/60'
            } ${loading ? 'opacity-50 cursor-not-allowed' : ''}`}
          >
            {loading ? 'EXECUTING ORDER...' : `${orderType} ${quantity} ${symbol} @ ₹${execPrice.toFixed(2)}`}
          </button>
        </form>
      </div>
    </div>
  );
}
