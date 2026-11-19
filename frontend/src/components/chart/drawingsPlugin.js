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
      const { selectedId } = this._source._getHoveredOrSelected?.() || {};

      const mapper = makeTimeMapper(series);
      const allDrawings = [...drawings, ...(current ? [current] : [])].map((d) => resolveDrawing(d, mapper));
      if (!allDrawings.length) return;

      // Helper to convert logical bar index to local canvas X coordinate
      const logicalToX = (logical) => {
        if (logical == null) return null;
        const lFloor = Math.floor(logical);
        const lCeil = Math.ceil(logical);
        if (lFloor === lCeil) {
          return timeScale.logicalToCoordinate(logical);
        }
        const x0 = timeScale.logicalToCoordinate(lFloor);
        const x1 = timeScale.logicalToCoordinate(lCeil);
        if (x0 != null && x1 != null) {
          return x0 + (logical - lFloor) * (x1 - x0);
        }
        const range = timeScale.getVisibleLogicalRange();
        if (range && range.to !== range.from) {
          const rx0 = timeScale.logicalToCoordinate(Math.floor(range.from));
          const rx1 = timeScale.logicalToCoordinate(Math.floor(range.to));
          if (rx0 != null && rx1 != null) {
            const step = (rx1 - rx0) / (range.to - range.from);
            return rx0 + (logical - range.from) * step;
          }
        }
        return timeScale.logicalToCoordinate(Math.round(logical));
      };

      // Helper to convert series price to local canvas Y coordinate
      const priceToY = (price) => {
        if (price == null) return null;
        return series.priceToCoordinate(price);
      };

      const canvasWidth = scope.mediaSize.width;

      allDrawings.forEach((d) => {
        // A horizontal line only needs its price; never hide it because its anchor bar is off-screen
        const x1 = logicalToX(d.l1) ?? (d.type === 'ray' ? canvasWidth / 2 : null);
        const y1 = priceToY(d.p1);
        const x2 = logicalToX(d.l2);
        const y2 = priceToY(d.p2);

        if (x1 == null || y1 == null) return;
        const isSelected = d.id && d.id === selectedId;

        ctx.save();

        if (d.type === 'trendline') {
          if (x2 == null || y2 == null) {
            ctx.restore();
            return;
          }
          ctx.beginPath();
          ctx.moveTo(x1, y1);
          ctx.lineTo(x2, y2);
          ctx.strokeStyle = isSelected ? '#60a5fa' : '#38bdf8';
          ctx.lineWidth = isSelected ? 3 : 2;
          ctx.stroke();

          // Anchor points / Drag handles
          if (isSelected) {
            // Enhanced TradingView Handles
            [
              [x1, y1],
              [x2, y2],
            ].forEach(([hx, hy]) => {
              ctx.fillStyle = '#2563eb';
              ctx.beginPath();
              ctx.arc(hx, hy, 6, 0, Math.PI * 2);
              ctx.fill();
              ctx.strokeStyle = '#ffffff';
              ctx.lineWidth = 2;
              ctx.stroke();
            });
          } else {
            ctx.fillStyle = '#38bdf8';
            ctx.beginPath();
            ctx.arc(x1, y1, 3.5, 0, Math.PI * 2);
            ctx.arc(x2, y2, 3.5, 0, Math.PI * 2);
            ctx.fill();
          }
        } else if (d.type === 'ray') {
          // Horizontal line: infinite in BOTH directions, across the whole pane (TradingView "Horizontal Line")
          ctx.beginPath();
          ctx.moveTo(0, y1);
          ctx.lineTo(canvasWidth, y1);
          ctx.strokeStyle = isSelected ? '#fbbf24' : '#f59e0b';
          ctx.lineWidth = isSelected ? 2 : 1.5;
          ctx.stroke();

          if (isSelected) {
            // Grab handle where it was placed (clamped into view) - drag anywhere on the line to move it
            const hx = Math.min(Math.max(x1, 12), canvasWidth - 12);
            ctx.fillStyle = '#d97706';
            ctx.beginPath();
            ctx.arc(hx, y1, 6, 0, Math.PI * 2);
            ctx.fill();
            ctx.strokeStyle = '#ffffff';
            ctx.lineWidth = 2;
            ctx.stroke();
          }
        } else if (d.type === 'rectangle') {
          if (x2 == null || y2 == null) {
            ctx.restore();
            return;
          }
          const left = Math.min(x1, x2);
          const top = Math.min(y1, y2);
          const width = Math.abs(x2 - x1);
          const height = Math.abs(y2 - y1);

          ctx.fillStyle = isSelected ? 'rgba(96, 165, 250, 0.22)' : 'rgba(56, 189, 248, 0.12)';
          ctx.fillRect(left, top, width, height);

          ctx.strokeStyle = isSelected ? '#60a5fa' : '#38bdf8';
          ctx.lineWidth = isSelected ? 2.5 : 1.5;
          ctx.strokeRect(left, top, width, height);

          // Corner anchor handles if selected
          if (isSelected) {
            [
              [x1, y1],
              [x2, y2],
              [x1, y2],
              [x2, y1],
            ].forEach(([cx, cy]) => {
              ctx.fillStyle = '#2563eb';
              ctx.beginPath();
              ctx.arc(cx, cy, 5.5, 0, Math.PI * 2);
              ctx.fill();
              ctx.strokeStyle = '#ffffff';
              ctx.lineWidth = 1.5;
              ctx.stroke();
            });
          }
        } else if (d.type === 'fibonacci') {
          if (x2 == null || y2 == null) {
            ctx.restore();
            return;
          }
          const startY = y1;
          const endY = y2;
          const diffY = endY - startY;
          const startPrice = d.p1;
          const endPrice = d.p2;
          const diffPrice = endPrice - startPrice;

          const levels = [
            { r: 0.0, label: '0.0%', color: '#94a3b8' },
            { r: 0.236, label: '23.6%', color: '#f87171' },
            { r: 0.382, label: '38.2%', color: '#fbbf24' },
            { r: 0.5, label: '50.0%', color: '#34d399' },
            { r: 0.618, label: '61.8% (Golden)', color: '#38bdf8' },
            { r: 0.786, label: '78.6%', color: '#a78bfa' },
            { r: 1.0, label: '100.0%', color: '#94a3b8' },
          ];

          const startX = Math.min(x1, x2);

          // Diagonal connection guide
          ctx.beginPath();
          ctx.moveTo(x1, y1);
          ctx.lineTo(x2, y2);
          ctx.strokeStyle = 'rgba(148, 163, 184, 0.4)';
          ctx.lineWidth = 1;
          ctx.setLineDash([2, 4]);
          ctx.stroke();

          levels.forEach((lvl) => {
            const y = startY + diffY * lvl.r;
            const lvlPrice = startPrice + diffPrice * lvl.r;

            ctx.beginPath();
            ctx.moveTo(Math.max(0, startX - 20), y);
            ctx.lineTo(canvasWidth, y);
            ctx.strokeStyle = lvl.color;
            ctx.lineWidth = lvl.r === 0.618 ? 2 : 1;
            ctx.setLineDash([4, 4]);
            ctx.stroke();

            // Label with price
            ctx.fillStyle = lvl.color;
            ctx.font = '10px monospace';
            ctx.fillText(`Fib ${lvl.label} (₹${lvlPrice?.toFixed(2)})`, Math.max(10, startX), y - 4);
          });

          if (isSelected) {
            [
              [x1, y1],
              [x2, y2],
            ].forEach(([hx, hy]) => {
              ctx.fillStyle = '#2563eb';
              ctx.beginPath();
              ctx.arc(hx, hy, 5.5, 0, Math.PI * 2);
              ctx.fill();
              ctx.strokeStyle = '#ffffff';
              ctx.lineWidth = 1.5;
              ctx.stroke();
            });
          }
        }

        ctx.restore();
      });
    });
  }
}

