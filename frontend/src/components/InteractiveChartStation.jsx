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
import { calculateEMA, calculateRSI, calculateAnchoredVWAP, calculateBollinger, calculateMACD, calculateSupertrend, padToCandles } from '../utils/indicators';

const DEFAULT_IND = {
  ema: [9, 21, 50], rsi: 14, bb: { period: 20, mult: 2 }, st: { period: 10, mult: 3 }, macd: { fast: 12, slow: 26, signal: 9 },
  // TradingView-style Volume indicator options
  // v: bump when the defaults change so saved settings from an older version are replaced
  vol: { v: 2, ma: 20, showMA: false, prevClose: false, up: '#089981', down: '#f23645', opacity: 60, maColor: '#2962ff', height: 28, labels: true },
  colors: {},   // user-picked line colours (empty = the theme's default for that indicator)
};
// Default colour of every indicator line for a chart theme (what "Reset" goes back to)
const indicatorColorDefaults = (ct) => ({
  ema1: ct.ema9, ema2: ct.ema21, ema3: ct.ema50, vwap: ct.vwap, bb: '#0ea5e9',
  stUp: '#16a34a', stDown: '#dc2626', rsi: ct.rsi, macd: '#2962ff', signal: '#f97316',
});
const loadInd = () => {
  try { const v = JSON.parse(localStorage.getItem('stockgpt_indicators') || '{}'); return { ...DEFAULT_IND, ...v, ema: v.ema || DEFAULT_IND.ema, bb: { ...DEFAULT_IND.bb, ...v.bb }, st: { ...DEFAULT_IND.st, ...v.st }, macd: { ...DEFAULT_IND.macd, ...v.macd }, colors: { ...(v.colors || {}) }, vol: v.vol?.v === DEFAULT_IND.vol.v ? { ...DEFAULT_IND.vol, ...v.vol } : DEFAULT_IND.vol }; } catch { return DEFAULT_IND; }
};
import { useTheme, getTheme, CHART_THEMES } from '../theme';

import { TradingViewDrawingsPlugin, makeTimeMapper, resolveDrawing, logicalToPixel, rectangleHandles, fibExtent, positionHandles } from './chart/drawingsPlugin';
import IndicatorSettings from './chart/IndicatorSettings';

// Volume indicator helpers
const hexToRgba = (hex, a) => {
  const h = String(hex || '').replace('#', '');
  const full = h.length === 3 ? h.split('').map((x) => x + x).join('') : h;
  const n = parseInt(full, 16);
  if (full.length !== 6 || Number.isNaN(n)) return `rgba(128, 128, 128, ${a})`;
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
};
const volumeSMA = (candles, len) => {
  const out = [];
  let sum = 0;
  for (let i = 0; i < candles.length; i++) {
    sum += candles[i].volume || 0;
    if (i >= len) sum -= candles[i - len].volume || 0;
    if (i >= len - 1) out.push({ time: candles[i].time, value: sum / len });
  }
  return out;
};
const VOL_FMT = new Intl.NumberFormat('en-IN', { notation: 'compact', maximumFractionDigits: 2 });

// ==================== MAIN COMPONENT ====================

// Bar length per timeframe (1d has no intraday rollover)
const TF_SECONDS = { "1m": 60, "5m": 300, "15m": 900, "1h": 3600, "2h": 7200, "4h": 14400 };

