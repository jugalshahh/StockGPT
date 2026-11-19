import React, { useState, lazy, Suspense } from 'react';
import {
  Briefcase,
  PieChart,
  Clock,
  FileText,
  ArrowUpRight,
  ArrowDownRight,
  Receipt,
  X,
  ExternalLink,
  CheckCircle2,
  Calendar,
  DollarSign,
  TrendingUp,
  TrendingDown,
  Sparkles,
  BookOpen,
  Landmark,
  Pencil
} from 'lucide-react';
import ModifyOrderModal from './ModifyOrderModal';
import { apiFetch } from '../api';
import BottomAICopilotTab from './BottomAICopilotTab';
import TradeJournalModal from './journal/TradeJournalModal';
import JournalTab from './journal/JournalTab';

const PortfolioAnalytics = lazy(() => import('./analytics/PortfolioAnalytics'));

function PositionsPanel({
  positions = [],
  orders = [],
  trades = [],
  onExitPosition,
  onOrderCancelled,
  onJournalSaved,
  activeTabOverride,
  onTabChange,
  symbol,
  timeframe,
  candles,
  onHighlightPattern,
  onNotice
}) {
  const [internalTab, setInternalTab] = useState('positions'); // 'positions', 'orders', 'trades', 'copilot'
  const activeTab = activeTabOverride !== undefined ? activeTabOverride : internalTab;
  const setActiveTab = (tab) => {
    setInternalTab(tab);
    if (onTabChange) onTabChange(tab);
  };
  const [selectedTradeReport, setSelectedTradeReport] = useState(null);
  const [journalTrade, setJournalTrade] = useState(null);
  const [journalRefresh, setJournalRefresh] = useState(0);
  const [tradeScope, setTradeScope] = useState('all'); // all | current
  const visibleTrades = tradeScope === 'current' ? trades.filter((t) => t.is_current_cycle !== false) : trades;
  const [cancellingId, setCancellingId] = useState(null);
  const [modifying, setModifying] = useState(null);
  // Kite-style split: Positions = intraday (MIS) + delivery bought today (T1); Holdings = settled delivery (T+1)
  const dayPositions = positions.filter((p) => p.product_type === 'MIS' || (p.t1_quantity || 0) > 0);
  const holdings = positions.filter((p) => p.product_type === 'CNC');
  const holdingsInvested = holdings.reduce((a, p) => a + (p.invested_value || 0), 0);
  const holdingsCurrent = holdings.reduce((a, p) => a + (p.current_value || 0), 0);
  const holdingsDay = holdings.reduce((a, p) => a + (p.day_change || 0), 0);
  const inr = (v) => `₹${Number(v || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

  const handleCancelOrder = async (orderId) => {
    try {
      setCancellingId(orderId);
      await apiFetch(`/api/orders/${orderId}/cancel`, { method: 'POST' });
      if (onOrderCancelled) onOrderCancelled();
    } catch (e) {
      alert('Error cancelling order: ' + e.message);
    } finally {
      setCancellingId(null);
    }
  };

  // Helper to open trade report modal
  const openTradeReport = (trade) => {
    // Match with corresponding order if exists
    const matchingOrder = orders.find((o) => o.id === trade.order_id);
    
    // Find corresponding position for this symbol and product type
    const matchingPosition = positions.find(
      (p) => p.symbol === trade.symbol && p.product_type === trade.product_type
    );

    // If it's a SELL trade, search for prior BUY trade to get average/buy price
    let buyPrice = null;
    let sellPrice = null;

    if (trade.order_type === 'SELL') {
      sellPrice = trade.price;
      // Look for latest BUY trade on this symbol
      const priorBuy = trades.find(
        (t) => t.symbol === trade.symbol && t.order_type === 'BUY' && new Date(t.timestamp) <= new Date(trade.timestamp)
      );
      buyPrice = priorBuy ? priorBuy.price : (matchingPosition ? matchingPosition.avg_price : null);
    } else {
      buyPrice = trade.price;
      // For a BUY trade, live LTP or position current price is the reference sell/market price
      sellPrice = matchingPosition ? matchingPosition.ltp : null;
    }

    setSelectedTradeReport({
      trade,
      order: matchingOrder,
      position: matchingPosition,
      buyPrice,
      sellPrice,
      unrealizedPnl: matchingPosition ? matchingPosition.unrealized_pnl : null,
      realizedPnl: trade.realized_pnl,
    });
  };

  return (
    <div className="flex flex-col h-full bg-dark-800 border-t border-slate-800 relative">
      {/* Tab Navigation */}
      <div className="flex items-center justify-between px-4 max-md:px-1 border-b border-slate-800 bg-dark-900/60">
        <div className="flex gap-1 max-md:min-w-0 max-md:overflow-x-auto [scrollbar-width:none]">
          <button
            onClick={() => setActiveTab('positions')}
            className={`shrink-0 whitespace-nowrap py-2 px-3 text-xs font-semibold flex items-center gap-1.5 border-b-2 transition-colors ${
              activeTab === 'positions'
                ? 'border-blue-500 text-blue-400'
                : 'border-transparent text-slate-400 hover:text-slate-200'
            }`}
          >
            <Briefcase size={14} />
            Positions ({dayPositions.length})
          </button>
          <button
            onClick={() => setActiveTab('holdings')}
            className={`shrink-0 whitespace-nowrap py-2 px-3 text-xs font-semibold flex items-center gap-1.5 border-b-2 transition-colors ${
              activeTab === 'holdings'
                ? 'border-blue-500 text-blue-400'
                : 'border-transparent text-slate-400 hover:text-slate-200'
            }`}
          >
            <Landmark size={14} />
            Holdings ({holdings.length})
          </button>
          <button
            onClick={() => setActiveTab('orders')}
            className={`shrink-0 whitespace-nowrap py-2 px-3 text-xs font-semibold flex items-center gap-1.5 border-b-2 transition-colors ${
              activeTab === 'orders'
                ? 'border-blue-500 text-blue-400'
                : 'border-transparent text-slate-400 hover:text-slate-200'
            }`}
          >
            <Clock size={14} />
            Orders ({orders.length})
          </button>
          <button
            onClick={() => setActiveTab('trades')}
            className={`shrink-0 whitespace-nowrap py-2 px-3 text-xs font-semibold flex items-center gap-1.5 border-b-2 transition-colors ${
              activeTab === 'trades'
                ? 'border-blue-500 text-blue-400'
                : 'border-transparent text-slate-400 hover:text-slate-200'
            }`}
          >
            <FileText size={14} />
            Trade Book ({trades.length})
          </button>
          <button
            onClick={() => setActiveTab('journal')}
            className={`shrink-0 whitespace-nowrap py-2 px-3 text-xs font-semibold flex items-center gap-1.5 border-b-2 transition-colors ${
              activeTab === 'journal'
                ? 'border-amber-500 text-amber-400'
                : 'border-transparent text-slate-400 hover:text-slate-200'
            }`}
          >
            <BookOpen size={14} />
            Journal
          </button>
          <button
            onClick={() => setActiveTab('analytics')}
            className={`shrink-0 whitespace-nowrap py-2 px-3 text-xs font-semibold flex items-center gap-1.5 border-b-2 transition-colors ${
              activeTab === 'analytics'
                ? 'border-emerald-500 text-emerald-400'
                : 'border-transparent text-slate-400 hover:text-slate-200'
            }`}
          >
            <PieChart size={14} />
            Analytics
          </button>
          <button
            onClick={() => setActiveTab('copilot')}
            className={`shrink-0 whitespace-nowrap py-2 px-3 text-xs font-semibold flex items-center gap-1.5 border-b-2 transition-colors ${
              activeTab === 'copilot'
                ? 'border-indigo-500 text-indigo-400 bg-indigo-500/10'
                : 'border-transparent text-indigo-400/80 hover:text-indigo-300'
            }`}
          >
            <Sparkles size={14} />
            AI Copilot
          </button>
        </div>

        <div className="text-[11px] font-mono text-slate-500 hidden sm:flex items-center gap-2">
          {activeTab === 'trades' ? (
            <div className="flex items-center gap-1">
              {[['all', 'Lifetime'], ['current', 'Since reset']].map(([k, l]) => (
                <button key={k} onClick={() => setTradeScope(k)} className={`px-2 py-0.5 rounded border ${tradeScope === k ? 'border-blue-500 text-blue-300 bg-blue-500/10' : 'border-slate-700 text-slate-500 hover:text-slate-300'}`}>{l}</button>
              ))}
            </div>
          ) : (
            <span>Click any trade to view its full report</span>
          )}
        </div>
      </div>

      {/* Tab Content Table */}
      <div className="flex-1 overflow-auto p-2">
        {activeTab === 'positions' && (
          <div className="overflow-x-auto">
            {dayPositions.length === 0 ? (
              <div className="text-center py-8 text-slate-500 text-xs">
                No open positions today. Intraday (MIS) trades and today's delivery buys show here; settled delivery shares are under Holdings.
              </div>
            ) : (
              <table className="w-full text-left text-xs">
                <thead className="text-[11px] uppercase tracking-wider text-slate-400 bg-dark-900/40">
                  <tr>
                    <th className="py-2 px-3">Instrument</th>
                    <th className="py-2 px-3">Product</th>
                    <th className="py-2 px-3 text-right">Qty</th>
                    <th className="py-2 px-3 text-right">Avg Buy Price</th>
                    <th className="py-2 px-3 text-right">Live LTP</th>
                    <th className="py-2 px-3 text-right">Invested</th>
                    <th className="py-2 px-3 text-right">Current Value</th>
                    <th className="py-2 px-3 text-right">Unrealized PnL</th>
                    <th className="py-2 px-3 text-center">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60 font-mono">
                  {dayPositions.map((pos) => {
                    const isProfit = pos.unrealized_pnl >= 0;
                    return (
                      <tr key={pos.id} className="hover:bg-slate-800/30">
                        <td className="py-2.5 px-3 font-sans font-bold text-white">{pos.symbol}</td>
                        <td className="py-2.5 px-3 font-sans text-slate-400">
                          {pos.product_type}
                          {pos.product_type === 'CNC' && pos.t1_quantity > 0 && (
                            <span className="ml-1.5 text-[9px] px-1 rounded bg-amber-500/15 text-amber-300 border border-amber-500/30" title="Bought today: settles into Holdings on the next trading day (T+1)">T1</span>
                          )}
                          {pos.product_type === 'MIS' && (
                            <span className="ml-1.5 text-[9px] px-1 rounded bg-sky-500/15 text-sky-300 border border-sky-500/30" title="Intraday: auto squared off from 15:20">MIS · sq-off 15:20</span>
                          )}
                        </td>
                        <td className="py-2.5 px-3 text-right text-slate-200">{pos.quantity}</td>
                        <td className="py-2.5 px-3 text-right text-slate-300">₹{pos.avg_price.toFixed(2)}</td>
                        <td className="py-2.5 px-3 text-right text-white font-semibold">₹{pos.ltp.toFixed(2)}</td>
                        <td className="py-2.5 px-3 text-right text-slate-300">₹{pos.invested_value.toLocaleString('en-IN', { minimumFractionDigits: 2 })}</td>
                        <td className="py-2.5 px-3 text-right text-slate-200">₹{pos.current_value.toLocaleString('en-IN', { minimumFractionDigits: 2 })}</td>
                        <td className={`py-2.5 px-3 text-right font-bold ${isProfit ? 'text-trade-green' : 'text-trade-red'}`}>
                          {isProfit ? '+' : ''}₹{pos.unrealized_pnl.toFixed(2)} ({isProfit ? '+' : ''}{pos.pnl_percentage}%)
                        </td>
                        <td className="py-2.5 px-3 text-center font-sans">
                          <button
                            onClick={() => onExitPosition(pos)}
                            className="bg-rose-950/70 border border-rose-800/80 text-rose-300 hover:bg-rose-800 hover:text-white px-2 py-0.5 rounded text-[11px] font-semibold transition-colors"
                          >
                            Exit / Sell
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        )}

        {activeTab === 'analytics' && (
          <Suspense fallback={null}><PortfolioAnalytics /></Suspense>
        )}
        {activeTab === 'holdings' && (
          <div className="overflow-x-auto">
            {holdings.length === 0 ? (
              <div className="text-center py-8 text-slate-500 text-xs">No delivery holdings. CNC (delivery) buys appear here from the next trading day (T+1).</div>
            ) : (
              <>
                <div className="flex flex-wrap gap-4 px-3 py-2 text-[11px] font-mono text-slate-400">
                  <span>Invested <b className="text-slate-200">{inr(holdingsInvested)}</b></span>
                  <span>Current <b className="text-slate-200">{inr(holdingsCurrent)}</b></span>
                  <span>Total P&L <b className={holdingsCurrent - holdingsInvested >= 0 ? 'text-trade-green' : 'text-trade-red'}>{inr(holdingsCurrent - holdingsInvested)}</b></span>
                  <span>Day's P&L <b className={holdingsDay >= 0 ? 'text-trade-green' : 'text-trade-red'}>{inr(holdingsDay)}</b></span>
                </div>
                <table className="w-full text-left text-xs">
                  <thead className="text-[11px] uppercase tracking-wider text-slate-400 bg-dark-900/40">
                    <tr>
                      <th className="py-2 px-3">Instrument</th>
                      <th className="py-2 px-3 text-right">Qty</th>
                      <th className="py-2 px-3 text-right">Avg cost</th>
                      <th className="py-2 px-3 text-right">LTP</th>
                      <th className="py-2 px-3 text-right">Cur. value</th>
                      <th className="py-2 px-3 text-right">P&L</th>
                      <th className="py-2 px-3 text-right">Day chg</th>
                      <th className="py-2 px-3 text-center">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60 font-mono">
                    {holdings.map((h) => {
                      const up = h.unrealized_pnl >= 0;
                      return (
                        <tr key={h.id} className="hover:bg-slate-800/30">
                          <td className="py-2.5 px-3 font-sans font-bold text-white">
                            {h.symbol}
                            {h.t1_quantity > 0 && <span className="ml-1.5 text-[9px] px-1 rounded bg-amber-500/15 text-amber-300 border border-amber-500/30" title="Shares bought today settle tomorrow (T+1)">T1: {h.t1_quantity}</span>}
                          </td>
                          <td className="py-2.5 px-3 text-right text-slate-200">{h.quantity}</td>
                          <td className="py-2.5 px-3 text-right text-slate-300">{inr(h.avg_price)}</td>
                          <td className="py-2.5 px-3 text-right text-white font-semibold">{inr(h.ltp)}</td>
                          <td className="py-2.5 px-3 text-right text-slate-200">{inr(h.current_value)}</td>
                          <td className={`py-2.5 px-3 text-right font-bold ${up ? 'text-trade-green' : 'text-trade-red'}`}>{up ? '+' : ''}{inr(h.unrealized_pnl)} ({up ? '+' : ''}{h.pnl_percentage}%)</td>
                          <td className={`py-2.5 px-3 text-right ${(h.day_change || 0) >= 0 ? 'text-trade-green' : 'text-trade-red'}`}>{h.day_change == null ? '-' : `${h.day_change >= 0 ? '+' : ''}${inr(h.day_change)}`}</td>
                          <td className="py-2.5 px-3 text-center font-sans">
                            <button onClick={() => onExitPosition(h)} className="bg-rose-950/70 border border-rose-800/80 text-rose-300 hover:bg-rose-800 hover:text-white px-2 py-0.5 rounded text-[11px] font-semibold transition-colors">Sell</button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </>
            )}
          </div>
        )}

        {activeTab === 'orders' && (
          <div className="overflow-x-auto">
            {orders.length === 0 ? (
              <div className="text-center py-8 text-slate-500 text-xs">No orders placed yet.</div>
            ) : (
              <table className="w-full text-left text-xs font-mono">
                <thead className="text-[11px] font-sans uppercase tracking-wider text-slate-400 bg-dark-900/40">
                  <tr>
                    <th className="py-2 px-3">Time</th>
                    <th className="py-2 px-3">Type</th>
                    <th className="py-2 px-3">Instrument</th>
                    <th className="py-2 px-3">Category</th>
                    <th className="py-2 px-3 text-right">Quantity</th>
                    <th className="py-2 px-3 text-right">Price</th>
                    <th className="py-2 px-3 text-right">Trigger/Target</th>
                    <th className="py-2 px-3 text-right">Charges</th>
                    <th className="py-2 px-3 text-center">Status</th>
                    <th className="py-2 px-3 text-center">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60">
                  {orders.map((o) => (
                    <tr key={o.id} className="hover:bg-slate-800/30">
                      <td className="py-2 px-3 text-slate-400">
                        {new Date(o.timestamp).toLocaleTimeString('en-IN')}
                      </td>
                      <td className="py-2 px-3 font-bold font-sans">
                        <span className={`inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-[10px] ${
                          o.order_type === 'BUY' ? 'bg-emerald-950 text-emerald-400' : 'bg-rose-950 text-rose-400'
                        }`}>
                          {o.order_type === 'BUY' ? <ArrowUpRight size={12} /> : <ArrowDownRight size={12} />}
                          {o.order_type}
                        </span>
                      </td>
                      <td className="py-2 px-3 text-white font-sans font-semibold">{o.symbol}</td>
                      <td className="py-2 px-3 font-sans text-slate-400 text-[11px]">
                        <span className="bg-slate-800 px-1.5 py-0.5 rounded font-mono">
                          {o.category === 'SL' && o.sl_market ? 'SL-M' : (o.category || 'MARKET')}{o.triggered ? ' (triggered)' : ''}
                        </span>
                        {o.variety && o.variety !== 'REGULAR' && (
                          <span className={`ml-1 px-1.5 py-0.5 rounded font-mono text-[10px] ${o.variety === 'AMO' ? 'bg-violet-500/15 text-violet-300' : 'bg-cyan-500/15 text-cyan-300'}`}>{o.tag?.startsWith('bracket') ? 'BRACKET' : o.variety}</span>
                        )}
                        {o.tag === 'auto-square-off' && <span className="ml-1 px-1.5 py-0.5 rounded text-[10px] bg-rose-500/15 text-rose-300">AUTO SQ-OFF</span>}
                      </td>
                      <td className="py-2 px-3 text-right text-slate-200">{o.quantity}</td>
                      <td className="py-2 px-3 text-right text-slate-200">₹{o.executed_price?.toFixed(2) || o.price?.toFixed(2) || 'MKT'}</td>
                      <td className="py-2 px-3 text-right text-slate-300 font-mono text-[11px]">
                        {o.trigger_price ? (
                          <span className="text-rose-400">SL: ₹{o.trigger_price.toFixed(2)}</span>
                        ) : o.target_price ? (
                          <span className="text-emerald-400">TGT: ₹{o.target_price.toFixed(2)}</span>
                        ) : (
                          '-'
                        )}
                      </td>
                      <td className="py-2 px-3 text-right text-slate-400">₹{o.charges?.toFixed(2)}</td>
                      <td className="py-2 px-3 text-center font-sans">
                        <span title={o.rejection_reason || ''} className={`text-[10px] px-2 py-0.5 rounded ${
                          o.status === 'COMPLETED' || o.status === 'COMPLETE'
                            ? 'bg-emerald-950 text-emerald-300'
                            : o.status === 'PENDING'
                            ? 'bg-amber-950 text-amber-300'
                            : 'bg-slate-800 text-slate-300'
                        }`}>
                          {o.status}
                        </span>
                      </td>
                      <td className="py-2 px-3 text-center font-sans">
                        {o.status === 'PENDING' ? (
                          <div className="flex items-center justify-center gap-1">
                            <button
                              onClick={() => setModifying(o)}
                              className="bg-blue-950/80 border border-blue-800 text-blue-300 hover:bg-blue-900 px-2 py-0.5 rounded text-[10px] font-semibold transition-colors flex items-center gap-0.5"
                            >
                              <Pencil size={10} /> Modify
                            </button>
                            <button
                              onClick={() => handleCancelOrder(o.id)}
                              disabled={cancellingId === o.id}
                              className="bg-rose-950/80 border border-rose-800 text-rose-300 hover:bg-rose-900 px-2 py-0.5 rounded text-[10px] font-semibold transition-colors"
                            >
                              {cancellingId === o.id ? 'Cancelling...' : 'Cancel'}
                            </button>
                          </div>
                        ) : o.rejection_reason ? (
                          <span className="text-[10px] text-slate-500 italic truncate inline-block max-w-[180px] align-middle" title={o.rejection_reason}>{o.rejection_reason}</span>
                        ) : (
                          <span className="text-slate-600 text-[11px]">-</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}

        {activeTab === 'trades' && (
          <div className="overflow-x-auto">
            {visibleTrades.length === 0 ? (
              <div className="text-center py-8 text-slate-500 text-xs">No executed trades logged yet.</div>
            ) : (
              <table className="w-full text-left text-xs font-mono">
                <thead className="text-[11px] font-sans uppercase tracking-wider text-slate-400 bg-dark-900/40">
                  <tr>
                    <th className="py-2 px-3">Trade Time</th>
                    <th className="py-2 px-3">Stock</th>
                    <th className="py-2 px-3">Action</th>
                    <th className="py-2 px-3 text-right">Qty</th>
                    <th className="py-2 px-3 text-right">Exec Price</th>
                    <th className="py-2 px-3 text-right">Turnover</th>
                    <th className="py-2 px-3 text-right">Realized PnL</th>
                    <th className="py-2 px-3 text-right">Charges</th>
                    <th className="py-2 px-3 text-center">Journal</th>
                    <th className="py-2 px-3 text-center">Report</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60">
                  {visibleTrades.map((t) => {
                    const isPnlPositive = (t.realized_pnl || 0) >= 0;
                    return (
                      <tr key={t.id} className="hover:bg-slate-800/30 cursor-pointer" onClick={() => openTradeReport(t)}>
                        <td className="py-2 px-3 text-slate-400 whitespace-nowrap">{new Date(t.timestamp).toLocaleString('en-IN', { day: '2-digit', month: 'short', year: '2-digit', hour: '2-digit', minute: '2-digit' })}</td>
                        <td className="py-2 px-3 font-sans font-bold text-white">{t.symbol}</td>
                        <td className={`py-2 px-3 font-sans font-semibold ${t.order_type === 'BUY' ? 'text-emerald-400' : 'text-rose-400'}`}>
                          {t.order_type}
                        </td>
                        <td className="py-2 px-3 text-right text-slate-200">{t.quantity}</td>
                        <td className="py-2 px-3 text-right text-slate-200 font-semibold">₹{t.price.toFixed(2)}</td>
                        <td className="py-2 px-3 text-right text-slate-300">₹{t.turnover.toLocaleString('en-IN', { minimumFractionDigits: 2 })}</td>
                        <td className={`py-2 px-3 text-right font-bold ${
                          t.order_type === 'BUY'
                            ? 'text-slate-500'
                            : isPnlPositive
                            ? 'text-trade-green'
                            : 'text-trade-red'
                        }`}>
                          {t.order_type === 'BUY'
                            ? '—'
                            : `${isPnlPositive ? '+' : ''}₹${(t.realized_pnl || 0).toFixed(2)}`}
                        </td>
                        <td className="py-2 px-3 text-right text-rose-300 font-semibold">₹{t.total_charges.toFixed(2)}</td>
                        <td className="py-2 px-3 text-center">
                          <button
                            onClick={(e) => {
                              e.stopPropagation();
                              setJournalTrade(t);
                            }}
                            className={`px-2 py-0.5 rounded text-[10px] font-sans font-semibold transition-colors flex items-center gap-1 mx-auto border ${
                              t.has_journal
                                ? 'bg-amber-500/10 border-amber-600/50 text-amber-300 hover:bg-amber-600 hover:text-white'
                                : 'border-slate-700 text-slate-400 hover:border-amber-500 hover:text-amber-300'
                            }`}
                            title={t.has_journal ? 'Edit journal entry' : 'Add a journal entry'}
                          >
                            <BookOpen size={11} /> {t.has_journal ? 'Edit' : 'Add'}
                          </button>
                        </td>
                        <td className="py-2 px-3 text-center">
                          <button
                            onClick={(e) => {
                              e.stopPropagation();
                              openTradeReport(t);
                            }}
                            className="bg-blue-950/60 border border-blue-700/60 text-blue-400 hover:bg-blue-600 hover:text-white px-2 py-0.5 rounded text-[10px] font-sans font-semibold transition-colors flex items-center gap-1 mx-auto"
                          >
                            <Receipt size={11} /> View
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        )}

        {activeTab === 'journal' && (
          <JournalTab trades={trades} onOpenJournal={setJournalTrade} refreshKey={journalRefresh} />
        )}

        {activeTab === 'copilot' && (
          <div className="h-full">
            <BottomAICopilotTab
              symbol={symbol}
              timeframe={timeframe}
              candles={candles}
              onHighlightPattern={onHighlightPattern}
            />
          </div>
        )}
      </div>

      {journalTrade && (
        <TradeJournalModal
          trade={journalTrade}
          onClose={() => setJournalTrade(null)}
          onSaved={() => {
            setJournalRefresh((n) => n + 1);
            onJournalSaved?.();
          }}
        />
      )}

      {/* Comprehensive Trade Report & Contract Note Modal */}
      {selectedTradeReport && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 backdrop-blur-sm p-4">
          <div className="bg-dark-800 border border-slate-700 rounded-xl w-full max-w-lg shadow-2xl overflow-hidden flex flex-col max-h-[90vh]">
            {/* Modal Header */}
            <div className="bg-dark-900 px-5 py-3.5 border-b border-slate-800 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Receipt className="text-blue-400" size={18} />
                <h3 className="font-bold text-white text-sm">NSE Trade Execution Audit Report</h3>
              </div>
              <button
                onClick={() => setSelectedTradeReport(null)}
                className="text-slate-400 hover:text-white p-1 rounded-lg hover:bg-slate-800 transition-colors"
              >
                <X size={16} />
              </button>
            </div>

            {/* Modal Body */}
            <div className="p-5 overflow-y-auto space-y-4 text-xs font-mono">
              {/* Trade Summary Banner */}
              <div className="bg-dark-900/80 border border-slate-700/80 rounded-lg p-3.5 flex items-center justify-between">
                <div>
                  <span className="text-base font-bold text-white font-sans">
                    {selectedTradeReport.trade.symbol}
                  </span>
                  <span className="ml-2 px-1.5 py-0.5 rounded text-[10px] font-sans font-semibold bg-slate-800 text-slate-300">
                    {selectedTradeReport.trade.product_type}
                  </span>
                  <div className="text-[11px] text-slate-400 mt-1">
                    {new Date(selectedTradeReport.trade.timestamp).toLocaleString('en-IN', {
                      dateStyle: 'medium',
                      timeStyle: 'medium',
                    })}
                  </div>
                </div>

                <div className="text-right">
                  <span
                    className={`inline-block px-2.5 py-1 rounded text-xs font-bold font-sans ${
                      selectedTradeReport.trade.order_type === 'BUY'
                        ? 'bg-emerald-950/80 border border-emerald-700/80 text-emerald-300'
                        : 'bg-rose-950/80 border border-rose-700/80 text-rose-300'
                    }`}
                  >
                    {selectedTradeReport.trade.order_type} ORDER EXECUTED
                  </span>
                  <div className="text-xs font-bold text-white mt-1">
                    Qty: {selectedTradeReport.trade.quantity} @ ₹{selectedTradeReport.trade.price.toFixed(2)}
                  </div>
                </div>
              </div>

              {/* Execution Financials (Buy Price, Sell Price, Realized & Unrealized PnL) */}
              <div className="bg-dark-900/50 border border-slate-800 rounded-lg p-3 space-y-2">
                <div className="text-[11px] uppercase tracking-wider text-slate-400 font-sans font-semibold pb-1 border-b border-slate-800 flex justify-between">
                  <span>Execution Financials & PnL</span>
                  <span className="text-[10px] text-blue-400 font-normal">Zerodha Charges Model</span>
                </div>

                <div className="grid grid-cols-2 gap-3 py-1 bg-dark-900/60 p-2 rounded border border-slate-800/80">
                  <div>
                    <span className="text-[10px] text-slate-400 block uppercase">Buy Price</span>
                    <span className="text-sm font-bold text-white">
                      {selectedTradeReport.buyPrice ? `₹${Number(selectedTradeReport.buyPrice).toFixed(2)}` : '—'}
                    </span>
                  </div>
                  <div>
                    <span className="text-[10px] text-slate-400 block uppercase">
                      {selectedTradeReport.trade.order_type === 'SELL' ? 'Sell Price (Executed)' : 'Market / Exit Price'}
                    </span>
                    <span className="text-sm font-bold text-white">
                      {selectedTradeReport.sellPrice ? `₹${Number(selectedTradeReport.sellPrice).toFixed(2)}` : '—'}
                    </span>
                  </div>
                </div>

                <div className="flex justify-between text-slate-300 pt-1">
                  <span>Gross Trade Turnover:</span>
                  <span className="text-white font-bold">
                    ₹{selectedTradeReport.trade.turnover.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                  </span>
                </div>

                {/* Realized PnL */}
                <div className="flex justify-between py-1 border-t border-slate-800/60">
                  <span className="font-semibold text-slate-300">Realized PnL:</span>
                  <span
                    className={`font-bold text-sm ${
                      selectedTradeReport.trade.order_type === 'BUY'
                        ? 'text-slate-400'
                        : (selectedTradeReport.trade.realized_pnl || 0) >= 0
                        ? 'text-trade-green'
                        : 'text-trade-red'
                    }`}
                  >
                    {selectedTradeReport.trade.order_type === 'BUY'
                      ? '₹0.00 (Position Opened)'
                      : `${(selectedTradeReport.trade.realized_pnl || 0) >= 0 ? '+' : ''}₹${(selectedTradeReport.trade.realized_pnl || 0).toFixed(2)}`}
                  </span>
                </div>

                {/* Unrealized PnL (for open position / ongoing trade) */}
                <div className="flex justify-between py-1 border-t border-slate-800/60">
                  <span className="font-semibold text-slate-300">Position Unrealized PnL:</span>
                  <span
                    className={`font-bold text-sm ${
                      selectedTradeReport.unrealizedPnl !== null
                        ? selectedTradeReport.unrealizedPnl >= 0
                          ? 'text-trade-green'
                          : 'text-trade-red'
                        : 'text-slate-500'
                    }`}
                  >
                    {selectedTradeReport.unrealizedPnl !== null
                      ? `${selectedTradeReport.unrealizedPnl >= 0 ? '+' : ''}₹${Number(selectedTradeReport.unrealizedPnl).toFixed(2)}`
                      : '0.00 (Square-off Completed)'}
                  </span>
                </div>
              </div>

              {/* Statutory Indian Regulatory Charges (SEBI, STT, Stamp Duty, GST) */}
              <div className="bg-dark-900/50 border border-slate-800 rounded-lg p-3 space-y-1.5">
                <div className="text-[11px] uppercase tracking-wider text-slate-400 font-sans font-semibold pb-1 border-b border-slate-800 flex justify-between">
                  <span>Regulatory Taxes & Charges</span>
                  <span className="text-rose-300 font-bold">
                    Total: ₹{selectedTradeReport.trade.total_charges.toFixed(2)}
                  </span>
                </div>

                <div className="flex justify-between text-slate-400 text-[11px]">
                  <span>Securities Transaction Tax (STT):</span>
                  <span className="text-slate-200">₹{selectedTradeReport.trade.stt.toFixed(2)}</span>
                </div>

                <div className="flex justify-between text-slate-400 text-[11px]">
                  <span>Brokerage:</span>
                  <span className="text-slate-200">₹{selectedTradeReport.trade.brokerage.toFixed(2)}</span>
                </div>

                <div className="flex justify-between text-slate-400 text-[11px]">
                  <span>Exchange Transaction Charges:</span>
                  <span className="text-slate-200">₹{selectedTradeReport.trade.exchange_charges.toFixed(2)}</span>
                </div>

                <div className="flex justify-between text-slate-400 text-[11px]">
                  <span>SEBI Turnover Fees:</span>
                  <span className="text-slate-200">₹{selectedTradeReport.trade.sebi_charges.toFixed(2)}</span>
                </div>

                <div className="flex justify-between text-slate-400 text-[11px]">
                  <span>Stamp Duty:</span>
                  <span className="text-slate-200">₹{selectedTradeReport.trade.stamp_duty.toFixed(2)}</span>
                </div>

                <div className="flex justify-between text-slate-400 text-[11px] pb-1 border-b border-slate-800">
                  <span>GST (18% on Brokerage & Txn):</span>
                  <span className="text-slate-200">₹{selectedTradeReport.trade.gst.toFixed(2)}</span>
                </div>

                <div className="flex justify-between text-xs pt-1 font-bold text-white">
                  <span>Net Cash Flow Impact:</span>
                  <span className={selectedTradeReport.trade.order_type === 'BUY' ? 'text-rose-400' : 'text-emerald-400'}>
                    {selectedTradeReport.trade.order_type === 'BUY' ? '-' : '+'}
                    ₹{(
                      selectedTradeReport.trade.order_type === 'BUY'
                        ? selectedTradeReport.trade.turnover + selectedTradeReport.trade.total_charges
                        : selectedTradeReport.trade.turnover - selectedTradeReport.trade.total_charges
                    ).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                  </span>
                </div>
              </div>
            </div>

            {/* Modal Footer */}
            <div className="bg-dark-900 px-5 py-3 border-t border-slate-800 flex justify-end">
              <button
                onClick={() => setSelectedTradeReport(null)}
                className="bg-slate-800 hover:bg-slate-700 text-white font-sans text-xs px-4 py-1.5 rounded-lg transition-colors"
              >
                Close Report
              </button>
            </div>
          </div>
        </div>
      )}
      {modifying && (
        <ModifyOrderModal order={modifying} onClose={() => setModifying(null)}
          onDone={(msg) => { onOrderCancelled?.(); onNotice?.(msg); }} />
      )}
    </div>
  );
}

export default React.memo(PositionsPanel);
