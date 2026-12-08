/* Drawing tools (trend lines, Fibonacci, rectangles...) rendered as a lightweight-charts series primitive. */

// Drawings are stored in TIME (unix seconds) + price, not bar index, so a shape drawn on the 1D chart lands on the same
// dates/prices on 1m, 5m, 1h... (it just covers more or fewer bars). These helpers convert between a (fractional)
// logical bar index and time using the series' own bars, interpolating inside the data and extrapolating past either end.
export function makeTimeMapper(series, fallbackStep = 60) {
  let times = [];
  try { times = (series?.data?.() || []).map((b) => b.time).filter((t) => typeof t === 'number'); } catch { times = []; }
  const n = times.length;
  const stepAt = (i) => (n > 1 ? Math.max(1, times[i + 1] - times[i]) : fallbackStep);
  const headStep = n > 1 ? stepAt(0) : fallbackStep;
  const tailStep = n > 1 ? stepAt(n - 2) : fallbackStep;
  const toLogical = (t) => {
    if (t == null || !n) return null;
    if (t <= times[0]) return (t - times[0]) / headStep;
    if (t >= times[n - 1]) return n - 1 + (t - times[n - 1]) / tailStep;
    let lo = 0, hi = n - 1;
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (times[mid] <= t) lo = mid; else hi = mid; }
    return lo + (t - times[lo]) / (times[hi] - times[lo]);
  };
  const toTime = (l) => {
    if (l == null || !n) return null;
    if (l <= 0) return times[0] + l * headStep;
    if (l >= n - 1) return times[n - 1] + (l - (n - 1)) * tailStep;
    const i = Math.floor(l);
    return times[i] + (l - i) * (times[i + 1] - times[i]);
  };
  return { toLogical, toTime, ready: n > 0 };
}

// Pixel X for a (possibly fractional) bar position. lightweight-charts' logicalToCoordinate only handles whole bar
// numbers (a fraction comes back as 0), and a drawing made on another timeframe usually sits between bars here,
// so interpolate between the two neighbouring bars. Rendering AND click hit-testing must both use this.
export function logicalToPixel(timeScale, logical) {
  if (logical == null || !Number.isFinite(logical)) return null;
  const lFloor = Math.floor(logical);
  const lCeil = Math.ceil(logical);
  if (lFloor === lCeil) return timeScale.logicalToCoordinate(logical);
  const x0 = timeScale.logicalToCoordinate(lFloor);
  const x1 = timeScale.logicalToCoordinate(lCeil);
  if (x0 != null && x1 != null) return x0 + (logical - lFloor) * (x1 - x0);
  return timeScale.logicalToCoordinate(Math.round(logical));
}

// A drawing with logical coordinates for the CURRENT chart (old drawings saved before times were added keep l1/l2)
export function resolveDrawing(d, m) {
  if (!d || !m?.ready || d.t1 == null) return d;
  return { ...d, l1: m.toLogical(d.t1), l2: m.toLogical(d.t2 ?? d.t1) };
}

// ==================== TRADINGVIEW DRAWINGS PRIMITIVE PLUGIN ====================
// Implements Lightweight Charts v5 ISeriesPrimitive so that shapes are drawn directly
// into the chart rendering pipeline and automatically follow pan, zoom, scale, and scroll!
export class TradingViewDrawingsPlugin {
  constructor(getDrawings, getCurrentDrawing, getHoveredOrSelected) {
    this._getDrawings = getDrawings;
    this._getCurrentDrawing = getCurrentDrawing;
    this._getHoveredOrSelected = getHoveredOrSelected;
    this._paneViews = [new DrawingsPaneView(this)];
  }

  attached({ chart, series, requestUpdate }) {
    this._chart = chart;
    this._series = series;
    this._requestUpdate = requestUpdate;
  }

  detached() {
    this._chart = null;
    this._series = null;
    this._requestUpdate = null;
  }

