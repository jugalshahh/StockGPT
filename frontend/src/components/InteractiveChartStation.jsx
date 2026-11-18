import React, { useEffect, useRef, useState, useCallback, useMemo } from 'react';
import {
  createChart,
  CandlestickSeries,
  LineSeries,
  HistogramSeries,
  ColorType,
  CrosshairMode,
  createSeriesMarkers
} from 'lightweight-charts';
import {
  MousePointer,
  Minus,
  ArrowRight,
  Square,
  Layers,
  Trash2,
  Undo2,
  Redo2
} from 'lucide-react';
import { calculateEMA, calculateVWAP, calculateRSI } from '../utils/indicators';
import { useTheme, getTheme, CHART_THEMES } from '../theme';

// ==================== TRADINGVIEW DRAWINGS PRIMITIVE PLUGIN ====================
// Implements Lightweight Charts v5 ISeriesPrimitive so that shapes are drawn directly
// into the chart rendering pipeline and automatically follow pan, zoom, scale, and scroll!
class TradingViewDrawingsPlugin {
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

  priceAxisViews() {
    return [];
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

      const allDrawings = [...drawings, ...(current ? [current] : [])];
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
        const x1 = logicalToX(d.l1);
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
          // Horizontal Ray: extends rightwards across the chart
          ctx.beginPath();
          ctx.moveTo(x1, y1);
          ctx.lineTo(canvasWidth, y1);
          ctx.strokeStyle = isSelected ? '#fbbf24' : '#f59e0b';
          ctx.lineWidth = isSelected ? 2.5 : 1.5;
          ctx.setLineDash([5, 5]);
          ctx.stroke();

          // Anchor point at start
          if (isSelected) {
            ctx.fillStyle = '#d97706';
            ctx.beginPath();
            ctx.arc(x1, y1, 6, 0, Math.PI * 2);
            ctx.fill();
            ctx.strokeStyle = '#ffffff';
            ctx.lineWidth = 2;
            ctx.stroke();
          } else {
            ctx.fillStyle = '#f59e0b';
            ctx.beginPath();
            ctx.arc(x1, y1, 4, 0, Math.PI * 2);
            ctx.fill();
          }

          // Price Tag label on ray
          ctx.fillStyle = isSelected ? '#fbbf24' : '#f59e0b';
          ctx.font = '10px monospace';
          ctx.fillText(`₹${d.p1?.toFixed(2)}`, x1 + 10, y1 - 4);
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

// ==================== MAIN COMPONENT ====================

export default function InteractiveChartStation({
  symbol = 'RELIANCE',
  candles = [],
  currentTick = null,
  isMarketOpen = true,
  timeframe = '5m',
  highlightRequest = null,
  signalMarkers = null,
}) {
  const chartContainerRef = useRef(null);
  const rsiContainerRef = useRef(null);
  const markersApiRef = useRef(null);
  const zoomedForRef = useRef(null);

  // Chart & Series Instances
  const chartRef = useRef(null);
  const candleSeriesRef = useRef(null);
  const volumeSeriesRef = useRef(null);
  const ema9SeriesRef = useRef(null);
  const ema21SeriesRef = useRef(null);
  const ema50SeriesRef = useRef(null);
  const vwapSeriesRef = useRef(null);
  const pluginRef = useRef(null);

  // RSI Chart Instances
  const rsiChartRef = useRef(null);
  const rsiSeriesRef = useRef(null);

  // Active Tool state: 'select', 'trendline', 'ray', 'rectangle', 'fibonacci'
  const [activeTool, setActiveTool] = useState('select');

  // Hovered Candle State for TradingView-style OHLC bar inspection
  const [hoveredCandle, setHoveredCandle] = useState(null);

  // Drawing state (logical & price coordinates)
  const [drawings, setDrawings] = useState([]);
  const [undoStack, setUndoStack] = useState([]);
  const [redoStack, setRedoStack] = useState([]);
  const [currentDrawing, setCurrentDrawing] = useState(null);
  const [selectedId, setSelectedId] = useState(null);

  // Drag-to-extend handle state: { drawingId, handle: 'p1'|'p2'|'corner_tl'|'corner_tr'|'corner_bl'|'corner_br' }
  const [dragHandle, setDragHandle] = useState(null);
  const [cursorStyle, setCursorStyle] = useState('default');

  // Active Indicator toggles
  const [showEMA9, setShowEMA9] = useState(true);
  const [showEMA21, setShowEMA21] = useState(true);
  const [showEMA50, setShowEMA50] = useState(false);
  const [showVWAP, setShowVWAP] = useState(true);
  const candlesHaveVolume = useMemo(() => (candles || []).some((c) => (c.volume || 0) > 0), [candles]);
  const [showRSI, setShowRSI] = useState(false);
  const theme = useTheme();

  // References to keep plugin renderer synchronized with latest React state
  const drawingsRef = useRef(drawings);
  drawingsRef.current = drawings;

  const currentDrawingRef = useRef(currentDrawing);
  currentDrawingRef.current = currentDrawing;

  const selectedIdRef = useRef(selectedId);
  selectedIdRef.current = selectedId;

  const dragHandleRef = useRef(dragHandle);
  dragHandleRef.current = dragHandle;

  // 1. Load saved drawings from localStorage
  useEffect(() => {
    try {
      const saved = localStorage.getItem(`drawings_${symbol}`);
      if (saved) {
        const parsed = JSON.parse(saved);
        setDrawings(parsed);
      } else {
        setDrawings([]);
      }
    } catch (e) {
      setDrawings([]);
    }
    setUndoStack([]);
    setRedoStack([]);
    setSelectedId(null);
    setCurrentDrawing(null);
    setDragHandle(null);
  }, [symbol]);

  // Persist drawings and trigger primitive repaint with debounced localStorage save
  const saveTimeoutRef = useRef(null);
  const updateDrawings = useCallback((newDrawings, saveToHistory = true) => {
    if (saveToHistory) {
      setUndoStack((prev) => [...prev, drawingsRef.current]);
      setRedoStack([]);
    }
    setDrawings(newDrawings);
    
    // Debounce disk I/O to avoid synchronous serialization during rapid drawing
    if (saveTimeoutRef.current) clearTimeout(saveTimeoutRef.current);
    saveTimeoutRef.current = setTimeout(() => {
      try {
        localStorage.setItem(`drawings_${symbol}`, JSON.stringify(newDrawings));
      } catch (e) {}
    }, 250);

    pluginRef.current?.requestUpdate();
  }, [symbol]);

  // Strategy-alert signals drawn as TradingView-style arrows. Each signal snaps to the chart candle that contains
  // its bar time, so markers line up even when the chart timeframe differs from the alert's timeframe.
  useEffect(() => {
    const series = candleSeriesRef.current;
    if (!series) return;
    try {
      if (!markersApiRef.current) markersApiRef.current = createSeriesMarkers(series, []);
      const list = signalMarkers?.signals || [];
      if (!list.length || !candles?.length || (signalMarkers.symbol && signalMarkers.symbol !== symbol)) {
        markersApiRef.current.setMarkers([]);
        return;
      }
      const times = candles.map((c) => c.time);
      const snap = (t) => {
        let lo = 0, hi = times.length - 1, ans = -1;
        while (lo <= hi) { const mid = (lo + hi) >> 1; if (times[mid] <= t) { ans = mid; lo = mid + 1; } else hi = mid - 1; }
        return ans >= 0 ? times[ans] : null;
      };
      const STYLE = {
        BUY: { position: 'belowBar', color: '#089981', shape: 'arrowUp', text: 'BUY' },
        BUY_TO_COVER: { position: 'belowBar', color: '#22d3ee', shape: 'arrowUp', text: 'COVER' },
        SELL: { position: 'aboveBar', color: '#f23645', shape: 'arrowDown', text: 'SELL' },
        SELL_SHORT: { position: 'aboveBar', color: '#f97316', shape: 'arrowDown', text: 'SHORT' },
      };
      const seen = new Set();
      const markers = list
        .map((s) => ({ s, t: snap(s.time) }))
        .filter(({ t, s }) => t !== null && !seen.has(`${t}-${s.action}`) && seen.add(`${t}-${s.action}`))
        .map(({ s, t }) => ({ time: t, ...STYLE[s.action], text: `${STYLE[s.action]?.text || s.action} ${s.price}` }))
        .sort((a, b) => a.time - b.time);
      markersApiRef.current.setMarkers(markers);
      window.__stockgptSignalMarkers = markers.length; // lets tests confirm the overlay rendered
      // First time a signal set is shown: zoom to the latest ~150 bars so the arrows are readable
      if (markers.length && zoomedForRef.current !== signalMarkers && chartRef.current) {
        zoomedForRef.current = signalMarkers;
        const n = candles.length;
        chartRef.current.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - 150), to: n + 3 });
      }
    } catch (e) {
      console.warn('Could not draw alert markers', e);
    }
  }, [signalMarkers, candles, symbol]);

  // Handle external AI Pattern Highlight requests (temporary pulse / highlight)
  useEffect(() => {
    if (!highlightRequest || !chartRef.current || !candleSeriesRef.current) return;
    try {
      const { pattern } = highlightRequest;
      if (!pattern) return;

      const timeScale = chartRef.current.timeScale();
      const allCandles = candles || [];
      if (!allCandles.length) return;

      // Find logical index for start and end times
      const findLogicalIndex = (targetTime) => {
        let closestIdx = 0;
        let minDiff = Infinity;
        for (let i = 0; i < allCandles.length; i++) {
          const diff = Math.abs(allCandles[i].time - targetTime);
          if (diff < minDiff) {
            minDiff = diff;
            closestIdx = i;
          }
        }
        return closestIdx;
      };

      const startIdx = pattern.time_start ? findLogicalIndex(pattern.time_start) : Math.max(0, allCandles.length - 20);
      const endIdx = pattern.time_end ? findLogicalIndex(pattern.time_end) : allCandles.length - 1;

      const p1_price = pattern.price_level || allCandles[startIdx]?.low || 1000;
      const p2_price = pattern.neckline || pattern.target_level || (p1_price * 1.01);

      const patternHighlightId = `ai_temp_highlight_${Date.now()}`;

      // Create a temporary highlight rectangle drawing with prominent neon border and glowing fill
      const highlightBox = {
        id: patternHighlightId,
        type: 'rectangle',
        p1: { logical: startIdx, price: p1_price },
        p2: { logical: Math.max(startIdx + 2, endIdx), price: p2_price },
        color: pattern.type?.includes('bullish') ? '#10b981' : '#f43f5e',
        fillColor: pattern.type?.includes('bullish') ? 'rgba(16, 185, 129, 0.35)' : 'rgba(244, 63, 94, 0.35)',
        label: `✨ ${pattern.name || 'AI Pattern'}`
      };

      // Add temporary highlight to drawings without saving it permanently to localStorage
      setDrawings((prev) => [...prev, highlightBox]);
      setSelectedId(highlightBox.id);

      // Scroll chart view and fit visible range to clearly display the pattern
      try {
        timeScale.setVisibleLogicalRange({
          from: Math.max(0, startIdx - 5),
          to: Math.min(allCandles.length - 1 + 5, endIdx + 10)
        });
      } catch (scrollErr) {
        timeScale.scrollToPosition(0, true);
      }
      pluginRef.current?.requestUpdate();

      // Automatically remove the highlight after a small time (5 seconds) so chart stays clean
      const timer = setTimeout(() => {
        setDrawings((prev) => prev.filter((d) => d.id !== patternHighlightId));
        setSelectedId((curr) => (curr === patternHighlightId ? null : curr));
        pluginRef.current?.requestUpdate();
      }, 5000);

      return () => clearTimeout(timer);
    } catch (err) {
      console.error('Error applying AI highlight to chart:', err);
    }
  }, [highlightRequest, symbol, candles]);

  // 2. Initialize Main Candlestick Chart
  useEffect(() => {
    if (!chartContainerRef.current) return;
    chartContainerRef.current.innerHTML = '';

    const ct = CHART_THEMES[getTheme()];
    const chart = createChart(chartContainerRef.current, {
      layout: {
        background: { type: ColorType.Solid, color: ct.background },
        textColor: ct.text,
        fontSize: 12,
      },
      grid: {
        vertLines: { color: ct.grid },
        horzLines: { color: ct.grid },
      },
      crosshair: {
        // Normal mode: crosshair moves freely across ANY price/coordinate (like TradingView)
        mode: CrosshairMode.Normal,
        vertLine: { color: ct.crosshair, width: 1, style: 2 },
        horzLine: { color: ct.crosshair, width: 1, style: 2 },
      },
      handleScroll: {
        mouseWheel: true,
        pressedMouseMove: true,
        horzTouchDrag: true,
        vertTouchDrag: true,
      },
      handleScale: {
        mouseWheel: true,
        pinch: true,
        axisPressedMouseMove: true,
        axisDoubleClickReset: true,
      },
      timeScale: {
        borderColor: ct.border,
        timeVisible: true,
        secondsVisible: false,
        tickMarkFormatter: (time, tickMarkType, locale) => {
          const timestamp = typeof time === 'number' ? time : (time.timestamp || (new Date(time).getTime() / 1000));
          const date = new Date(timestamp * 1000);
          return date.toLocaleTimeString('en-IN', {
            timeZone: 'Asia/Kolkata',
            hour12: false,
            hour: '2-digit',
            minute: '2-digit',
          });
        },
      },
      localization: {
        locale: 'en-IN',
        timeFormatter: (time) => {
          const timestamp = typeof time === 'number' ? time : (time.timestamp || (new Date(time).getTime() / 1000));
          const date = new Date(timestamp * 1000);
          const timePart = date.toLocaleTimeString('en-IN', {
            timeZone: 'Asia/Kolkata',
            hour12: false,
            hour: '2-digit',
            minute: '2-digit',
            second: '2-digit',
          });
          const datePart = date.toLocaleDateString('en-IN', {
            timeZone: 'Asia/Kolkata',
            day: '2-digit',
            month: 'short',
            year: 'numeric',
          });
          return `${datePart} ${timePart} IST`;
        },
      },
      rightPriceScale: {
        borderColor: ct.border,
        scaleMargins: { top: 0.1, bottom: 0.25 },
      },
      autoSize: true,
    });

    // Candlesticks Series
    const candleSeries = chart.addSeries(CandlestickSeries, {
      upColor: '#089981',
      downColor: '#f23645',
      borderVisible: false,
      wickUpColor: '#089981',
      wickDownColor: '#f23645',
    });

    // Volume Series
    const volumeSeries = chart.addSeries(HistogramSeries, {
      priceFormat: { type: 'volume' },
      priceScaleId: '',
      scaleMargins: { top: 0.85, bottom: 0 },
    });

    // Indicators Lines
    const ema9 = chart.addSeries(LineSeries, { color: ct.ema9, lineWidth: 1.5, title: 'EMA 9' });
    const ema21 = chart.addSeries(LineSeries, { color: ct.ema21, lineWidth: 1.5, title: 'EMA 21' });
    const ema50 = chart.addSeries(LineSeries, { color: ct.ema50, lineWidth: 1.5, title: 'EMA 50' });
    const vwap = chart.addSeries(LineSeries, { color: ct.vwap, lineWidth: 2, title: 'VWAP' });

    // Attach our TradingView Drawings Plugin directly to the series!
    const plugin = new TradingViewDrawingsPlugin(
      () => drawingsRef.current,
      () => currentDrawingRef.current,
      () => ({ selectedId: selectedIdRef.current })
    );
    candleSeries.attachPrimitive(plugin);
    pluginRef.current = plugin;

    chartRef.current = chart;
    candleSeriesRef.current = candleSeries;
    markersApiRef.current = null; // markers attach to this new series on the next marker update
    volumeSeriesRef.current = volumeSeries;
    ema9SeriesRef.current = ema9;
    ema21SeriesRef.current = ema21;
    ema50SeriesRef.current = ema50;
    vwapSeriesRef.current = vwap;

    // Crosshair Move Subscriber: Update Hovered Candle OHLC (TradingView style)
    chart.subscribeCrosshairMove((param) => {
      if (!param || !param.time || !param.seriesData) {
        setHoveredCandle(null);
        return;
      }
      const data = param.seriesData.get(candleSeries);
      if (data && typeof data.open === 'number') {
        const change = data.close - data.open;
        const changePct = data.open ? (change / data.open) * 100 : 0;

        // Convert timestamp to readable IST date-time string
        let timeStr = '';
        if (typeof data.time === 'number') {
          const d = new Date(data.time * 1000);
          timeStr = d.toLocaleDateString('en-IN', {
            timeZone: 'Asia/Kolkata',
            month: 'short',
            day: 'numeric',
            hour: '2-digit',
            minute: '2-digit',
            hour12: false
          }) + ' IST';
        }

        setHoveredCandle({
          open: data.open,
          high: data.high,
          low: data.low,
          close: data.close,
          change,
          changePct,
          timeStr,
        });
      } else {
        setHoveredCandle(null);
      }
    });

    // Repaint primitive on logical range changes
    chart.timeScale().subscribeVisibleLogicalRangeChange(() => {
      plugin.requestUpdate();
    });

    const handleResize = () => {
      if (chartContainerRef.current && chart) {
        chart.applyOptions({
          width: chartContainerRef.current.clientWidth,
          height: chartContainerRef.current.clientHeight,
        });
        plugin.requestUpdate();
      }
    };

    window.addEventListener('resize', handleResize);
    setTimeout(handleResize, 100);

    const resizeObserver = new ResizeObserver(() => {
      handleResize();
    });
    if (chartContainerRef.current) {
      resizeObserver.observe(chartContainerRef.current);
    }

    return () => {
      window.removeEventListener('resize', handleResize);
      resizeObserver.disconnect();
      try {
        candleSeries.detachPrimitive(plugin);
        chart.remove();
      } catch (e) {}
    };
  }, []);

  // Update chart scroll options dynamically:
  // When drawing OR dragging an edge handle, DISABLE pressedMouseMove so the chart doesn't slide!
  useEffect(() => {
    if (!chartRef.current) return;
    const isDrawingOrModifying = activeTool !== 'select' || dragHandle !== null;
    chartRef.current.applyOptions({
      handleScroll: {
        pressedMouseMove: !isDrawingOrModifying,
        mouseWheel: true,
        horzTouchDrag: !isDrawingOrModifying,
        vertTouchDrag: !isDrawingOrModifying,
      },
    });
  }, [activeTool, dragHandle]);

  // 3. Initialize RSI Chart when toggled
  useEffect(() => {
    if (!showRSI || !rsiContainerRef.current) {
      if (rsiChartRef.current) {
        try { rsiChartRef.current.remove(); } catch (e) {}
        rsiChartRef.current = null;
      }
      return;
    }

    rsiContainerRef.current.innerHTML = '';
    const rt = CHART_THEMES[getTheme()];
    const rsiChart = createChart(rsiContainerRef.current, {
      layout: {
        background: { type: ColorType.Solid, color: rt.subBackground },
        textColor: rt.text,
        fontSize: 11,
      },
      grid: {
        vertLines: { color: rt.grid },
        horzLines: { color: rt.grid },
      },
      timeScale: { visible: false },
      rightPriceScale: {
        borderColor: rt.border,
        scaleMargins: { top: 0.1, bottom: 0.1 },
      },
      autoSize: true,
    });

    const rsiSeries = rsiChart.addSeries(LineSeries, {
      color: rt.rsi,
      lineWidth: 2,
      title: 'RSI 14',
    });

    // Reference lines
    rsiSeries.createPriceLine({ price: 70, color: '#f23645', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: 'Overbought (70)' });
    rsiSeries.createPriceLine({ price: 30, color: '#089981', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: 'Oversold (30)' });
    rsiSeries.createPriceLine({ price: 50, color: rt.midLine, lineWidth: 1, lineStyle: 3, axisLabelVisible: false });

    rsiChartRef.current = rsiChart;
    rsiSeriesRef.current = rsiSeries;

    if (candles.length > 14) {
      const rsiData = calculateRSI(candles, 14);
      rsiSeries.setData(rsiData);
      rsiChart.timeScale().fitContent();
    }

    return () => {
      try { rsiChart.remove(); } catch (e) {}
      rsiChartRef.current = null;
    };
  }, [showRSI]);

  // 3b. Re-colour charts when the light/dark theme changes
  useEffect(() => {
    const ct = CHART_THEMES[theme];
    const base = {
      layout: { background: { type: ColorType.Solid, color: ct.background }, textColor: ct.text },
      grid: { vertLines: { color: ct.grid }, horzLines: { color: ct.grid } },
      rightPriceScale: { borderColor: ct.border },
    };
    chartRef.current?.applyOptions({
      ...base,
      crosshair: { vertLine: { color: ct.crosshair }, horzLine: { color: ct.crosshair } },
      timeScale: { borderColor: ct.border },
    });
    ema9SeriesRef.current?.applyOptions({ color: ct.ema9 });
    ema21SeriesRef.current?.applyOptions({ color: ct.ema21 });
    ema50SeriesRef.current?.applyOptions({ color: ct.ema50 });
    vwapSeriesRef.current?.applyOptions({ color: ct.vwap });
    rsiChartRef.current?.applyOptions({
      ...base,
      layout: { ...base.layout, background: { type: ColorType.Solid, color: ct.subBackground } },
    });
    rsiSeriesRef.current?.applyOptions({ color: ct.rsi });
    pluginRef.current?.requestUpdate?.();
  }, [theme]);

  // 4. Update Candles & Indicators Data
  const hasFittedRef = useRef(false);
  const currentCandleRef = useRef(null);

  useEffect(() => {
    if (!candleSeriesRef.current || !candles || !candles.length) return;

    // Filter duplicates and sort chronologically
    const sorted = [...candles].sort((a, b) => a.time - b.time);
    const uniqueCandles = [];
    let lastTime = -1;
    for (const c of sorted) {
      if (c.time > lastTime && typeof c.open === 'number') {
        uniqueCandles.push(c);
        lastTime = c.time;
      }
    }

    if (!uniqueCandles.length) return;

    candleSeriesRef.current.setData(uniqueCandles);
    currentCandleRef.current = { ...uniqueCandles[uniqueCandles.length - 1] };

    // Volume Series
    if (volumeSeriesRef.current) {
      const volumeData = uniqueCandles.map((c) => ({
        time: c.time,
        value: c.volume || 1000,
        color: c.close >= c.open ? 'rgba(8, 153, 129, 0.35)' : 'rgba(242, 54, 69, 0.35)',
      }));
      volumeSeriesRef.current.setData(volumeData);
    }

    // EMAs
    if (ema9SeriesRef.current) {
      ema9SeriesRef.current.applyOptions({ visible: showEMA9 });
      if (showEMA9) ema9SeriesRef.current.setData(calculateEMA(uniqueCandles, 9));
    }
    if (ema21SeriesRef.current) {
      ema21SeriesRef.current.applyOptions({ visible: showEMA21 });
      if (showEMA21) ema21SeriesRef.current.setData(calculateEMA(uniqueCandles, 21));
    }
    if (ema50SeriesRef.current) {
      ema50SeriesRef.current.applyOptions({ visible: showEMA50 });
      if (showEMA50) ema50SeriesRef.current.setData(calculateEMA(uniqueCandles, 50));
    }

    // VWAP
    // Indices (NIFTY 50, SENSEX...) report no volume, so VWAP doesn't exist for them: hide it
    const hasVolume = uniqueCandles.some((c) => (c.volume || 0) > 0);
    if (vwapSeriesRef.current) {
      vwapSeriesRef.current.applyOptions({ visible: showVWAP && hasVolume });
      vwapSeriesRef.current.setData(showVWAP && hasVolume ? calculateVWAP(uniqueCandles) : []);
    }

    // RSI
    if (showRSI && rsiSeriesRef.current && uniqueCandles.length > 14) {
      rsiSeriesRef.current.setData(calculateRSI(uniqueCandles, 14));
      if (rsiChartRef.current) rsiChartRef.current.timeScale().fitContent();
    }

    // Auto-center and fit both time scale and price scale when a stock or candles change
    if (!hasFittedRef.current && chartRef.current) {
      chartRef.current.priceScale('right').applyOptions({ autoScale: true });
      chartRef.current.timeScale().fitContent();
      hasFittedRef.current = true;
    }
    pluginRef.current?.requestUpdate();
  }, [candles, showEMA9, showEMA21, showEMA50, showVWAP, showRSI]);

  // Reset fit flag and re-enable price scale autoScale when symbol changes
  useEffect(() => {
    hasFittedRef.current = false;
    if (chartRef.current) {
      chartRef.current.priceScale('right').applyOptions({ autoScale: true });
      chartRef.current.timeScale().fitContent();
    }
  }, [symbol]);

  // 5. Live Tick Update & Synthetic Candle Boundary Aggregation
  // 5. Live Tick Update
  // In real-time during market hours, updates the active candlestick's high, low, close.
  // When market is closed, chart is completely frozen with zero artificial movement.
  useEffect(() => {
    if (!isMarketOpen) return; // Strict market-closed check: do not move chart
    if (!currentTick || !candleSeriesRef.current || !candles.length) return;
    if (currentTick.symbol !== symbol) return;

    try {
      const cur = currentCandleRef.current;
      if (!cur) return;

      // Update current running bar's high, low, and close with the live tick
      const updated = {
        time: cur.time,
        open: cur.open,
        high: Math.max(cur.high, currentTick.ltp),
        low: Math.min(cur.low, currentTick.ltp),
        close: currentTick.ltp,
      };
      currentCandleRef.current = updated;
      candleSeriesRef.current.update(updated);
      pluginRef.current?.requestUpdate();
    } catch (e) {}
  }, [currentTick, symbol, candles, isMarketOpen]);

  // ==================== INTERACTIVE MOUSE / DRAWING HANDLERS ====================

  const getCoordinates = (e) => {
    const chart = chartRef.current;
    const series = candleSeriesRef.current;
    if (!chart || !series || !chartContainerRef.current) return null;

    const rect = chartContainerRef.current.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;

    const logical = chart.timeScale().coordinateToLogical(x);
    const price = series.coordinateToPrice(y);

    if (logical == null || price == null) return null;
    return { logical, price, x, y };
  };

  // Helper: Find which drawing handle (edge/anchor) is clicked
  const findHandleAtCoords = (coords) => {
    const chart = chartRef.current;
    const series = candleSeriesRef.current;
    if (!chart || !series) return null;

    const timeScale = chart.timeScale();

    // Prioritize currently selected drawing first
    const targetDrawings = selectedId
      ? [drawings.find((d) => d.id === selectedId), ...drawings.filter((d) => d.id !== selectedId)].filter(Boolean)
      : drawings;

    for (const d of targetDrawings) {
      const x1 = timeScale.logicalToCoordinate(Math.round(d.l1));
      const y1 = series.priceToCoordinate(d.p1);
      const x2 = timeScale.logicalToCoordinate(Math.round(d.l2));
      const y2 = series.priceToCoordinate(d.p2);

      if (x1 == null || y1 == null) continue;

      if (d.type === 'trendline' || d.type === 'fibonacci') {
        if (x2 == null || y2 == null) continue;
        if (Math.hypot(coords.x - x1, coords.y - y1) < 10) {
          return { drawingId: d.id, handle: 'p1' };
        }
        if (Math.hypot(coords.x - x2, coords.y - y2) < 10) {
          return { drawingId: d.id, handle: 'p2' };
        }
      } else if (d.type === 'ray') {
        if (Math.hypot(coords.x - x1, coords.y - y1) < 10) {
          return { drawingId: d.id, handle: 'p1' };
        }
      } else if (d.type === 'rectangle') {
        if (x2 == null || y2 == null) continue;
        const corners = [
          { handle: 'corner_1', x: x1, y: y1 },
          { handle: 'corner_2', x: x2, y: y2 },
          { handle: 'corner_3', x: x1, y: y2 },
          { handle: 'corner_4', x: x2, y: y1 },
        ];
        for (const c of corners) {
          if (Math.hypot(coords.x - c.x, coords.y - c.y) < 10) {
            return { drawingId: d.id, handle: c.handle };
          }
        }
      }
    }
    return null;
  };

  const handleMouseDown = (e) => {
    if (e.button !== 0) return; // Left click only

    const coords = getCoordinates(e);
    if (!coords) return;

    if (activeTool === 'select') {
      // 1. Check if user clicked directly on an edge handle to extend/modify it!
      const hitHandle = findHandleAtCoords(coords);
      if (hitHandle) {
        setSelectedId(hitHandle.drawingId);
        setDragHandle(hitHandle);
        return;
      }

      // 2. Otherwise perform hit testing to select a drawing
      const chart = chartRef.current;
      const series = candleSeriesRef.current;
      if (!chart || !series) return;

      const timeScale = chart.timeScale();
      let clickedId = null;

      for (let i = drawings.length - 1; i >= 0; i--) {
        const d = drawings[i];
        const x1 = timeScale.logicalToCoordinate(Math.round(d.l1));
        const y1 = series.priceToCoordinate(d.p1);
        const x2 = timeScale.logicalToCoordinate(Math.round(d.l2));
        const y2 = series.priceToCoordinate(d.p2);

        if (x1 == null || y1 == null) continue;

        if (d.type === 'ray') {
          if (Math.abs(coords.y - y1) < 8 && coords.x >= x1 - 10) {
            clickedId = d.id;
            break;
          }
        } else if (d.type === 'trendline') {
          if (x2 == null || y2 == null) continue;
          const A = coords.x - x1;
          const B = coords.y - y1;
          const C = x2 - x1;
          const D = y2 - y1;
          const dot = A * C + B * D;
          const lenSq = C * C + D * D;
          let param = -1;
          if (lenSq !== 0) param = dot / lenSq;

          let xx, yy;
          if (param < 0) {
            xx = x1;
            yy = y1;
          } else if (param > 1) {
            xx = x2;
            yy = y2;
          } else {
            xx = x1 + param * C;
            yy = y1 + param * D;
          }
          const dx = coords.x - xx;
          const dy = coords.y - yy;
          if (Math.sqrt(dx * dx + dy * dy) < 8) {
            clickedId = d.id;
            break;
          }
        } else if (d.type === 'rectangle') {
          if (x2 == null || y2 == null) continue;
          const minX = Math.min(x1, x2);
          const maxX = Math.max(x1, x2);
          const minY = Math.min(y1, y2);
          const maxY = Math.max(y1, y2);
          if (coords.x >= minX && coords.x <= maxX && coords.y >= minY && coords.y <= maxY) {
            clickedId = d.id;
            break;
          }
        } else if (d.type === 'fibonacci') {
          if (y2 == null) continue;
          const minY = Math.min(y1, y2);
          const maxY = Math.max(y1, y2);
          if (coords.y >= minY - 5 && coords.y <= maxY + 5) {
            clickedId = d.id;
            break;
          }
        }
      }

      setSelectedId(clickedId);
      pluginRef.current?.requestUpdate();
      return;
    }

    // Creating new drawing with active tool
    if (activeTool === 'ray') {
      const newD = {
        id: `d_${Date.now()}_${Math.random().toString(36).substr(2, 5)}`,
        type: 'ray',
        l1: coords.logical,
        p1: coords.price,
        l2: coords.logical,
        p2: coords.price,
      };
      updateDrawings([...drawings, newD]);
      setSelectedId(newD.id);
      setActiveTool('select');
      return;
    }

    const newDraft = {
      id: `d_${Date.now()}_${Math.random().toString(36).substr(2, 5)}`,
      type: activeTool,
      l1: coords.logical,
      p1: coords.price,
      l2: coords.logical,
      p2: coords.price,
    };
    setCurrentDrawing(newDraft);
    pluginRef.current?.requestUpdate();
  };

  const handleMouseMove = (e) => {
    const coords = getCoordinates(e);
    if (!coords) return;

    // A. If currently dragging an edge handle to extend/reshape an existing drawing
    if (dragHandle) {
      setDrawings((prev) =>
        prev.map((d) => {
          if (d.id !== dragHandle.drawingId) return d;
          if (dragHandle.handle === 'p1') {
            return { ...d, l1: coords.logical, p1: coords.price };
          }
          if (dragHandle.handle === 'p2') {
            return { ...d, l2: coords.logical, p2: coords.price };
          }
          if (dragHandle.handle === 'corner_1') {
            return { ...d, l1: coords.logical, p1: coords.price };
          }
          if (dragHandle.handle === 'corner_2') {
            return { ...d, l2: coords.logical, p2: coords.price };
          }
          if (dragHandle.handle === 'corner_3') {
            return { ...d, l1: coords.logical, p2: coords.price };
          }
          if (dragHandle.handle === 'corner_4') {
            return { ...d, l2: coords.logical, p1: coords.price };
          }
          return d;
        })
      );
      pluginRef.current?.requestUpdate();
      return;
    }

    // B. If currently creating a new drawing
    if (currentDrawing) {
      setCurrentDrawing((prev) => {
        if (!prev) return null;
        return {
          ...prev,
          l2: coords.logical,
          p2: coords.price,
        };
      });
      pluginRef.current?.requestUpdate();
      return;
    }

    // C. In Select mode: show resize crosshair cursor when hovering over handles
    if (activeTool === 'select') {
      const handleUnderCursor = findHandleAtCoords(coords);
      setCursorStyle(handleUnderCursor ? 'crosshair' : 'default');
    }
  };

  const handleMouseUp = () => {
    if (dragHandle) {
      // Save modified drawing to localStorage and history
      updateDrawings([...drawingsRef.current], true);
      setDragHandle(null);
      return;
    }

    if (!currentDrawing) return;
    updateDrawings([...drawings, currentDrawing]);
    setSelectedId(currentDrawing.id);
    setCurrentDrawing(null);
    setActiveTool('select');
  };

  // Keyboard Shortcuts: Delete/Backspace to delete selected drawing, Ctrl+Z to undo, Ctrl+Y to redo
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.target && ['INPUT', 'TEXTAREA'].includes(e.target.tagName)) return;

      if ((e.key === 'Delete' || e.key === 'Backspace') && selectedId) {
        e.preventDefault();
        handleDeleteSelected();
      } else if (e.ctrlKey && e.key.toLowerCase() === 'z') {
        e.preventDefault();
        handleUndo();
      } else if (e.ctrlKey && (e.key.toLowerCase() === 'y' || (e.shiftKey && e.key.toLowerCase() === 'z'))) {
        e.preventDefault();
        handleRedo();
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [selectedId, drawings, undoStack, redoStack]);

  const handleDeleteSelected = () => {
    if (!selectedId) return;
    const updated = drawings.filter((d) => d.id !== selectedId);
    updateDrawings(updated);
    setSelectedId(null);
    setDragHandle(null);
  };

  const handleClearDrawings = () => {
    if (!drawings.length) return;
    updateDrawings([]);
    setSelectedId(null);
    setDragHandle(null);
  };

  const handleUndo = () => {
    if (undoStack.length === 0) return;
    const prev = undoStack[undoStack.length - 1];
    setUndoStack((stack) => stack.slice(0, -1));
    setRedoStack((stack) => [...stack, drawings]);
    setDrawings(prev);
    setSelectedId(null);
    setDragHandle(null);
    try {
      localStorage.setItem(`drawings_${symbol}`, JSON.stringify(prev));
    } catch (e) {}
    pluginRef.current?.requestUpdate();
  };

  const handleRedo = () => {
    if (redoStack.length === 0) return;
    const next = redoStack[redoStack.length - 1];
    setRedoStack((stack) => stack.slice(0, -1));
    setUndoStack((stack) => [...stack, drawings]);
    setDrawings(next);
    setSelectedId(null);
    setDragHandle(null);
    try {
      localStorage.setItem(`drawings_${symbol}`, JSON.stringify(next));
    } catch (e) {}
    pluginRef.current?.requestUpdate();
  };

  return (
    <div className="flex w-full h-full bg-dark-800 relative select-none overflow-hidden">
      {/* Left Vertical Drawing Palette */}
      <div className="w-12 bg-dark-900 border-r border-slate-800 flex flex-col items-center py-2 gap-1 shrink-0 z-20">
        <button
          onClick={() => setActiveTool('select')}
          title="Pointer / Select (Default) — Click drawing to select or drag handles to extend"
          className={`p-2 rounded-lg transition-colors ${
            activeTool === 'select' ? 'bg-blue-600 text-white shadow-lg shadow-blue-900/40' : 'text-slate-400 hover:text-white hover:bg-slate-800'
          }`}
        >
          <MousePointer size={16} />
        </button>

        <button
          onClick={() => setActiveTool('trendline')}
          title="Trendline (Click & Drag)"
          className={`p-2 rounded-lg transition-colors ${
            activeTool === 'trendline' ? 'bg-blue-600 text-white shadow-lg shadow-blue-900/40' : 'text-slate-400 hover:text-white hover:bg-slate-800'
          }`}
        >
          <Minus size={16} className="-rotate-45" />
        </button>

        <button
          onClick={() => setActiveTool('ray')}
          title="Horizontal Ray / Support-Resistance Level"
          className={`p-2 rounded-lg transition-colors ${
            activeTool === 'ray' ? 'bg-blue-600 text-white shadow-lg shadow-blue-900/40' : 'text-slate-400 hover:text-white hover:bg-slate-800'
          }`}
        >
          <ArrowRight size={16} />
        </button>

        <button
          onClick={() => setActiveTool('rectangle')}
          title="Rectangle (Demand / Supply Zone)"
          className={`p-2 rounded-lg transition-colors ${
            activeTool === 'rectangle' ? 'bg-blue-600 text-white shadow-lg shadow-blue-900/40' : 'text-slate-400 hover:text-white hover:bg-slate-800'
          }`}
        >
          <Square size={16} />
        </button>

        <button
          onClick={() => setActiveTool('fibonacci')}
          title="Fibonacci Retracement (Golden Ratio Levels)"
          className={`p-2 rounded-lg transition-colors ${
            activeTool === 'fibonacci' ? 'bg-blue-600 text-white shadow-lg shadow-blue-900/40' : 'text-slate-400 hover:text-white hover:bg-slate-800'
          }`}
        >
          <Layers size={16} />
        </button>

        <div className="h-px w-6 bg-slate-800 my-1" />

        {/* Undo */}
        <button
          onClick={handleUndo}
          title="Undo (Ctrl+Z)"
          disabled={undoStack.length === 0}
          className="p-2 text-slate-500 hover:text-slate-200 rounded-lg hover:bg-slate-800 disabled:opacity-25 transition-colors"
        >
          <Undo2 size={15} />
        </button>

        {/* Redo */}
        <button
          onClick={handleRedo}
          title="Redo (Ctrl+Y)"
          disabled={redoStack.length === 0}
          className="p-2 text-slate-500 hover:text-slate-200 rounded-lg hover:bg-slate-800 disabled:opacity-25 transition-colors"
        >
          <Redo2 size={15} />
        </button>

        {/* Delete Selected */}
        {selectedId && (
          <button
            onClick={handleDeleteSelected}
            title="Delete Selected Drawing (Del / Backspace)"
            className="p-2 text-rose-400 hover:text-rose-300 bg-rose-950/40 border border-rose-800/60 rounded-lg transition-colors"
          >
            <Trash2 size={15} />
          </button>
        )}

        {/* Clear All */}
        <button
          onClick={handleClearDrawings}
          title="Clear All Drawings"
          disabled={drawings.length === 0}
          className="p-2 text-slate-500 hover:text-rose-400 rounded-lg hover:bg-slate-800 disabled:opacity-25 transition-colors mt-auto"
        >
          <Trash2 size={15} />
        </button>
      </div>

      {/* Main Workspace (Chart + Indicators Ribbon + RSI) */}
      <div className="flex-1 flex flex-col h-full relative overflow-hidden">
        {/* Top Indicator Ribbon with TradingView-Style Candle OHLC Inspector */}
        <div className="h-8 bg-dark-900/90 border-b border-slate-800/80 px-3 flex items-center justify-between text-xs z-10 shrink-0">
          <div className="flex items-center gap-2">
            <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider mr-1">Indicators:</span>

            {/* EMA 9 */}
            <button
              onClick={() => setShowEMA9(!showEMA9)}
              className={`px-2 py-0.5 rounded text-[11px] font-mono font-medium transition-colors border ${
                showEMA9 ? 'bg-cyan-950/70 border-cyan-500 text-cyan-300' : 'bg-dark-800 border-slate-700 text-slate-500 hover:text-slate-300'
              }`}
            >
              EMA 9
            </button>

            {/* EMA 21 */}
            <button
              onClick={() => setShowEMA21(!showEMA21)}
              className={`px-2 py-0.5 rounded text-[11px] font-mono font-medium transition-colors border ${
                showEMA21 ? 'bg-amber-950/70 border-amber-500 text-amber-300' : 'bg-dark-800 border-slate-700 text-slate-500 hover:text-slate-300'
              }`}
            >
              EMA 21
            </button>

            {/* EMA 50 */}
            <button
              onClick={() => setShowEMA50(!showEMA50)}
              className={`px-2 py-0.5 rounded text-[11px] font-mono font-medium transition-colors border ${
                showEMA50 ? 'bg-fuchsia-950/70 border-fuchsia-500 text-fuchsia-300' : 'bg-dark-800 border-slate-700 text-slate-500 hover:text-slate-300'
              }`}
            >
              EMA 50
            </button>

            {/* VWAP */}
            <button
              onClick={() => setShowVWAP(!showVWAP)}
              disabled={!candlesHaveVolume}
              title={candlesHaveVolume ? 'Toggle VWAP' : 'VWAP needs volume — not available for indices'}
              className={`px-2 py-0.5 rounded text-[11px] font-mono font-medium transition-colors border disabled:opacity-40 disabled:cursor-not-allowed ${
                showVWAP && candlesHaveVolume ? 'bg-blue-950/70 border-blue-500 text-blue-300' : 'bg-dark-800 border-slate-700 text-slate-500 hover:text-slate-300'
              }`}
            >
              VWAP
            </button>

            {/* RSI */}
            <button
              onClick={() => setShowRSI(!showRSI)}
              className={`px-2 py-0.5 rounded text-[11px] font-mono font-medium transition-colors border ${
                showRSI ? 'bg-purple-950/70 border-purple-500 text-purple-300' : 'bg-dark-800 border-slate-700 text-slate-500 hover:text-slate-300'
              }`}
            >
              RSI (14)
            </button>
          </div>

          {/* Right Status Indicator / Hover Info */}
          <div className="flex items-center gap-2 text-slate-500 text-[11px] font-mono">
            {activeTool !== 'select' ? (
              <span className="text-amber-400 font-sans font-medium animate-pulse">
                Click & drag on chart to draw {activeTool} (Chart pan paused)
              </span>
            ) : dragHandle ? (
              <span className="text-emerald-400 font-sans font-medium animate-pulse">
                Extending edge handle...
              </span>
            ) : selectedId ? (
              <span className="text-blue-400 font-sans font-medium">
                Drawing selected — Drag any circle handle to extend/move edges
              </span>
            ) : null}
            <span>Drawings: {drawings.length}</span>
          </div>
        </div>

        {/* TradingView-Style Candle OHLC Bar on Hover (Floating / Pinned Header) */}
        {hoveredCandle && (
          <div className="absolute top-9 left-14 z-20 bg-dark-900/90 backdrop-blur-md px-3 py-1 rounded-md border border-slate-800 shadow-lg flex items-center gap-3 text-xs font-mono pointer-events-none">
            <span className="text-slate-400 font-sans font-semibold text-[11px] uppercase tracking-wider text-slate-300">
              {hoveredCandle.timeStr}
            </span>
            <div className="flex items-center gap-2">
              <span className="text-slate-400">O: <strong className="text-slate-200">₹{hoveredCandle.open.toFixed(2)}</strong></span>
              <span className="text-slate-400">H: <strong className="text-slate-200">₹{hoveredCandle.high.toFixed(2)}</strong></span>
              <span className="text-slate-400">L: <strong className="text-slate-200">₹{hoveredCandle.low.toFixed(2)}</strong></span>
              <span className="text-slate-400">C: <strong className="text-slate-200">₹{hoveredCandle.close.toFixed(2)}</strong></span>
              <span className={`font-bold ${hoveredCandle.change >= 0 ? 'text-trade-green' : 'text-trade-red'}`}>
                {hoveredCandle.change >= 0 ? '+' : ''}{hoveredCandle.change.toFixed(2)} ({hoveredCandle.change >= 0 ? '+' : ''}{hoveredCandle.changePct.toFixed(2)}%)
              </span>
            </div>
          </div>
        )}

        {/* Candlestick Chart Area + Interactive Drawing Event Layer */}
        <div
          className={`flex-1 w-full relative min-h-[300px] ${
            activeTool !== 'select' || dragHandle !== null ? 'cursor-crosshair' : cursorStyle === 'crosshair' ? 'cursor-crosshair' : ''
          }`}
          onMouseDown={handleMouseDown}
          onMouseMove={handleMouseMove}
          onMouseUp={handleMouseUp}
        >
          {/* Lightweight Charts Canvas with Built-in Drawing Primitive */}
          <div ref={chartContainerRef} className="absolute inset-0 w-full h-full" />
        </div>

        {/* RSI Sub-Panel (Collapsible) */}
        {showRSI && (
          <div className="h-28 border-t border-slate-800 bg-dark-900/90 relative shrink-0">
            <div className="absolute top-1 left-3 text-[10px] font-mono text-purple-400 font-semibold z-10">
              RSI (14) — 70 Overbought / 30 Oversold
            </div>
            <div ref={rsiContainerRef} className="w-full h-full" />
          </div>
        )}
      </div>
    </div>
  );
}
