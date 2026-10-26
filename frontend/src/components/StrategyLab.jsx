import React, { useState } from 'react';
import { Play, TrendingUp, TrendingDown, Percent, Award, ShieldAlert, Activity, ArrowUpRight, ArrowDownRight, Layers, Sliders } from 'lucide-react';
import { API_BASE_URL } from '../config';

export default function StrategyLab({ activeSymbol = 'RELIANCE', onClose }) {
  const [symbol, setSymbol] = useState(activeSymbol);
  const [strategy, setStrategy] = useState('EMA_CROSS');
  const [interval, setInterval] = useState('1d');
  const [period, setPeriod] = useState('1y');
  const [capital, setCapital] = useState(100000);

  // Strategy Params
  const [fastPeriod, setFastPeriod] = useState(9);
  const [slowPeriod, setSlowPeriod] = useState(21);
  const [rsiPeriod, setRsiPeriod] = useState(14);
  const [rsiOversold, setRsiOversold] = useState(30);
  const [rsiOverbought, setRsiOverbought] = useState(70);
  const [breakoutLookback, setBreakoutLookback] = useState(20);

  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [results, setResults] = useState(null);

  const handleRunBacktest = async (e) => {
    e.preventDefault();
    setLoading(true);
    setErrorMsg('');

    const params = {};
    if (strategy === 'EMA_CROSS') {
      params.fast_period = Number(fastPeriod);
      params.slow_period = Number(slowPeriod);
    } else if (strategy === 'RSI') {
      params.rsi_period = Number(rsiPeriod);
      params.oversold = Number(rsiOversold);
      params.overbought = Number(rsiOverbought);
    } else if (strategy === 'BREAKOUT') {
      params.lookback = Number(breakoutLookback);
    }

    try {
      const res = await fetch(`${API_BASE_URL}/api/backtest/run`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          symbol: symbol.toUpperCase().trim(),
          strategy,
          interval,
          period,
          initial_capital: Number(capital),
          params,
        }),
      });

      const json = await res.json();
      if (!res.ok) {
        throw new Error(json.detail || 'Backtest failed');
      }
      setResults(json.data);
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-md p-4">
      <div className="bg-dark-800 border border-slate-700 w-full max-w-5xl max-h-[92vh] rounded-2xl shadow-2xl flex flex-col overflow-hidden animate-in fade-in zoom-in-95 duration-150">
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-700 bg-dark-900 shrink-0">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-blue-600 flex items-center justify-center text-white">
              <Activity size={18} />
            </div>
            <div>
              <h2 className="font-bold text-base text-white tracking-tight">Strategy Backtesting Lab</h2>
              <p className="text-xs text-slate-400">Test quantitative trading strategies with realistic Indian taxes & STT</p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="text-slate-400 hover:text-white px-3 py-1.5 rounded-lg hover:bg-slate-800 text-xs font-semibold"
          >
            Close ✕
          </button>
        </div>

        {/* Body (Scrollable) */}
        <div className="flex-1 overflow-y-auto p-6 space-y-6">
          {/* Controls Bar */}
          <form onSubmit={handleRunBacktest} className="bg-dark-900/80 border border-slate-800 rounded-xl p-4 space-y-4">
            <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-3">
              {/* Stock Symbol */}
              <div>
                <label className="text-[11px] text-slate-400 font-medium block mb-1">Symbol</label>
                <input
                  type="text"
                  value={symbol}
                  onChange={(e) => setSymbol(e.target.value.toUpperCase())}
                  className="w-full bg-dark-800 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono uppercase focus:outline-none focus:border-blue-500"
                  placeholder="RELIANCE"
                />
              </div>

              {/* Strategy */}
              <div>
                <label className="text-[11px] text-slate-400 font-medium block mb-1">Strategy</label>
                <select
                  value={strategy}
                  onChange={(e) => setStrategy(e.target.value)}
                  className="w-full bg-dark-800 border border-slate-700 rounded-lg px-2 py-1.5 text-xs text-white focus:outline-none focus:border-blue-500"
                >
                  <option value="EMA_CROSS">EMA Crossover</option>
                  <option value="RSI">RSI Reversion</option>
                  <option value="BREAKOUT">Donchian Breakout</option>
                </select>
              </div>

              {/* Timeframe */}
              <div>
                <label className="text-[11px] text-slate-400 font-medium block mb-1">Timeframe</label>
                <select
                  value={interval}
                  onChange={(e) => setInterval(e.target.value)}
                  className="w-full bg-dark-800 border border-slate-700 rounded-lg px-2 py-1.5 text-xs text-white focus:outline-none focus:border-blue-500 font-mono"
                >
                  <option value="1d">1 Day</option>
                  <option value="1h">1 Hour</option>
                  <option value="15m">15 Min</option>
                  <option value="5m">5 Min</option>
                </select>
              </div>

              {/* Period */}
              <div>
                <label className="text-[11px] text-slate-400 font-medium block mb-1">Period</label>
                <select
                  value={period}
                  onChange={(e) => setPeriod(e.target.value)}
                  className="w-full bg-dark-800 border border-slate-700 rounded-lg px-2 py-1.5 text-xs text-white focus:outline-none focus:border-blue-500 font-mono"
                >
                  <option value="1mo">1 Month</option>
                  <option value="3mo">3 Months</option>
                  <option value="6mo">6 Months</option>
                  <option value="1y">1 Year</option>
                  <option value="2y">2 Years</option>
                </select>
              </div>

              {/* Initial Capital */}
              <div>
                <label className="text-[11px] text-slate-400 font-medium block mb-1">Capital (₹)</label>
                <input
                  type="number"
                  value={capital}
                  onChange={(e) => setCapital(Math.max(1000, Number(e.target.value)))}
                  className="w-full bg-dark-800 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-blue-500"
                />
              </div>

              {/* Run Button */}
              <div className="flex items-end">
                <button
                  type="submit"
                  disabled={loading}
                  className="w-full bg-blue-600 hover:bg-blue-500 text-white font-bold text-xs py-2 rounded-lg flex items-center justify-center gap-1.5 shadow-lg shadow-blue-900/40 transition-all disabled:opacity-50"
                >
                  <Play size={14} /> {loading ? 'TESTING...' : 'RUN TEST'}
                </button>
              </div>
            </div>

            {/* Strategy Specific Parameter Row */}
            <div className="flex items-center gap-4 pt-2 border-t border-slate-800 text-xs">
              <span className="text-slate-500 flex items-center gap-1">
                <Sliders size={13} /> Parameters:
              </span>
              {strategy === 'EMA_CROSS' && (
                <div className="flex items-center gap-3">
                  <div className="flex items-center gap-1.5">
                    <span className="text-slate-400">Fast EMA:</span>
                    <input
                      type="number"
                      value={fastPeriod}
                      onChange={(e) => setFastPeriod(Number(e.target.value))}
                      className="w-14 bg-dark-800 border border-slate-700 rounded px-1.5 py-0.5 text-white font-mono text-center"
                    />
                  </div>
                  <div className="flex items-center gap-1.5">
                    <span className="text-slate-400">Slow EMA:</span>
                    <input
                      type="number"
                      value={slowPeriod}
                      onChange={(e) => setSlowPeriod(Number(e.target.value))}
                      className="w-14 bg-dark-800 border border-slate-700 rounded px-1.5 py-0.5 text-white font-mono text-center"
                    />
                  </div>
                </div>
              )}

              {strategy === 'RSI' && (
                <div className="flex items-center gap-3">
                  <div className="flex items-center gap-1.5">
                    <span className="text-slate-400">Period:</span>
                    <input
                      type="number"
                      value={rsiPeriod}
                      onChange={(e) => setRsiPeriod(Number(e.target.value))}
                      className="w-14 bg-dark-800 border border-slate-700 rounded px-1.5 py-0.5 text-white font-mono text-center"
                    />
                  </div>
                  <div className="flex items-center gap-1.5">
                    <span className="text-slate-400">Oversold (Buy):</span>
                    <input
                      type="number"
                      value={rsiOversold}
                      onChange={(e) => setRsiOversold(Number(e.target.value))}
                      className="w-14 bg-dark-800 border border-slate-700 rounded px-1.5 py-0.5 text-white font-mono text-center"
                    />
                  </div>
                  <div className="flex items-center gap-1.5">
                    <span className="text-slate-400">Overbought (Sell):</span>
                    <input
                      type="number"
                      value={rsiOverbought}
                      onChange={(e) => setRsiOverbought(Number(e.target.value))}
                      className="w-14 bg-dark-800 border border-slate-700 rounded px-1.5 py-0.5 text-white font-mono text-center"
                    />
                  </div>
                </div>
              )}

              {strategy === 'BREAKOUT' && (
                <div className="flex items-center gap-1.5">
                  <span className="text-slate-400">Channel Lookback (Bars):</span>
                  <input
                    type="number"
                    value={breakoutLookback}
                    onChange={(e) => setBreakoutLookback(Number(e.target.value))}
                    className="w-16 bg-dark-800 border border-slate-700 rounded px-1.5 py-0.5 text-white font-mono text-center"
                  />
                </div>
              )}
            </div>
          </form>

          {errorMsg && (
            <div className="p-3 bg-rose-950/60 border border-rose-800 text-rose-300 text-xs rounded-lg flex items-center gap-2">
              <ShieldAlert size={16} />
              <span>{errorMsg}</span>
            </div>
          )}

          {/* Results Display */}
          {results && (
            <div className="space-y-6">
              {/* Metric Cards Grid */}
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                {/* Total Net Profit */}
                <div className="bg-dark-900 border border-slate-800 rounded-xl p-4">
                  <div className="text-slate-400 text-xs font-medium uppercase tracking-wider">Net Return</div>
                  <div className={`text-xl font-bold font-mono mt-1 ${results.total_net_profit >= 0 ? 'text-trade-green' : 'text-trade-red'}`}>
                    {results.total_net_profit >= 0 ? '+' : ''}₹{results.total_net_profit.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                  </div>
                  <div className="text-xs text-slate-400 font-mono mt-0.5">
                    {results.total_return_pct >= 0 ? '+' : ''}{results.total_return_pct}% on capital
                  </div>
                </div>

                {/* Win Rate */}
                <div className="bg-dark-900 border border-slate-800 rounded-xl p-4">
                  <div className="text-slate-400 text-xs font-medium uppercase tracking-wider">Win Rate</div>
                  <div className="text-xl font-bold font-mono mt-1 text-white">
                    {results.win_rate}%
                  </div>
                  <div className="text-xs text-slate-400 font-mono mt-0.5">
                    {results.winning_trades}W / {results.losing_trades}L ({results.total_trades} trades)
                  </div>
                </div>

                {/* Profit Factor */}
                <div className="bg-dark-900 border border-slate-800 rounded-xl p-4">
                  <div className="text-slate-400 text-xs font-medium uppercase tracking-wider">Profit Factor</div>
                  <div className="text-xl font-bold font-mono mt-1 text-blue-400">
                    {results.profit_factor}
                  </div>
                  <div className="text-xs text-slate-400 font-mono mt-0.5">
                    Sharpe: {results.sharpe_ratio}
                  </div>
                </div>

                {/* Max Drawdown */}
                <div className="bg-dark-900 border border-slate-800 rounded-xl p-4">
                  <div className="text-slate-400 text-xs font-medium uppercase tracking-wider">Max Drawdown</div>
                  <div className="text-xl font-bold font-mono mt-1 text-rose-400">
                    -{results.max_drawdown_pct}%
                  </div>
                  <div className="text-xs text-slate-400 font-mono mt-0.5">
                    Peak-to-trough risk
                  </div>
                </div>
              </div>

              {/* Equity Curve SVG Sparkline */}
              {results.equity_curve && results.equity_curve.length > 1 && (
                <div className="bg-dark-900 border border-slate-800 rounded-xl p-4 space-y-2">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold text-white">Portfolio Equity Curve</span>
                    <span className="font-mono text-slate-400">
                      Final: ₹{results.final_capital.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                    </span>
                  </div>

                  <div className="h-32 w-full pt-2">
                    {(() => {
                      const data = results.equity_curve;
                      const equities = data.map((d) => d.equity);
                      const minEq = Math.min(...equities);
                      const maxEq = Math.max(...equities);
                      const range = maxEq - minEq || 1;
                      const h = 100;
                      const w = 800;

                      const points = data
                        .map((d, i) => {
                          const x = (i / (data.length - 1)) * w;
                          const y = h - ((d.equity - minEq) / range) * (h - 10) - 5;
                          return `${x.toFixed(1)},${y.toFixed(1)}`;
                        })
                        .join(' ');

                      const isPositive = results.total_net_profit >= 0;
                      const strokeColor = isPositive ? '#089981' : '#f23645';

                      return (
                        <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-full overflow-visible">
                          <polyline
                            fill="none"
                            stroke={strokeColor}
                            strokeWidth="2.5"
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            points={points}
                          />
                        </svg>
                      );
                    })()}
                  </div>
                </div>
              )}

              {/* Trade Log Table */}
              <div className="bg-dark-900 border border-slate-800 rounded-xl overflow-hidden">
                <div className="p-3 border-b border-slate-800 flex justify-between items-center text-xs">
                  <span className="font-bold text-white">Chronological Trade Log ({results.trades.length} Trades)</span>
                  <span className="text-[11px] text-slate-400">Includes STT, GST, SEBI & Brokerage</span>
                </div>

                <div className="overflow-x-auto max-h-64">
                  {results.trades.length === 0 ? (
                    <div className="p-6 text-center text-slate-500 text-xs">No trades triggered with current parameters.</div>
                  ) : (
                    <table className="w-full text-left text-xs font-mono">
                      <thead className="text-[10px] font-sans uppercase text-slate-400 bg-dark-800/80 sticky top-0">
                        <tr>
                          <th className="py-2 px-3">Entry Time</th>
                          <th className="py-2 px-3">Exit Time</th>
                          <th className="py-2 px-3 text-right">Qty</th>
                          <th className="py-2 px-3 text-right">Entry (₹)</th>
                          <th className="py-2 px-3 text-right">Exit (₹)</th>
                          <th className="py-2 px-3 text-right">Taxes (₹)</th>
                          <th className="py-2 px-3 text-right">Net PnL</th>
                          <th className="py-2 px-3 text-center">Result</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/60">
                        {results.trades.map((t, idx) => (
                          <tr key={idx} className="hover:bg-slate-800/30">
                            <td className="py-2 px-3 text-slate-400 font-sans">{t.entry_time}</td>
                            <td className="py-2 px-3 text-slate-400 font-sans">{t.exit_time}</td>
                            <td className="py-2 px-3 text-right text-slate-200">{t.quantity}</td>
                            <td className="py-2 px-3 text-right text-slate-200">₹{t.entry_price.toFixed(2)}</td>
                            <td className="py-2 px-3 text-right text-slate-200">₹{t.exit_price.toFixed(2)}</td>
                            <td className="py-2 px-3 text-right text-slate-400">₹{t.charges.toFixed(2)}</td>
                            <td className={`py-2 px-3 text-right font-bold ${t.net_pnl >= 0 ? 'text-trade-green' : 'text-trade-red'}`}>
                              {t.net_pnl >= 0 ? '+' : ''}₹{t.net_pnl.toFixed(2)} ({t.pnl_percentage}%)
                            </td>
                            <td className="py-2 px-3 text-center font-sans">
                              <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                                t.result === 'WIN' ? 'bg-emerald-950 text-emerald-400' : 'bg-rose-950 text-rose-400'
                              }`}>
                                {t.result}
                              </span>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