  updateAllViews() {}

  paneViews() {
    return this._paneViews;
  }

  // Price tag on the right axis for every horizontal line (like TradingView)
  priceAxisViews() {
    const series = this._series;
    if (!series) return [];
    const { selectedId } = this._getHoveredOrSelected?.() || {};
    const cur = this._getCurrentDrawing?.();
    return [...(this._getDrawings() || []), ...(cur ? [cur] : [])]
      .filter((d) => d.type === 'ray' && d.p1 != null)
      .map((d) => {
        const sel = d.id === selectedId;
        return {
          coordinate: () => series.priceToCoordinate(d.p1) ?? -100,
          text: () => d.p1.toFixed(2),
          textColor: () => '#111827',
          backColor: () => (sel ? '#fbbf24' : '#f59e0b'),
          visible: () => true,
          tickVisible: () => true,
        };
      });
  }

  timeAxisViews() {
    return [];
  }

  requestUpdate() {
    this._requestUpdate?.();
  }
}

class DrawingsPaneView {
  constructor(source) {
    this._source = source;
  }

  zOrder() {
    return 'top';
  }

  renderer() {
    return new DrawingsRenderer(this._source);
  }
}

// ---- TradingView look ----
const HANDLE_BLUE = '#2962ff';
const RECT_STROKE = '#9c27b0';
const RECT_FILL = 'rgba(156, 39, 176, 0.18)';
// Fibonacci levels with TradingView's palette: line colour + translucent band to the next level
export const FIB_LEVELS = [
  { r: 0, color: '#787b86' },
  { r: 0.236, color: '#f23645' },
  { r: 0.382, color: '#ff9800' },
  { r: 0.5, color: '#4caf50' },
  { r: 0.618, color: '#089981' },
  { r: 0.786, color: '#00bcd4' },
  { r: 1, color: '#787b86' },
  { r: 1.618, color: '#2962ff' },
];

const hexToRgba = (hex, a) => {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
};

// Handle positions of a rectangle in pixels (corners + edge midpoints), shared by the renderer and hit-testing
export function rectangleHandles(x1, y1, x2, y2) {
  const xl = Math.min(x1, x2), xr = Math.max(x1, x2), yt = Math.min(y1, y2), yb = Math.max(y1, y2);
  const xm = (xl + xr) / 2, ym = (yt + yb) / 2;
  const L = x1 <= x2 ? 1 : 2, R = 3 - L, T = y1 <= y2 ? 1 : 2, B = 3 - T;   // which stored point owns each side
  return [
    { x: xl, y: yt, set: { l: L, p: T }, shape: 'circle', cursor: 'nwse-resize' },
    { x: xr, y: yt, set: { l: R, p: T }, shape: 'circle', cursor: 'nesw-resize' },
    { x: xl, y: yb, set: { l: L, p: B }, shape: 'circle', cursor: 'nesw-resize' },
    { x: xr, y: yb, set: { l: R, p: B }, shape: 'circle', cursor: 'nwse-resize' },
    { x: xm, y: yt, set: { p: T }, shape: 'square', cursor: 'ns-resize' },
    { x: xm, y: yb, set: { p: B }, shape: 'square', cursor: 'ns-resize' },
    { x: xl, y: ym, set: { l: L }, shape: 'square', cursor: 'ew-resize' },
    { x: xr, y: ym, set: { l: R }, shape: 'square', cursor: 'ew-resize' },
  ];
}

