import React, { useMemo, useState } from 'react';
import { Info, Download } from 'lucide-react';
import EquityChart from './EquityChart';

const inr = (v, sign = false) =>
  v == null ? '—' : `${sign && v > 0 ? '+' : ''}${v < 0 ? '-' : ''}₹${Math.abs(v).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`;
const pct = (v, sign = true) => (v == null ? '—' : `${sign && v > 0 ? '+' : ''}${v}%`);
const tone = (v) => (v == null ? 'text-slate-200' : v > 0 ? 'text-emerald-400' : v < 0 ? 'text-rose-400' : 'text-slate-200');

function Kpi({ label, value, cls, hint }) {
  return (
    <div className="bg-dark-900/70 border border-slate-800 rounded-lg px-3 py-2" title={hint}>
      <div className="text-[10px] uppercase tracking-wider text-slate-500 truncate">{label}</div>
      <div className={`font-mono text-sm font-semibold ${cls || 'text-slate-100'}`}>{value}</div>
    </div>
  );
}

function MonthlyHeatmap({ months }) {
  const byYear = useMemo(() => {
    const out = {};
    months.forEach(({ month, return_pct }) => {
      const [y, m] = month.split('-');
      (out[y] = out[y] || {})[Number(m)] = return_pct;
    });
    return out;
  }, [months]);
  const cell = (v) => {
    if (v == null) return 'bg-transparent text-slate-700';
    return v >= 0 ? 'text-emerald-100' : 'text-rose-100';
  };
  const bg = (v) => {
    if (v == null) return undefined;
    const a = 0.12 + Math.min(Math.abs(v) / 8, 1) * 0.55;
    return { backgroundColor: v >= 0 ? `rgba(34,197,94,${a})` : `rgba(244,63,94,${a})` };
  };
  const M = ['J', 'F', 'M', 'A', 'M', 'J', 'J', 'A', 'S', 'O', 'N', 'D'];
  return (
    <div className="overflow-x-auto">
      <table className="text-[10px] font-mono border-separate" style={{ borderSpacing: 2 }}>
        <thead>
          <tr>
            <th className="text-slate-500 font-normal pr-1 text-left">Year</th>
            {M.map((m, i) => <th key={i} className="text-slate-500 font-normal w-11">{m}</th>)}
          </tr>
        </thead>
        <tbody>
          {Object.entries(byYear).map(([y, row]) => (
            <tr key={y}>
              <td className="text-slate-400 pr-1">{y}</td>
              {M.map((_, i) => (
                <td key={i} className={`text-center rounded py-0.5 ${cell(row[i + 1])}`} style={bg(row[i + 1])}>
                  {row[i + 1] == null ? '' : row[i + 1].toFixed(1)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function downloadCsv(trades, symbol) {
  const cols = ['side', 'entry_time', 'exit_time', 'quantity', 'entry_price', 'exit_price', 'gross_pnl', 'charges', 'net_pnl', 'pnl_percentage', 'bars_held', 'exit_reason'];
  const csv = [cols.join(','), ...trades.map((t) => cols.map((c) => t[c]).join(','))].join('\n');
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = `${symbol}_backtest_trades.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

export default function BacktestResults({ r }) {
  const [tab, setTab] = useState('trades');
  const beat = r.total_return_pct - r.buy_hold_return_pct;

  return (
    <div className="space-y-4 select-text">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h3 className="text-base font-bold text-white">{r.symbol} · {r.strategy}</h3>
        <span className="text-[11px] font-mono text-slate-400">{r.interval} · {r.start} → {r.end} · {r.bars.toLocaleString()} bars</span>
      </div>

      {r.notes?.length > 0 && (
        <div className="space-y-1">
          {r.notes.map((n, i) => (
            <div key={i} className="flex items-start gap-1.5 text-[11px] text-amber-200 bg-amber-500/10 border border-amber-500/25 rounded-lg px-2.5 py-1.5">
              <Info size={12} className="mt-0.5 shrink-0" /> {n}
            </div>
          ))}
        </div>
      )}

      <div className="grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-6 gap-2">
        <Kpi label="Net profit" value={inr(r.total_net_profit, true)} cls={tone(r.total_net_profit)} />
        <Kpi label="Total return" value={pct(r.total_return_pct)} cls={tone(r.total_return_pct)} />
        <Kpi label="CAGR" value={pct(r.cagr_pct)} cls={tone(r.cagr_pct)} />
        <Kpi label="Buy & hold" value={pct(r.buy_hold_return_pct)} hint={`Strategy ${beat >= 0 ? 'beat' : 'lagged'} buy & hold by ${Math.abs(beat).toFixed(2)}%`} />
        <Kpi label="Max drawdown" value={`-${r.max_drawdown_pct}%`} cls="text-rose-400" />
        <Kpi label="Sharpe" value={r.sharpe_ratio} cls={r.sharpe_ratio >= 1 ? 'text-emerald-400' : r.sharpe_ratio < 0 ? 'text-rose-400' : ''} hint="Annualised, from bar returns" />
        <Kpi label="Trades" value={r.total_trades} />
        <Kpi label="Win rate" value={`${r.win_rate}%`} />
        <Kpi label="Profit factor" value={r.profit_factor ?? '—'} cls={r.profit_factor >= 1.5 ? 'text-emerald-400' : r.profit_factor != null && r.profit_factor < 1 ? 'text-rose-400' : ''} />
        <Kpi label="Expectancy / trade" value={inr(r.expectancy, true)} cls={tone(r.expectancy)} />
        <Kpi label="Sortino" value={r.sortino_ratio} />
        <Kpi label="Charges paid" value={inr(r.total_charges)} cls="text-amber-300" />
        <Kpi label="Avg win" value={inr(r.avg_win)} cls="text-emerald-400" />
        <Kpi label="Avg loss" value={inr(r.avg_loss)} cls="text-rose-400" />
        <Kpi label="Largest loss" value={inr(r.largest_loss)} cls="text-rose-400" />
        <Kpi label="Max losing streak" value={r.max_consecutive_losses} />
        <Kpi label="Avg bars held" value={r.avg_bars_held} />
        <Kpi label="Time in market" value={`${r.exposure_pct}%`} />
      </div>

      <div className="bg-dark-900/60 border border-slate-800 rounded-xl p-3">
        <EquityChart curve={r.equity_curve} initial={r.initial_capital} />
      </div>

      <div>
        <div className="flex items-center gap-1 border-b border-slate-800 mb-2">
          {[['trades', `Trades (${r.trades.length})`], ['monthly', 'Monthly returns']].map(([k, l]) => (
            <button key={k} onClick={() => setTab(k)} className={`px-3 py-1.5 text-xs font-semibold border-b-2 ${tab === k ? 'border-blue-500 text-blue-300' : 'border-transparent text-slate-400 hover:text-slate-200'}`}>{l}</button>
          ))}
          {tab === 'trades' && r.trades.length > 0 && (
            <button onClick={() => downloadCsv(r.trades, r.symbol)} className="ml-auto flex items-center gap-1 text-[11px] text-slate-400 hover:text-white px-2 py-1">
              <Download size={12} /> CSV
            </button>
          )}
        </div>
        {tab === 'monthly' ? (
          r.monthly_returns?.length ? <MonthlyHeatmap months={r.monthly_returns} /> : <div className="text-xs text-slate-500">No monthly data.</div>
        ) : r.trades.length === 0 ? (
          <div className="text-xs text-slate-500 py-4 text-center">No trades were taken.</div>
        ) : (
          <div className="overflow-x-auto max-h-80 overflow-y-auto border border-slate-800 rounded-lg">
            <table className="w-full text-[11px] font-mono">
              <thead className="sticky top-0 bg-dark-900 text-slate-400 uppercase text-[10px]">
                <tr>
                  {['Side', 'Entry', 'Exit', 'Qty', 'Entry ₹', 'Exit ₹', 'Net P&L', '%', 'Bars', 'Exit reason'].map((h) => (
                    <th key={h} className="px-2 py-1.5 text-left font-semibold whitespace-nowrap">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {r.trades.map((t, i) => (
                  <tr key={i} className="hover:bg-slate-800/30">
                    <td className={`px-2 py-1 font-bold ${t.side === 'LONG' ? 'text-emerald-400' : 'text-rose-400'}`}>{t.side}</td>
                    <td className="px-2 py-1 text-slate-400 whitespace-nowrap">{t.entry_time}</td>
                    <td className="px-2 py-1 text-slate-400 whitespace-nowrap">{t.exit_time}</td>
                    <td className="px-2 py-1 text-slate-300">{t.quantity}</td>
                    <td className="px-2 py-1 text-slate-200">{t.entry_price.toFixed(2)}</td>
                    <td className="px-2 py-1 text-slate-200">{t.exit_price.toFixed(2)}</td>
                    <td className={`px-2 py-1 font-semibold ${tone(t.net_pnl)}`}>{inr(t.net_pnl, true)}</td>
                    <td className={`px-2 py-1 ${tone(t.pnl_percentage)}`}>{pct(t.pnl_percentage)}</td>
                    <td className="px-2 py-1 text-slate-400">{t.bars_held}</td>
                    <td className="px-2 py-1 text-slate-400">{t.exit_reason.replace('_', ' ')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
