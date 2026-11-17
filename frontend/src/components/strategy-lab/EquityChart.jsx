import React, { useMemo, useRef, useState } from 'react';

// Lightweight responsive SVG chart: equity line (top) + drawdown area (bottom), with hover readout.
export default function EquityChart({ curve = [], initial = 100000, height = 260 }) {
  const ref = useRef(null);
  const [hover, setHover] = useState(null);
  const W = 1000;
  const eqH = height * 0.68;
  const ddTop = eqH + 14;
  const ddH = height - ddTop - 4;

  const geo = useMemo(() => {
    if (curve.length < 2) return null;
    const eq = curve.map((p) => p.equity);
    const dd = curve.map((p) => p.drawdown);
    const min = Math.min(initial, ...eq);
    const max = Math.max(initial, ...eq);
    const pad = (max - min) * 0.08 || max * 0.02;
    const lo = min - pad;
    const hi = max + pad;
    const minDD = Math.min(-0.01, ...dd);
    const x = (i) => (i / (curve.length - 1)) * W;
    const y = (v) => eqH - ((v - lo) / (hi - lo)) * eqH;
    const yd = (v) => ddTop + (v / minDD) * ddH;
    const line = eq.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join('');
    const area = `${line}L${W},${eqH}L0,${eqH}Z`;
    const ddPath = `M0,${ddTop}` + dd.map((v, i) => `L${x(i).toFixed(1)},${yd(v).toFixed(1)}`).join('') + `L${W},${ddTop}Z`;
    return { line, area, ddPath, x, y, yd, baseY: y(initial), minDD, lo, hi };
  }, [curve, initial, eqH, ddTop, ddH]);

  if (!geo) return <div className="h-40 flex items-center justify-center text-xs text-slate-500">Not enough data to chart.</div>;
  const up = curve[curve.length - 1].equity >= initial;
  const stroke = up ? '#22c55e' : '#f43f5e';

  const onMove = (e) => {
    const rect = ref.current.getBoundingClientRect();
    const i = Math.round(((e.clientX - rect.left) / rect.width) * (curve.length - 1));
    setHover(Math.max(0, Math.min(curve.length - 1, i)));
  };
  const hp = hover != null ? curve[hover] : null;

  return (
    <div className="relative select-none">
      <svg
        ref={ref}
        viewBox={`0 0 ${W} ${height}`}
        preserveAspectRatio="none"
        className="w-full"
        style={{ height }}
        onMouseMove={onMove}
        onMouseLeave={() => setHover(null)}
        role="img"
        aria-label="Equity curve and drawdown"
      >
        <defs>
          <linearGradient id="eqFill" x1="0" x2="0" y1="0" y2="1">
            <stop offset="0%" stopColor={stroke} stopOpacity="0.25" />
            <stop offset="100%" stopColor={stroke} stopOpacity="0" />
          </linearGradient>
        </defs>
        <line x1="0" x2={W} y1={geo.baseY} y2={geo.baseY} stroke="#475569" strokeDasharray="4 4" strokeWidth="1" vectorEffect="non-scaling-stroke" />
        <path d={geo.area} fill="url(#eqFill)" />
        <path d={geo.line} fill="none" stroke={stroke} strokeWidth="1.8" vectorEffect="non-scaling-stroke" />
        <line x1="0" x2={W} y1={ddTop} y2={ddTop} stroke="#334155" strokeWidth="1" vectorEffect="non-scaling-stroke" />
        <path d={geo.ddPath} fill="#f43f5e" fillOpacity="0.35" />
        {hp && (
          <>
            <line x1={geo.x(hover)} x2={geo.x(hover)} y1="0" y2={height} stroke="#94a3b8" strokeWidth="1" vectorEffect="non-scaling-stroke" />
            <circle cx={geo.x(hover)} cy={geo.y(hp.equity)} r="4" fill={stroke} vectorEffect="non-scaling-stroke" />
          </>
        )}
      </svg>
      <div className="absolute left-2 top-1 text-[10px] font-mono text-slate-500">Equity</div>
      <div className="absolute left-2 text-[10px] font-mono text-slate-500" style={{ top: ddTop + 2 }}>Drawdown (max {geo.minDD.toFixed(1)}%)</div>
      {hp && (
        <div className="absolute right-2 top-1 bg-dark-950/90 border border-slate-700 rounded px-2 py-1 text-[10px] font-mono text-slate-200">
          {hp.time} · ₹{hp.equity.toLocaleString('en-IN', { maximumFractionDigits: 0 })} · DD {hp.drawdown}%
        </div>
      )}
      <div className="flex justify-between text-[10px] font-mono text-slate-500 mt-0.5">
        <span>{curve[0].time.slice(0, 10)}</span>
        <span>{curve[curve.length - 1].time.slice(0, 10)}</span>
      </div>
    </div>
  );
}
