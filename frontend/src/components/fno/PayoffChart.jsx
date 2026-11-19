import React, { useMemo } from 'react';

/** Payoff at expiry (solid) and today (dashed) with zero line, spot marker and breakevens. Pure SVG. */
export default function PayoffChart({ data, height = 220 }) {
  const W = 640, H = height, PAD = { l: 56, r: 12, t: 12, b: 26 };
  const view = useMemo(() => {
    if (!data?.grid?.length) return null;
    const xs = data.grid;
    const all = [...data.expiry_payoff, ...data.today_payoff, 0];
    let lo = Math.min(...all), hi = Math.max(...all);
    if (hi - lo < 1) { hi += 1; lo -= 1; }
    const padY = (hi - lo) * 0.08;
    lo -= padY; hi += padY;
    const x = (v) => PAD.l + ((v - xs[0]) / (xs[xs.length - 1] - xs[0])) * (W - PAD.l - PAD.r);
    const y = (v) => PAD.t + (1 - (v - lo) / (hi - lo)) * (H - PAD.t - PAD.b);
    const path = (arr) => arr.map((v, i) => `${i ? 'L' : 'M'}${x(xs[i]).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
    // profit / loss fill under the expiry curve
    const area = `${path(data.expiry_payoff)} L${x(xs[xs.length - 1])},${y(0)} L${x(xs[0])},${y(0)} Z`;
    const ticks = 5;
    const yt = Array.from({ length: ticks }, (_, i) => lo + ((hi - lo) * i) / (ticks - 1));
    const xt = Array.from({ length: 5 }, (_, i) => xs[0] + ((xs[xs.length - 1] - xs[0]) * i) / 4);
    return { x, y, path, area, yt, xt, lo, hi };
  }, [data, H]);

  if (!view) return <div className="h-[220px] flex items-center justify-center text-xs text-slate-500">Add legs to see the payoff</div>;
  const { x, y, path, area, yt, xt } = view;
  const fmt = (v) => (Math.abs(v) >= 100000 ? `${(v / 100000).toFixed(1)}L` : Math.abs(v) >= 1000 ? `${(v / 1000).toFixed(1)}k` : v.toFixed(0));
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Strategy payoff chart">
      <defs>
        <clipPath id="above"><rect x="0" y="0" width={W} height={y(0)} /></clipPath>
        <clipPath id="below"><rect x="0" y={y(0)} width={W} height={H} /></clipPath>
      </defs>
      {yt.map((v, i) => (
        <g key={i}>
          <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} stroke="currentColor" className="text-slate-700/50" strokeWidth="0.5" />
          <text x={PAD.l - 6} y={y(v) + 3} textAnchor="end" className="fill-slate-400" fontSize="10">₹{fmt(v)}</text>
        </g>
      ))}
      {xt.map((v, i) => (
        <text key={i} x={x(v)} y={H - 8} textAnchor="middle" className="fill-slate-400" fontSize="10">{v.toFixed(0)}</text>
      ))}
      <path d={area} fill="rgba(8,153,129,0.18)" clipPath="url(#above)" />
      <path d={area} fill="rgba(242,54,69,0.16)" clipPath="url(#below)" />
      <line x1={PAD.l} x2={W - PAD.r} y1={y(0)} y2={y(0)} stroke="#94a3b8" strokeWidth="1" />
      <path d={path(data.today_payoff)} fill="none" stroke="#3b82f6" strokeWidth="1.5" strokeDasharray="5 4" />
      <path d={path(data.expiry_payoff)} fill="none" stroke="#f59e0b" strokeWidth="2" />
      <line x1={x(data.spot)} x2={x(data.spot)} y1={PAD.t} y2={H - PAD.b} stroke="#a855f7" strokeWidth="1" strokeDasharray="3 3" />
      <text x={x(data.spot) + 4} y={PAD.t + 10} className="fill-purple-400" fontSize="10">Spot {data.spot.toFixed(0)}</text>
      {data.breakevens.map((b) => (
        <g key={b}>
          <circle cx={x(b)} cy={y(0)} r="3.5" fill="#f59e0b" />
          <text x={x(b)} y={y(0) - 7} textAnchor="middle" className="fill-amber-400" fontSize="10">{b.toFixed(0)}</text>
        </g>
      ))}
      <g fontSize="10">
        <line x1={W - 200} x2={W - 184} y1={PAD.t + 6} y2={PAD.t + 6} stroke="#f59e0b" strokeWidth="2" />
        <text x={W - 180} y={PAD.t + 9} className="fill-slate-300">At expiry</text>
        <line x1={W - 116} x2={W - 100} y1={PAD.t + 6} y2={PAD.t + 6} stroke="#3b82f6" strokeWidth="1.5" strokeDasharray="5 4" />
        <text x={W - 96} y={PAD.t + 9} className="fill-slate-300">Today (T+0)</text>
      </g>
    </svg>
  );
}