// Long / Short Position tool (TradingView style). Stored as: p1 = entry, p2 = take-profit, p3 = stop-loss,
// l1/t1 and l2/t2 = left and right edges. Handles: entry (left, moves entry + start), target and stop (left squares),
// width (right edge at entry).
const POS_TARGET = '#089981';
const POS_STOP = '#f23645';
export function positionHandles(x1, x2, yE, yT, yS) {
  const L = x1 <= x2 ? 1 : 2, R = 3 - L;
  const xl = Math.min(x1, x2), xr = Math.max(x1, x2);
  return [
    { x: xl, y: yE, set: { l: L, p: 1 }, shape: 'circle', cursor: 'move' },
    { x: xl, y: yT, set: { p: 2 }, shape: 'square', cursor: 'ns-resize' },
    { x: xl, y: yS, set: { p: 3 }, shape: 'square', cursor: 'ns-resize' },
    { x: xr, y: yE, set: { l: R }, shape: 'square', cursor: 'ew-resize' },
  ];
}

// Risk/reward numbers shown on a position drawing
export function positionStats(d) {
  const entry = d.p1, target = d.p2, stop = d.p3;
  const reward = Math.abs(target - entry), risk = Math.abs(entry - stop);
  return {
    reward, risk,
    rewardPct: entry ? (reward / entry) * 100 : 0,
    riskPct: entry ? (risk / entry) * 100 : 0,
    rr: risk > 0 ? reward / risk : 0,
  };
}

function labelBox(ctx, text, cx, cy, bg, fg = '#ffffff') {
  const tw = ctx.measureText(text).width;
  const w = tw + 12, h = 18;
  ctx.fillStyle = bg;
  ctx.beginPath();
  if (ctx.roundRect) ctx.roundRect(cx - w / 2, cy - h / 2, w, h, 3);
  else ctx.rect(cx - w / 2, cy - h / 2, w, h);
  ctx.fill();
  ctx.fillStyle = fg;
  ctx.textAlign = 'center';
  ctx.fillText(text, cx, cy + 0.5);
  ctx.textAlign = 'left';
}

// Horizontal extent of a Fibonacci drawing (between its two anchors, like TradingView's default)
export function fibExtent(x1, x2) {
  return { left: Math.min(x1, x2), right: Math.max(x1, x2) };
}

function drawHandle(ctx, x, y, shape = 'circle') {
  ctx.save();
  ctx.setLineDash([]);
  ctx.lineWidth = 1.5;
  ctx.strokeStyle = HANDLE_BLUE;
  ctx.fillStyle = '#0f172a';
  ctx.beginPath();
  if (shape === 'square') {
    const r = 4.5;
    if (ctx.roundRect) ctx.roundRect(x - r, y - r, r * 2, r * 2, 2);
    else ctx.rect(x - r, y - r, r * 2, r * 2);
  } else {
    ctx.arc(x, y, 5, 0, Math.PI * 2);
  }
  ctx.fill();
  ctx.stroke();
  ctx.restore();
}

// Crisp 1px lines: put them on the half pixel
const crisp = (v) => Math.round(v) + 0.5;

class DrawingsRenderer {
  constructor(source) {
    this._source = source;
  }