function InteractiveChartStation({
  symbol = 'RELIANCE',
  candles = [],
  currentTick = null,
  isMarketOpen = true,
  timeframe = '5m',
  highlightRequest = null,
  signalMarkers = null,
  fitKey = null,
}) {
  const chartContainerRef = useRef(null);
  const rsiContainerRef = useRef(null);
  const markersApiRef = useRef(null);
  const zoomedForRef = useRef(null);

  // Chart & Series Instances
  const chartRef = useRef(null);
  const candleSeriesRef = useRef(null);
  const volumeSeriesRef = useRef(null);
  const volumeMaRef = useRef(null);
  const ema9SeriesRef = useRef(null);
  const ema21SeriesRef = useRef(null);
  const ema50SeriesRef = useRef(null);
  const vwapSeriesRef = useRef(null);
  const pluginRef = useRef(null);

  // RSI Chart Instances
  const rsiChartRef = useRef(null);
  const rsiSeriesRef = useRef(null);

  // Active Tool state: 'select', 'trendline', 'ray', 'rectangle', 'fibonacci', 'long', 'short'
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
  const [showVOL, setShowVOL] = useState(true);
  const candlesHaveVolume = useMemo(() => (candles || []).some((c) => (c.volume || 0) > 0), [candles]);
  const [showRSI, setShowRSI] = useState(false);
  const [showBB, setShowBB] = useState(false);
  const [showST, setShowST] = useState(false);
  const [showMACD, setShowMACD] = useState(false);
  const [showIndSettings, setShowIndSettings] = useState(false);
  const [ind, setInd] = useState(loadInd);
  useEffect(() => { try { localStorage.setItem('stockgpt_indicators', JSON.stringify(ind)); } catch { /* storage blocked */ } }, [ind]);
  const bbUpperRef = useRef(null);
  const bbMidRef = useRef(null);
  const bbLowerRef = useRef(null);
  const stSeriesRef = useRef(null);
  const macdContainerRef = useRef(null);
  const macdChartRef = useRef(null);
  const macdLineRef = useRef(null);
  const macdSignalRef = useRef(null);
  const macdHistRef = useRef(null);
  const theme = useTheme();
  const colorDefaults = indicatorColorDefaults(CHART_THEMES[theme] || CHART_THEMES.dark);
  const indColor = (k) => ind.colors?.[k] || colorDefaults[k];

  // References to keep plugin renderer synchronized with latest React state
  const drawingsRef = useRef(drawings);
  drawingsRef.current = drawings;

  const currentDrawingRef = useRef(currentDrawing);
  currentDrawingRef.current = currentDrawing;

  const selectedIdRef = useRef(selectedId);
  selectedIdRef.current = selectedId;
  const hoveredIdRef = useRef(null);   // drawing under the mouse: shows its handles (like TradingView)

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
        localStorage.setItem(`drawings_${symbol}`, JSON.stringify(newDrawings.filter((d) => !d.temp)));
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
        temp: true,
        l1: startIdx,
        p1: p1_price,
        t1: allCandles[startIdx]?.time,
        l2: Math.max(startIdx + 2, endIdx),
        p2: p2_price,
        t2: allCandles[Math.min(allCandles.length - 1, Math.max(startIdx + 2, endIdx))]?.time,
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
        tickMarkFormatter: (time, tickMarkType) => {
          // TradingView-style axis: year / month / day labels at boundaries, clock time within a day (IST)
          const timestamp = typeof time === 'number' ? time : (time.timestamp || (new Date(time).getTime() / 1000));
          const date = new Date(timestamp * 1000);
          const opt = { timeZone: 'Asia/Kolkata' };
          if (tickMarkType === 0) return date.toLocaleDateString('en-IN', { ...opt, year: 'numeric' });
          if (tickMarkType === 1) return date.toLocaleDateString('en-IN', { ...opt, month: 'short' });
          if (tickMarkType === 2) return date.toLocaleDateString('en-IN', { ...opt, day: 'numeric', month: 'short' });
          return date.toLocaleTimeString('en-IN', { ...opt, hour12: false, hour: '2-digit', minute: '2-digit' });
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
    // Volume moving average shares the volume overlay scale
    const volMa = chart.addSeries(LineSeries, {
      priceScaleId: '', color: '#2962ff', lineWidth: 1, priceLineVisible: false, lastValueVisible: false,
      crosshairMarkerVisible: false, visible: false, title: 'Vol MA',
    });

    // Indicators Lines
    const ema9 = chart.addSeries(LineSeries, { color: ct.ema9, lineWidth: 1.5, title: 'EMA 9' });
    const ema21 = chart.addSeries(LineSeries, { color: ct.ema21, lineWidth: 1.5, title: 'EMA 21' });
    const ema50 = chart.addSeries(LineSeries, { color: ct.ema50, lineWidth: 1.5, title: 'EMA 50' });
    const vwap = chart.addSeries(LineSeries, { color: ct.vwap, lineWidth: 2, title: 'VWAP' });
    const bandOpts = { lineWidth: 1, priceLineVisible: false, lastValueVisible: false, visible: false };
    const bbU = chart.addSeries(LineSeries, { ...bandOpts, color: '#0ea5e9', title: 'BB upper' });
    const bbM = chart.addSeries(LineSeries, { ...bandOpts, color: '#0ea5e9', lineStyle: 2, title: 'BB basis' });
    const bbL = chart.addSeries(LineSeries, { ...bandOpts, color: '#0ea5e9', title: 'BB lower' });
    const st = chart.addSeries(LineSeries, { lineWidth: 2, priceLineVisible: false, lastValueVisible: true, visible: false, title: 'Supertrend' });

    // Attach our TradingView Drawings Plugin directly to the series!
    const plugin = new TradingViewDrawingsPlugin(
      () => drawingsRef.current,
      () => currentDrawingRef.current,
      () => ({ selectedId: selectedIdRef.current, hoveredId: hoveredIdRef.current })
    );
    candleSeries.attachPrimitive(plugin);
    pluginRef.current = plugin;

    chartRef.current = chart;
    candleSeriesRef.current = candleSeries;
    markersApiRef.current = null; // markers attach to this new series on the next marker update
    volumeSeriesRef.current = volumeSeries;
    volumeMaRef.current = volMa;
    ema9SeriesRef.current = ema9;
    ema21SeriesRef.current = ema21;
    ema50SeriesRef.current = ema50;
    vwapSeriesRef.current = vwap;
    bbUpperRef.current = bbU;
    bbMidRef.current = bbM;
    bbLowerRef.current = bbL;
    stSeriesRef.current = st;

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
          volume: param.seriesData.get(volumeSeries)?.value,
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

  // Keeps a lower pane (RSI / MACD) scrolled and zoomed exactly with the main chart
  const syncPane = (sub) => {
    const main = chartRef.current;
    if (!main) return () => {};
    const apply = (range) => { if (range) { try { sub.timeScale().setVisibleLogicalRange(range); } catch (e) { /* pane not ready */ } } };
    main.timeScale().subscribeVisibleLogicalRangeChange(apply);
    apply(main.timeScale().getVisibleLogicalRange());
    return () => { try { main.timeScale().unsubscribeVisibleLogicalRangeChange(apply); } catch (e) { /* chart gone */ } };
  };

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
      title: `RSI ${ind.rsi}`,
    });

    // Reference lines
    rsiSeries.createPriceLine({ price: 70, color: '#f23645', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: 'Overbought (70)' });
    rsiSeries.createPriceLine({ price: 30, color: '#089981', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: 'Oversold (30)' });
    rsiSeries.createPriceLine({ price: 50, color: rt.midLine, lineWidth: 1, lineStyle: 3, axisLabelVisible: false });

    rsiChartRef.current = rsiChart;
    rsiSeriesRef.current = rsiSeries;

    if (candles.length > ind.rsi) {
      rsiSeries.setData(padToCandles(candles, calculateRSI(candles, ind.rsi)));
    }
    const unsync = syncPane(rsiChart);

    return () => {
      unsync();
      try { rsiChart.remove(); } catch (e) {}
      rsiChartRef.current = null;
    };
  }, [showRSI]);

  // 3a. MACD pane (fast, slow, signal) - time-synced with the main chart like the RSI pane
  useEffect(() => {
    if (!showMACD || !macdContainerRef.current) {
      if (macdChartRef.current) { try { macdChartRef.current.remove(); } catch (e) {} macdChartRef.current = null; }
      return;
    }
    macdContainerRef.current.innerHTML = '';
    const rt = CHART_THEMES[getTheme()];
    const mc = createChart(macdContainerRef.current, {
      layout: { background: { type: ColorType.Solid, color: rt.subBackground }, textColor: rt.text, fontSize: 11 },
      grid: { vertLines: { color: rt.grid }, horzLines: { color: rt.grid } },
      timeScale: { visible: false },
      rightPriceScale: { borderColor: rt.border, scaleMargins: { top: 0.15, bottom: 0.1 } },
      autoSize: true,
    });
    macdHistRef.current = mc.addSeries(HistogramSeries, { priceLineVisible: false, lastValueVisible: false });
    macdLineRef.current = mc.addSeries(LineSeries, { color: '#2962ff', lineWidth: 2, priceLineVisible: false, title: 'MACD' });
    macdSignalRef.current = mc.addSeries(LineSeries, { color: '#f97316', lineWidth: 1.5, priceLineVisible: false, title: 'Signal' });
    macdChartRef.current = mc;
    if (candles.length) {
      const m = calculateMACD(candles, ind.macd.fast, ind.macd.slow, ind.macd.signal);
      macdHistRef.current.setData(padToCandles(candles, m.hist));
      macdLineRef.current.setData(padToCandles(candles, m.macd));
      macdSignalRef.current.setData(padToCandles(candles, m.signal));
    }
    const unsync = syncPane(mc);
    return () => { unsync(); try { mc.remove(); } catch (e) {} macdChartRef.current = null; };
  }, [showMACD]);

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
    macdChartRef.current?.applyOptions({
      ...base,
      layout: { ...base.layout, background: { type: ColorType.Solid, color: ct.subBackground } },
    });
    pluginRef.current?.requestUpdate?.();
  }, [theme]);

  // 3c. Indicator line colours (user-picked in ⚙ settings, else the theme default). Runs after the theme effect
  // and whenever the RSI / MACD panes are re-created, so a picked colour is never overwritten.
  useEffect(() => {
    ema9SeriesRef.current?.applyOptions({ color: indColor('ema1') });
    ema21SeriesRef.current?.applyOptions({ color: indColor('ema2') });
    ema50SeriesRef.current?.applyOptions({ color: indColor('ema3') });
    vwapSeriesRef.current?.applyOptions({ color: indColor('vwap') });
    [bbUpperRef, bbMidRef, bbLowerRef].forEach((r) => r.current?.applyOptions({ color: indColor('bb') }));
    rsiSeriesRef.current?.applyOptions({ color: indColor('rsi') });
    macdLineRef.current?.applyOptions({ color: indColor('macd') });
    macdSignalRef.current?.applyOptions({ color: indColor('signal') });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [theme, JSON.stringify(ind.colors || {}), showRSI, showMACD]);

  // 4. Update Candles & Indicators Data
  const hasFittedRef = useRef(false);
  const currentCandleRef = useRef(null);
  const dataStepRef = useRef(0); // bar length (s) of the candles currently on the chart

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
    // Typical gap between recent bars = the loaded data's bar length. Lower quartile, so overnight gaps (longer) and
    // the odd irregular bar Yahoo sometimes adds (shorter) don't skew it.
    const gaps = [];
    for (let i = Math.max(1, uniqueCandles.length - 40); i < uniqueCandles.length; i++) gaps.push(uniqueCandles[i].time - uniqueCandles[i - 1].time);
    gaps.sort((a, b) => a - b);
    dataStepRef.current = gaps.length >= 3 ? gaps[Math.floor(gaps.length / 4)] : 0;

    // Volume indicator (TradingView-style: toggle, MA, colours, opacity, height, labels).
    // Indices report no volume, so the bars are hidden for them.
    const vo = ind.vol || DEFAULT_IND.vol;
    const showVolume = showVOL && uniqueCandles.some((c) => (c.volume || 0) > 0);
    if (volumeSeriesRef.current) {
      const alpha = Math.min(100, Math.max(5, Number(vo.opacity) || 60)) / 100;
      const upC = hexToRgba(vo.up, alpha);
      const downC = hexToRgba(vo.down, alpha);
      volumeSeriesRef.current.applyOptions({ visible: showVolume, lastValueVisible: !!vo.labels, priceLineVisible: false });
      volumeSeriesRef.current.setData(showVolume ? uniqueCandles.map((c, i) => {
        const ref = vo.prevClose && i > 0 ? uniqueCandles[i - 1].close : c.open;
        return { time: c.time, value: c.volume || 0, color: c.close >= ref ? upC : downC };
      }) : []);
      const h = Math.min(60, Math.max(5, Number(vo.height) || 28)) / 100;
      volumeSeriesRef.current.priceScale().applyOptions({ scaleMargins: { top: 1 - h, bottom: 0 } });
    }
    if (volumeMaRef.current) {
      const showMa = showVolume && !!vo.showMA;
      volumeMaRef.current.applyOptions({ visible: showMa, color: vo.maColor, title: `Vol MA ${vo.ma}`, lastValueVisible: showMa && !!vo.labels });
      volumeMaRef.current.setData(showMa ? volumeSMA(uniqueCandles, Math.max(1, Math.round(vo.ma) || 20)) : []);
    }

    // EMAs. A hidden series must be EMPTIED, not just hidden: the chart's time axis is the union of every series'
    // timestamps (visible or not), so stale 15m EMA points left in a hidden series would spread 1h candles apart.
    if (ema9SeriesRef.current) {
      ema9SeriesRef.current.applyOptions({ visible: showEMA9 });
      ema9SeriesRef.current.setData(showEMA9 ? calculateEMA(uniqueCandles, ind.ema[0]) : []);
      ema9SeriesRef.current.applyOptions({ title: `EMA ${ind.ema[0]}` });
    }
    if (ema21SeriesRef.current) {
      ema21SeriesRef.current.applyOptions({ visible: showEMA21 });
      ema21SeriesRef.current.setData(showEMA21 ? calculateEMA(uniqueCandles, ind.ema[1]) : []);
      ema21SeriesRef.current.applyOptions({ title: `EMA ${ind.ema[1]}` });
    }
    if (ema50SeriesRef.current) {
      ema50SeriesRef.current.applyOptions({ visible: showEMA50 });
      ema50SeriesRef.current.setData(showEMA50 ? calculateEMA(uniqueCandles, ind.ema[2]) : []);
      ema50SeriesRef.current.applyOptions({ title: `EMA ${ind.ema[2]}` });
    }

    // VWAP. Indices (NIFTY 50, SENSEX...) report no volume, so VWAP doesn't exist for them: hide it.
    // It restarts each session on intraday charts; on daily and longer charts a one-bar session would just trace the
    // candles, so it's anchored to a longer period instead (month on 1D, year on 1W, whole history on 1M/1Y).
    const hasVolume = uniqueCandles.some((c) => (c.volume || 0) > 0);
    const barStep = uniqueCandles.length > 1 ? uniqueCandles[uniqueCandles.length - 1].time - uniqueCandles[uniqueCandles.length - 2].time : 0;
    const vwapAnchor = barStep && barStep < 86400 ? 'D' : barStep < 4 * 86400 ? 'M' : barStep < 20 * 86400 ? 'Y' : 'ALL';
    if (vwapSeriesRef.current) {
      vwapSeriesRef.current.applyOptions({
        visible: showVWAP && hasVolume,
        title: vwapAnchor === 'D' ? 'VWAP' : `VWAP (${vwapAnchor === 'ALL' ? 'all' : vwapAnchor})`,
      });
      vwapSeriesRef.current.setData(showVWAP && hasVolume ? calculateAnchoredVWAP(uniqueCandles, vwapAnchor) : []);
    }

    // Bollinger Bands
    const bb = showBB ? calculateBollinger(uniqueCandles, ind.bb.period, ind.bb.mult) : { upper: [], middle: [], lower: [] };
    [[bbUpperRef, bb.upper], [bbMidRef, bb.middle], [bbLowerRef, bb.lower]].forEach(([r, d]) => {
      if (r.current) { r.current.applyOptions({ visible: showBB }); r.current.setData(d); }
    });

    // Supertrend (green below price in an uptrend, red above in a downtrend)
    if (stSeriesRef.current) {
      stSeriesRef.current.applyOptions({ visible: showST, title: `ST ${ind.st.period},${ind.st.mult}` });
      const stUp = indColor('stUp'), stDown = indColor('stDown');
      stSeriesRef.current.setData(showST ? calculateSupertrend(uniqueCandles, ind.st.period, ind.st.mult).map(({ time, value, trend }) => ({ time, value, color: trend === 1 ? stUp : stDown })) : []);
    }

    // RSI
    if (showRSI && rsiSeriesRef.current && uniqueCandles.length > ind.rsi) {
      rsiSeriesRef.current.setData(padToCandles(uniqueCandles, calculateRSI(uniqueCandles, ind.rsi)));
      rsiSeriesRef.current.applyOptions({ title: `RSI ${ind.rsi}` });
    }

    // MACD
    if (showMACD && macdLineRef.current) {
      const m = calculateMACD(uniqueCandles, ind.macd.fast, ind.macd.slow, ind.macd.signal);
      macdHistRef.current.setData(padToCandles(uniqueCandles, m.hist));
      macdLineRef.current.setData(padToCandles(uniqueCandles, m.macd));
      macdSignalRef.current.setData(padToCandles(uniqueCandles, m.signal));
    }

    // Auto-center and fit both time scale and price scale when a stock or candles change
    if (!hasFittedRef.current && chartRef.current) {
      chartRef.current.priceScale('right').applyOptions({ autoScale: true });
      chartRef.current.timeScale().fitContent();
      hasFittedRef.current = true;
    }
    pluginRef.current?.requestUpdate();
  }, [candles, showEMA9, showEMA21, showEMA50, showVWAP, showVOL, showRSI, showBB, showST, showMACD, ind]);

  // Reset fit flag and re-enable price scale autoScale when symbol changes
  useEffect(() => {
    hasFittedRef.current = false;
    if (chartRef.current) {
      chartRef.current.priceScale('right').applyOptions({ autoScale: true });
      chartRef.current.timeScale().fitContent();
    }
  }, [symbol, fitKey]);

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

      // New bar when the tick belongs to the next slot (slots are aligned to the 09:15 IST open, like NSE/Yahoo).
      // Without this the last candle kept stretching after its minute ended and the chart looked frozen.
      const step = TF_SECONDS[timeframe];
      // Just switched timeframe and the new candles haven't arrived: the chart still holds the old timeframe's bars,
      // so don't start new-size bars on top of them (they'd break the candle spacing). Resume once the data matches.
      if (step && dataStepRef.current && (dataStepRef.current < step * 0.75 || dataStepRef.current > step * 1.5)) return;
      if (step) {
        const t = Number(currentTick.timestamp) || Math.floor(Date.now() / 1000);
        const open915 = Math.floor((t + 19800) / 86400) * 86400 - 19800 + (9 * 60 + 15) * 60;
        if (t >= open915) {
          const slot = open915 + Math.floor((t - open915) / step) * step;
          if (slot > cur.time) {
            const bar = { time: slot, open: currentTick.ltp, high: currentTick.ltp, low: currentTick.ltp, close: currentTick.ltp };
            currentCandleRef.current = bar;
            candleSeriesRef.current.update(bar);
            pluginRef.current?.requestUpdate();
            return;
          }
        }
      }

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
  }, [currentTick, symbol, candles, isMarketOpen, timeframe]);

  // One-time upgrade: drawings saved before times were stored get their times from the chart they are opened on
  useEffect(() => {
    const legacy = drawings.some((d) => d.t1 == null && !d.temp && d.l1 != null);
    if (!legacy || !candles?.length) return;
    const m = makeTimeMapper(candleSeriesRef.current, TF_SECONDS[timeframe] || 86400);
    if (!m.ready) return;
    updateDrawings(drawings.map((d) => (d.t1 == null && !d.temp && d.l1 != null ? { ...d, t1: m.toTime(d.l1), t2: m.toTime(d.l2 ?? d.l1) } : d)), false);
  }, [drawings, candles, timeframe, updateDrawings]);

  // Timeframe/data changed: shapes keep their dates and prices, so repaint them against the new bars
  useEffect(() => { pluginRef.current?.requestUpdate(); }, [candles, timeframe]);

  // ==================== INTERACTIVE MOUSE / DRAWING HANDLERS ====================

  // Time <-> bar-index mapper for the bars currently on the chart (drawings are stored in time + price)
  const getMapper = () => makeTimeMapper(candleSeriesRef.current, TF_SECONDS[timeframe] || 86400);
  const resolvedDrawings = (m = getMapper()) => drawingsRef.current.map((d) => resolveDrawing(d, m));
  const xOf = (timeScale, l) => logicalToPixel(timeScale, l);

  // Stop the chart from panning for the rest of this press (set immediately, not on the next render)
  const freezeChartPan = () => {
    try { chartRef.current?.applyOptions({ handleScroll: { pressedMouseMove: false, horzTouchDrag: false, vertTouchDrag: false } }); } catch (e) { /* chart gone */ }
  };
  const dragMovedRef = useRef(false);
  const dragSnapshotRef = useRef(null); // drawings before the drag began, for undo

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
    return { logical, price, x, y, time: getMapper().toTime(logical) };
  };

  // Helper: Find which drawing handle (corner/anchor) is under the cursor
  const findHandleAtCoords = (coords, list = resolvedDrawings()) => {
    const chart = chartRef.current;
    const series = candleSeriesRef.current;
    if (!chart || !series) return null;
    const timeScale = chart.timeScale();

    // Prioritize currently selected drawing first
    const targetDrawings = selectedId
      ? [list.find((d) => d.id === selectedId), ...list.filter((d) => d.id !== selectedId)].filter(Boolean)
      : list;

    for (const d of targetDrawings) {
      const x1 = xOf(timeScale, d.l1);
      const y1 = series.priceToCoordinate(d.p1);
      const x2 = xOf(timeScale, d.l2);
      const y2 = series.priceToCoordinate(d.p2);
      if (x1 == null || y1 == null) continue;

      if (d.temp) continue;
      if (d.type === 'trendline' || d.type === 'fibonacci') {
        if (x2 == null || y2 == null) continue;
        if (Math.hypot(coords.x - x1, coords.y - y1) < 9) return { drawingId: d.id, handle: 'resize', set: { l: 1, p: 1 }, cursor: 'pointer' };
        if (Math.hypot(coords.x - x2, coords.y - y2) < 9) return { drawingId: d.id, handle: 'resize', set: { l: 2, p: 2 }, cursor: 'pointer' };
      } else if (d.type === 'rectangle') {
        if (x2 == null || y2 == null) continue;
        // 4 corners (resize both ways) + 4 edge midpoints (top/bottom: up-down only, left/right: sideways only)
        for (const h of rectangleHandles(x1, y1, x2, y2)) {
          if (Math.hypot(coords.x - h.x, coords.y - h.y) < 9) return { drawingId: d.id, handle: 'resize', set: h.set, cursor: h.cursor };
        }
      } else if (d.type === 'long' || d.type === 'short') {
        const yT = series.priceToCoordinate(d.p2), yS = series.priceToCoordinate(d.p3);
        if (x2 == null || yT == null || yS == null) continue;
        for (const h of positionHandles(x1, x2, y1, yT, yS)) {
          if (Math.hypot(coords.x - h.x, coords.y - h.y) < 9) return { drawingId: d.id, handle: 'resize', set: h.set, cursor: h.cursor };
        }
      }
      // Horizontal lines have no resize handle: grabbing the line anywhere moves it (see findBodyAtCoords)
    }
    return null;
  };

  // Helper: which drawing's body (line / inside of a rectangle) is under the cursor, topmost first
  const findBodyAtCoords = (coords, list = resolvedDrawings()) => {
    const chart = chartRef.current;
    const series = candleSeriesRef.current;
    if (!chart || !series) return null;
    const timeScale = chart.timeScale();

    for (let i = list.length - 1; i >= 0; i--) {
      const d = list[i];
      const x1 = xOf(timeScale, d.l1);
      const y1 = series.priceToCoordinate(d.p1);
      const x2 = xOf(timeScale, d.l2);
      const y2 = series.priceToCoordinate(d.p2);
      if (y1 == null) continue;

      if (d.type === 'ray') {
        if (Math.abs(coords.y - y1) < 6) return d; // infinite both ways: anywhere along it
        continue;
      }
      if (x1 == null) continue;
      if (d.type === 'trendline') {
        if (x2 == null || y2 == null) continue;
        const C = x2 - x1;
        const D = y2 - y1;
        const lenSq = C * C + D * D;
        const param = lenSq ? Math.min(1, Math.max(0, ((coords.x - x1) * C + (coords.y - y1) * D) / lenSq)) : 0;
        if (Math.hypot(coords.x - (x1 + param * C), coords.y - (y1 + param * D)) < 8) return d;
      } else if (d.type === 'rectangle') {
        if (x2 == null || y2 == null) continue;
        const xl = Math.min(x1, x2), xr = Math.max(x1, x2), yt = Math.min(y1, y2), yb = Math.max(y1, y2);
        const inX = coords.x >= xl - 5 && coords.x <= xr + 5;
        const inY = coords.y >= yt - 5 && coords.y <= yb + 5;
        // Only the border counts (the inside stays free for panning the chart), unless the box is already selected
        const onBorder = (inX && (Math.abs(coords.y - yt) < 5 || Math.abs(coords.y - yb) < 5))
          || (inY && (Math.abs(coords.x - xl) < 5 || Math.abs(coords.x - xr) < 5));
        if (onBorder || (d.id === selectedIdRef.current && inX && inY)) return d;
      } else if (d.type === 'long' || d.type === 'short') {
        const yT = series.priceToCoordinate(d.p2), yS = series.priceToCoordinate(d.p3);
        if (x2 == null || yT == null || yS == null) continue;
        const top = Math.min(y1, yT, yS), bottom = Math.max(y1, yT, yS);
        if (coords.x >= Math.min(x1, x2) - 4 && coords.x <= Math.max(x1, x2) + 4 && coords.y >= top - 4 && coords.y <= bottom + 4) return d;
      } else if (d.type === 'fibonacci') {
        if (x2 == null || y2 == null) continue;
        const { left, right } = fibExtent(x1, x2);
        if (coords.y >= Math.min(y1, y2) - 5 && coords.y <= Math.max(y1, y2) + 5 && coords.x >= left - 5 && coords.x <= right + 5) return d;
      }
    }
    return null;
  };

  const handleMouseDown = (e) => {
    if (e.button !== 0) return; // Left click only

    const coords = getCoordinates(e);
    if (!coords) return;

    if (activeTool === 'select') {
      const list = resolvedDrawings();
      dragMovedRef.current = false;
      dragSnapshotRef.current = drawingsRef.current;

      // 1. A corner / end handle: resize
      const hitHandle = findHandleAtCoords(coords, list);
      if (hitHandle) {
        freezeChartPan();
        setSelectedId(hitHandle.drawingId);
        setDragHandle(hitHandle);
        return;
      }

      // 2. The shape itself: select it and pick it up - press and drag moves the whole drawing
      const body = findBodyAtCoords(coords, list);
      if (body) {
        freezeChartPan();
        setSelectedId(body.id);
        setDragHandle({ drawingId: body.id, handle: 'move', startL: coords.logical, startP: coords.price, orig: body });
      } else {
        setSelectedId(null);
      }
      pluginRef.current?.requestUpdate();
      return;
    }

    const newId = `d_${Date.now()}_${Math.random().toString(36).substr(2, 5)}`;
    const point = { l1: coords.logical, p1: coords.price, t1: coords.time, l2: coords.logical, p2: coords.price, t2: coords.time };

    // Long / Short Position: one click places it with a default 1:2 risk/reward (drag the handles to adjust)
    if (activeTool === 'long' || activeTool === 'short') {
      const series = candleSeriesRef.current;
      const isLong = activeTool === 'long';
      const priceAt = (dy, fallbackPct) => series.coordinateToPrice(coords.y + dy) ?? coords.price * (1 - fallbackPct);
      const target = isLong ? priceAt(-70, -0.02) : priceAt(70, 0.02);
      const stop = isLong ? priceAt(35, 0.01) : priceAt(-35, -0.01);
      const l2 = coords.logical + 25;
      const newD = { id: newId, type: activeTool, l1: coords.logical, t1: coords.time, l2, t2: getMapper().toTime(l2),
        p1: coords.price, p2: target, p3: stop };
      updateDrawings([...drawings, newD]);
      setSelectedId(newD.id);
      setActiveTool('select');
      return;
    }

    // Horizontal line: one click places it
    if (activeTool === 'ray') {
      const newD = { id: newId, type: 'ray', ...point };
      updateDrawings([...drawings, newD]);
      setSelectedId(newD.id);
      setActiveTool('select');
      return;
    }

    setCurrentDrawing({ id: newId, type: activeTool, ...point });
    pluginRef.current?.requestUpdate();
  };

  const handleMouseMove = (e) => {
    const coords = getCoordinates(e);
    if (!coords) return;

    // A. Dragging: resize a corner/end, or move the whole drawing
    if (dragHandle) {
      const m = getMapper();
      const at = (n, l, p) => ({ [`l${n}`]: l, [`t${n}`]: m.toTime(l), [`p${n}`]: p });
      dragMovedRef.current = true;
      setDrawings((prev) =>
        prev.map((d) => {
          if (d.id !== dragHandle.drawingId) return d;
          const { handle } = dragHandle;
          if (handle === 'move') {
            const o = dragHandle.orig;
            const dL = coords.logical - dragHandle.startL; // shift by bars, so the shape keeps its size on screen
            const dP = coords.price - dragHandle.startP;
            return { ...d, ...at(1, o.l1 + dL, o.p1 + dP), ...at(2, o.l2 + dL, o.p2 + dP), ...(o.p3 != null ? { p3: o.p3 + dP } : {}) };
          }
          const set = dragHandle.set;
          if (!set) return d;
          const upd = { ...d };
          if (set.l) { upd[`l${set.l}`] = coords.logical; upd[`t${set.l}`] = coords.time; }   // edge: only its side moves
          if (set.p) upd[`p${set.p}`] = coords.price;
          return upd;
        })
      );
      pluginRef.current?.requestUpdate();
      return;
    }

    // B. If currently creating a new drawing
    if (currentDrawing) {
      setCurrentDrawing((prev) => (prev ? { ...prev, l2: coords.logical, p2: coords.price, t2: coords.time } : null));
      pluginRef.current?.requestUpdate();
      return;
    }

    // C. Select mode: resize cursor on handles, move cursor on a shape
    if (activeTool === 'select') {
      const list = resolvedDrawings();
      const handle = findHandleAtCoords(coords, list);
      const body = handle ? null : findBodyAtCoords(coords, list);
      setCursorStyle(handle ? handle.cursor : body ? 'move' : 'default');
      const hovered = handle?.drawingId || body?.id || null;
      if (hovered !== hoveredIdRef.current) {
        hoveredIdRef.current = hovered;
        pluginRef.current?.requestUpdate();
      }
    }
  };

  const handleMouseLeave = () => {
    if (hoveredIdRef.current) {
      hoveredIdRef.current = null;
      pluginRef.current?.requestUpdate();
    }
    handleMouseUp();
  };

  const handleMouseUp = () => {
    if (dragHandle) {
      // Save the moved/resized drawing (only if it actually moved, so a plain click does not fill the undo history)
      if (dragMovedRef.current) {
        const before = dragSnapshotRef.current;
        if (before) { setUndoStack((st) => [...st, before]); setRedoStack([]); }
        updateDrawings([...drawingsRef.current], false);
      }
      dragMovedRef.current = false;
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

        <button
          onClick={() => setActiveTool('long')}
          title="Long Position (click to place, drag handles for target / stop)"
          className={`p-2 rounded-lg transition-colors ${
            activeTool === 'long' ? 'bg-blue-600 text-white shadow-lg shadow-blue-900/40' : 'text-slate-400 hover:text-emerald-300 hover:bg-slate-800'
          }`}
        >
          <svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.4">
            <rect x="2" y="2" width="12" height="7" rx="1" fill="rgba(8,153,129,0.35)" stroke="#089981" />
            <rect x="2" y="9" width="12" height="5" rx="1" fill="rgba(242,54,69,0.3)" stroke="#f23645" />
          </svg>
        </button>

        <button
          onClick={() => setActiveTool('short')}
          title="Short Position (click to place, drag handles for target / stop)"
          className={`p-2 rounded-lg transition-colors ${
            activeTool === 'short' ? 'bg-blue-600 text-white shadow-lg shadow-blue-900/40' : 'text-slate-400 hover:text-rose-300 hover:bg-slate-800'
          }`}
        >
          <svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.4">
            <rect x="2" y="2" width="12" height="5" rx="1" fill="rgba(242,54,69,0.3)" stroke="#f23645" />
            <rect x="2" y="7" width="12" height="7" rx="1" fill="rgba(8,153,129,0.35)" stroke="#089981" />
          </svg>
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
      <div className="flex-1 flex flex-col h-full relative overflow-hidden" data-chart-workspace>
        {/* Top Indicator Ribbon with TradingView-Style Candle OHLC Inspector (own layer above the chart, so the
            settings dropdown opens over the candles instead of behind them) */}
        <div className="h-8 bg-dark-900/90 border-b border-slate-800/80 px-3 flex items-center justify-between text-xs relative z-30 shrink-0">
          <div className="flex items-center gap-2">
            <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider mr-1">Indicators:</span>

            {/* EMA 9 */}
            <button
              onClick={() => setShowEMA9(!showEMA9)}
              className={`px-2 py-0.5 rounded text-[11px] font-mono font-medium transition-colors border ${
                showEMA9 ? 'bg-cyan-950/70 border-cyan-500 text-cyan-300' : 'bg-dark-800 border-slate-700 text-slate-500 hover:text-slate-300'
              }`}
            >
              EMA {ind.ema[0]}
            </button>

            {/* EMA 21 */}
            <button
              onClick={() => setShowEMA21(!showEMA21)}
              className={`px-2 py-0.5 rounded text-[11px] font-mono font-medium transition-colors border ${
                showEMA21 ? 'bg-amber-950/70 border-amber-500 text-amber-300' : 'bg-dark-800 border-slate-700 text-slate-500 hover:text-slate-300'
              }`}
            >
              EMA {ind.ema[1]}
            </button>

            {/* EMA 50 */}
            <button
              onClick={() => setShowEMA50(!showEMA50)}
              className={`px-2 py-0.5 rounded text-[11px] font-mono font-medium transition-colors border ${
                showEMA50 ? 'bg-fuchsia-950/70 border-fuchsia-500 text-fuchsia-300' : 'bg-dark-800 border-slate-700 text-slate-500 hover:text-slate-300'
              }`}
            >
              EMA {ind.ema[2]}
            </button>

            {/* Volume (TradingView-style; options in the settings panel) */}
            <button
              onClick={() => setShowVOL(!showVOL)}
              disabled={!candlesHaveVolume}
              title={candlesHaveVolume ? `Volume${ind.vol?.showMA ? ` + MA ${ind.vol.ma}` : ''} (options in ⚙)` : 'No volume data for indices'}
              className={`px-2 py-0.5 rounded text-[11px] font-mono font-medium transition-colors border disabled:opacity-40 disabled:cursor-not-allowed ${
                showVOL && candlesHaveVolume ? 'bg-teal-950/70 border-teal-500 text-teal-300' : 'bg-dark-800 border-slate-700 text-slate-500 hover:text-slate-300'
              }`}
            >
              VOL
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
              RSI ({ind.rsi})
            </button>

            {[
              ['ST', `Supertrend (${ind.st.period}, ${ind.st.mult})`, showST, setShowST, 'bg-emerald-950/70 border-emerald-500 text-emerald-300'],
              ['BB', `Bollinger (${ind.bb.period}, ${ind.bb.mult})`, showBB, setShowBB, 'bg-sky-950/70 border-sky-500 text-sky-300'],
              ['MACD', `MACD (${ind.macd.fast}, ${ind.macd.slow}, ${ind.macd.signal})`, showMACD, setShowMACD, 'bg-indigo-950/70 border-indigo-500 text-indigo-300'],
            ].map(([k, title, on, set, cls]) => (
              <button key={k} onClick={() => set(!on)} title={title}
                className={`px-2 py-0.5 rounded text-[11px] font-mono font-medium transition-colors border ${on ? cls : 'bg-dark-800 border-slate-700 text-slate-500 hover:text-slate-300'}`}>
                {k === 'ST' ? `ST ${ind.st.period},${ind.st.mult}` : k === 'BB' ? `BB ${ind.bb.period},${ind.bb.mult}` : `MACD`}
              </button>
            ))}

            <div className="relative">
              <button onClick={() => setShowIndSettings((v) => !v)} title="Indicator settings"
                className={`px-1.5 py-0.5 rounded text-[11px] border ${showIndSettings ? 'border-blue-500 text-blue-300' : 'border-slate-700 text-slate-400 hover:text-white'}`}>⚙</button>
              {showIndSettings && <IndicatorSettings ind={ind} setInd={setInd} defaults={DEFAULT_IND} colorDefaults={colorDefaults} />}
            </div>
          </div>

          {/* Right Status Indicator / Hover Info */}
          <div className="flex items-center gap-2 text-slate-500 text-[11px] font-mono">
            {activeTool !== 'select' ? (
              <span className="text-amber-400 font-sans font-medium animate-pulse">
                {activeTool === 'long' || activeTool === 'short'
                  ? `Click on the chart to place a ${activeTool} position at that price`
                  : `Click & drag on chart to draw ${activeTool} (Chart pan paused)`}
              </span>
            ) : dragHandle ? (
              <span className="text-emerald-400 font-sans font-medium animate-pulse">
                Extending edge handle...
              </span>
            ) : selectedId ? (
              <span className="text-blue-400 font-sans font-medium">
                Drawing selected — drag a corner or edge handle to resize, the border to move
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
              {typeof hoveredCandle.volume === 'number' && (
                <span className="text-slate-400">Vol: <strong className="text-teal-300">{VOL_FMT.format(hoveredCandle.volume)}</strong></span>
              )}
            </div>
          </div>
        )}

        {/* Candlestick Chart Area + Interactive Drawing Event Layer */}
        <div
          className="flex-1 w-full relative min-h-[300px]"
          style={{
            cursor: dragHandle?.handle === 'move' ? 'grabbing'
              : dragHandle?.cursor ? dragHandle.cursor
              : activeTool !== 'select' ? 'crosshair'
              : cursorStyle !== 'default' ? cursorStyle : undefined,
          }}
          onMouseDown={handleMouseDown}
          onMouseMove={handleMouseMove}
          onMouseUp={handleMouseUp}
          onMouseLeave={handleMouseLeave}
        >
          {/* Lightweight Charts Canvas with Built-in Drawing Primitive */}
          <div ref={chartContainerRef} className="absolute inset-0 w-full h-full" />
        </div>

        {/* RSI Sub-Panel (Collapsible) */}
        {showRSI && (
          <div className="h-28 border-t border-slate-800 bg-dark-900/90 relative shrink-0">
            <div className="absolute top-1 left-3 text-[10px] font-mono text-purple-400 font-semibold z-10">
              RSI ({ind.rsi}) — 70 Overbought / 30 Oversold
            </div>
            <div ref={rsiContainerRef} className="w-full h-full" />
          </div>
        )}

        {/* MACD Sub-Panel */}
        {showMACD && (
          <div className="h-28 border-t border-slate-800 bg-dark-900/90 relative shrink-0">
            <div className="absolute top-1 left-3 text-[10px] font-mono text-indigo-400 font-semibold z-10">
              MACD ({ind.macd.fast}, {ind.macd.slow}, {ind.macd.signal}) — <span style={{ color: indColor('macd') }}>MACD</span> · <span style={{ color: indColor('signal') }}>Signal</span> · histogram
            </div>
            <div ref={macdContainerRef} className="w-full h-full" />
          </div>
        )}
      </div>
    </div>
  );
}

// Memoised: re-renders only when its own props change, not on every app-wide state update
export default React.memo(InteractiveChartStation);
