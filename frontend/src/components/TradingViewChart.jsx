import React, { useEffect, useRef, useState } from 'react';
import { createChart, CandlestickSeries, HistogramSeries, ColorType } from 'lightweight-charts';

export default function TradingViewChart({ symbol, candles = [], currentTick = null, interval = '5m', isMarketOpen = true }) {
  const chartContainerRef = useRef(null);
  const chartInstanceRef = useRef(null);
  const candleSeriesRef = useRef(null);
  const volumeSeriesRef = useRef(null);
  const [chartError, setChartError] = useState(null);

  // Initialize TradingView Chart
  useEffect(() => {
    if (!chartContainerRef.current) return;

    try {
      // Remove any lingering child nodes
      chartContainerRef.current.innerHTML = '';

      const chart = createChart(chartContainerRef.current, {
        layout: {
          background: { type: ColorType.Solid, color: '#121721' },
          textColor: '#94a3b8',
          fontSize: 12,
        },
        grid: {
          vertLines: { color: '#1e293b' },
          horzLines: { color: '#1e293b' },
        },
        crosshair: {
          vertLine: { color: '#475569', width: 1, style: 2 },
          horzLine: { color: '#475569', width: 1, style: 2 },
        },
        timeScale: {
          borderColor: '#334155',
          timeVisible: true,
          secondsVisible: false,
        },
        rightPriceScale: {
          borderColor: '#334155',
          scaleMargins: {
            top: 0.1,
            bottom: 0.25,
          },
        },
        autoSize: true,
      });

      // v5 API: addSeries(CandlestickSeries, options)
      const candleSeries = chart.addSeries(CandlestickSeries, {
        upColor: '#089981',
        downColor: '#f23645',
        borderVisible: false,
        wickUpColor: '#089981',
        wickDownColor: '#f23645',
      });

      // v5 API: addSeries(HistogramSeries, options)
      const volumeSeries = chart.addSeries(HistogramSeries, {
        color: '#26a69a',
        priceFormat: {
          type: 'volume',
        },
        priceScaleId: '', // overlay
        scaleMargins: {
          top: 0.85,
          bottom: 0,
        },
      });

      chartInstanceRef.current = chart;
      candleSeriesRef.current = candleSeries;
      volumeSeriesRef.current = volumeSeries;

      const handleResize = () => {
        if (chartContainerRef.current && chart) {
          chart.applyOptions({
            width: chartContainerRef.current.clientWidth,
            height: chartContainerRef.current.clientHeight,
          });
        }
      };

      window.addEventListener('resize', handleResize);

      return () => {
        window.removeEventListener('resize', handleResize);
        try {
          chart.remove();
        } catch (e) {
          // ignore cleanup errors
        }
      };
    } catch (err) {
      console.error('TradingView chart init error:', err);
      setChartError(err.message);
    }
  }, []);

  // Update Candles on symbol/timeframe change
  useEffect(() => {
    if (!candleSeriesRef.current || !volumeSeriesRef.current || !candles || !candles.length) return;

    try {
      // Sort and deduplicate timestamps strictly in ascending order
      const sorted = [...candles].sort((a, b) => a.time - b.time);
      const uniqueCandles = [];
      let lastTime = -1;

      for (const c of sorted) {
        if (c.time > lastTime && typeof c.open === 'number') {
          uniqueCandles.push({
            time: c.time,
            open: c.open,
            high: c.high,
            low: c.low,
            close: c.close,
          });
          lastTime = c.time;
        }
      }

      if (uniqueCandles.length > 0) {
        candleSeriesRef.current.setData(uniqueCandles);

        const volumeData = uniqueCandles.map((c) => ({
          time: c.time,
          value: c.volume || 1000,
          color: c.close >= c.open ? 'rgba(8, 153, 129, 0.4)' : 'rgba(242, 54, 69, 0.4)',
        }));
        volumeSeriesRef.current.setData(volumeData);

        if (chartInstanceRef.current) {
          chartInstanceRef.current.timeScale().fitContent();
        }
      }
    } catch (err) {
      console.error('Error setting candles data:', err);
    }
  }, [candles]);

  // Live Tick Update
  useEffect(() => {
    if (!isMarketOpen) return;
    if (!currentTick || !candleSeriesRef.current || !candles || !candles.length) return;
    if (currentTick.symbol !== symbol) return;

    try {
      const lastCandle = candles[candles.length - 1];
      if (!lastCandle) return;

      const updatedCandle = {
        time: lastCandle.time,
        open: lastCandle.open,
        high: Math.max(lastCandle.high, currentTick.ltp),
        low: Math.min(lastCandle.low, currentTick.ltp),
        close: currentTick.ltp,
      };

      candleSeriesRef.current.update(updatedCandle);
    } catch (e) {
      // Ignore tick timing skew
    }
  }, [currentTick, symbol, candles, isMarketOpen]);

  if (chartError) {
    return (
      <div className="w-full h-full flex items-center justify-center bg-dark-900 text-rose-400 text-sm p-4">
        Chart Error: {chartError}
      </div>
    );
  }

  return (
    <div className="relative w-full h-full">
      <div ref={chartContainerRef} className="w-full h-full min-h-[380px]" />
    </div>
  );
}