  draw(target) {
    target.useMediaCoordinateSpace((scope) => {
      const ctx = scope.context;
      const chart = this._source._chart;
      const series = this._source._series;
      if (!chart || !series) return;

      const timeScale = chart.timeScale();
      const drawings = this._source._getDrawings() || [];
      const current = this._source._getCurrentDrawing?.();
      const { selectedId, hoveredId } = this._source._getHoveredOrSelected?.() || {};

      const mapper = makeTimeMapper(series);
      const allDrawings = [...drawings, ...(current ? [current] : [])].map((d) => resolveDrawing(d, mapper));
      if (!allDrawings.length) return;

      const logicalToX = (logical) => logicalToPixel(timeScale, logical);
      const priceToY = (price) => (price == null ? null : series.priceToCoordinate(price));
      const canvasWidth = scope.mediaSize.width;
      const fmt = (v) => (v == null ? '' : v.toFixed(2));

      allDrawings.forEach((d) => {
        // A horizontal line only needs its price; never hide it because its anchor bar is off-screen
        const x1 = logicalToX(d.l1) ?? (d.type === 'ray' ? canvasWidth / 2 : null);
        const y1 = priceToY(d.p1);
        const x2 = logicalToX(d.l2);
        const y2 = priceToY(d.p2);
        if (x1 == null || y1 == null) return;
        const isSelected = !!d.id && d.id === selectedId;
        const showHandles = isSelected || (!!d.id && (d.id === hoveredId || d.id === current?.id));

        ctx.save();
        ctx.lineJoin = 'round';
        ctx.lineCap = 'round';

        if (d.type === 'trendline') {
          if (x2 == null || y2 == null) { ctx.restore(); return; }
          ctx.beginPath();
          ctx.moveTo(x1, y1);
          ctx.lineTo(x2, y2);
          ctx.strokeStyle = d.color || HANDLE_BLUE;
          ctx.lineWidth = isSelected ? 2.5 : 2;
          ctx.stroke();
          if (showHandles) { drawHandle(ctx, x1, y1); drawHandle(ctx, x2, y2); }
        } else if (d.type === 'ray') {
          // Horizontal line: infinite in BOTH directions, across the whole pane (TradingView "Horizontal Line")
          const y = crisp(y1);
          ctx.beginPath();
          ctx.moveTo(0, y);
          ctx.lineTo(canvasWidth, y);
          ctx.strokeStyle = d.color || '#f59e0b';
          ctx.lineWidth = isSelected ? 2 : 1.5;
          ctx.stroke();
          if (showHandles) drawHandle(ctx, Math.min(Math.max(x1, 12), canvasWidth - 12), y1);
        } else if (d.type === 'rectangle') {
          if (x2 == null || y2 == null) { ctx.restore(); return; }
          const left = crisp(Math.min(x1, x2));
          const top = crisp(Math.min(y1, y2));
          const width = Math.round(Math.abs(x2 - x1));
          const height = Math.round(Math.abs(y2 - y1));
          ctx.fillStyle = d.fillColor || RECT_FILL;
          ctx.fillRect(left, top, width, height);
          ctx.strokeStyle = d.color || RECT_STROKE;
          ctx.lineWidth = isSelected ? 2 : 1.5;
          ctx.strokeRect(left, top, width, height);
          if (showHandles && !d.temp) rectangleHandles(x1, y1, x2, y2).forEach((h) => drawHandle(ctx, h.x, h.y, h.shape));
        } else if (d.type === 'fibonacci') {
          if (x2 == null || y2 == null) { ctx.restore(); return; }
          const { left, right } = fibExtent(x1, x2);
          const diffY = y2 - y1;
          const diffPrice = (d.p2 ?? 0) - (d.p1 ?? 0);
          const levels = FIB_LEVELS.map((lvl) => ({ ...lvl, y: y1 + diffY * (1 - lvl.r), price: d.p2 - diffPrice * lvl.r }));
          // Retracement is measured back from the end of the move: 0 at the second click, 1 at the first

          // Bands between consecutive levels
          for (let i = 0; i < levels.length - 1; i++) {
            const a = levels[i], b = levels[i + 1];
            ctx.fillStyle = hexToRgba(b.color, 0.12);
            ctx.fillRect(left, Math.min(a.y, b.y), right - left, Math.abs(b.y - a.y));
          }
          // Trend line between the two clicks
          ctx.beginPath();
          ctx.setLineDash([4, 4]);
          ctx.moveTo(x1, y1);
          ctx.lineTo(x2, y2);
          ctx.strokeStyle = 'rgba(148, 163, 184, 0.75)';
          ctx.lineWidth = 1;
          ctx.stroke();
          ctx.setLineDash([]);

          // Level lines + labels ("0.618 (1,234.50)") left of the box, in the level colour
          ctx.font = '600 11px Inter, system-ui, sans-serif';
          ctx.textBaseline = 'middle';
          levels.forEach((lvl) => {
            const y = crisp(lvl.y);
            ctx.beginPath();
            ctx.moveTo(left, y);
            ctx.lineTo(right, y);
            ctx.strokeStyle = lvl.color;
            ctx.lineWidth = lvl.r === 0.618 || lvl.r === 0.5 ? 1.5 : 1;
            ctx.stroke();
            const label = `${lvl.r} (${fmt(lvl.price)})`;
            const tw = ctx.measureText(label).width;
            const lx = left - tw - 8 > 2 ? left - tw - 8 : left + 4;   // outside on the left, else just inside
            ctx.fillStyle = 'rgba(15, 23, 42, 0.75)';
            ctx.fillRect(lx - 3, y - 8, tw + 6, 16);
            ctx.fillStyle = lvl.color === '#787b86' ? '#b2b5be' : lvl.color;
            ctx.fillText(label, lx, y);
          });
          if (showHandles) { drawHandle(ctx, x1, y1); drawHandle(ctx, x2, y2); }
        } else if (d.type === 'long' || d.type === 'short') {
          const yT = priceToY(d.p2), yS = priceToY(d.p3);
          if (x2 == null || yT == null || yS == null) { ctx.restore(); return; }
          const left = Math.round(Math.min(x1, x2)), right = Math.round(Math.max(x1, x2)), w = right - left;
          const yE = y1;
          // Profit zone (green) and loss zone (red), split at the entry price
          ctx.fillStyle = hexToRgba(POS_TARGET, isSelected ? 0.28 : 0.2);
          ctx.fillRect(left, Math.min(yE, yT), w, Math.abs(yT - yE));
          ctx.fillStyle = hexToRgba(POS_STOP, isSelected ? 0.28 : 0.2);
          ctx.fillRect(left, Math.min(yE, yS), w, Math.abs(yS - yE));
          if (isSelected) {
            ctx.strokeStyle = hexToRgba(POS_TARGET, 0.9);
            ctx.lineWidth = 1;
            ctx.strokeRect(crisp(left), crisp(Math.min(yE, yT)), w, Math.round(Math.abs(yT - yE)));
            ctx.strokeStyle = hexToRgba(POS_STOP, 0.9);
            ctx.strokeRect(crisp(left), crisp(Math.min(yE, yS)), w, Math.round(Math.abs(yS - yE)));
          }
          // Entry line
          ctx.beginPath();
          ctx.moveTo(left, crisp(yE));
          ctx.lineTo(right, crisp(yE));
          ctx.strokeStyle = '#b2b5be';
          ctx.lineWidth = 1;
          ctx.stroke();

          // Labels (only when the drawing is wide enough to read): target, stop and risk/reward
          const st = positionStats(d);
          const cx = left + w / 2;
          ctx.font = '600 11px Inter, system-ui, sans-serif';
          ctx.textBaseline = 'middle';
          if (showHandles || w > 120) {
            const tOut = yT < yE ? yT - 12 : yT + 12;   // outside the zone, beyond its far edge
            const sOut = yS < yE ? yS - 12 : yS + 12;
            labelBox(ctx, `Target: ${fmt(d.p2)} (${st.rewardPct.toFixed(2)}%) ${fmt(st.reward)}`, cx, tOut, POS_TARGET);
            labelBox(ctx, `Stop: ${fmt(d.p3)} (${st.riskPct.toFixed(2)}%) ${fmt(st.risk)}`, cx, sOut, POS_STOP);
            const side = d.type === 'long' ? 'Long' : 'Short';
            labelBox(ctx, `${side} ${fmt(d.p1)} · Risk/Reward ${st.rr.toFixed(2)}`, cx, yE, 'rgba(30, 41, 59, 0.92)', '#e2e8f0');
          }
          if (showHandles) positionHandles(x1, x2, yE, yT, yS).forEach((h) => drawHandle(ctx, h.x, h.y, h.shape));
        }

        ctx.restore();
      });
    });
  }
}
