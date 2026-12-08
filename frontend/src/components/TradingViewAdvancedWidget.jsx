import React, { useEffect, useRef } from 'react';

export default function TradingViewAdvancedWidget({ symbol = 'RELIANCE', interval = 'D' }) {
  const containerRef = useRef(null);

  // Map symbols to NSE format for TradingView
  const cleanSymbol = symbol.replace('.NS', '').trim().toUpperCase();
  const tvSymbol = `NSE:${cleanSymbol}`;

  // Map timeframe to TradingView format
  const getTvInterval = (tf) => {
    switch (tf) {
      case '1m': return '1';
      case '5m': return '5';
      case '15m': return '15';
      case '1h': return '60';
      case '1d': return 'D';
      case '1wk': return 'W';
      case '1mo': return 'M';
      case '1y': return '12M';
      default: return '5';
    }
  };

  useEffect(() => {
    if (!containerRef.current) return;

    // Clear previous widget iframe
    containerRef.current.innerHTML = '';

    const widgetContainer = document.createElement('div');
    widgetContainer.className = 'tradingview-widget-container__widget';
    widgetContainer.style.height = '100%';
    widgetContainer.style.width = '100%';
    containerRef.current.appendChild(widgetContainer);

    const script = document.createElement('script');
    script.src = 'https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js';
    script.type = 'text/javascript';
    script.async = true;
    script.innerHTML = JSON.stringify({
      autosize: true,
      symbol: tvSymbol,
      interval: getTvInterval(interval),
      timezone: 'Asia/Kolkata', // Indian Standard Time
      theme: 'dark',
      style: '1', // Candlestick style
      locale: 'in',
      enable_publishing: false,
      hide_top_toolbar: false,
      hide_legend: false,
      save_image: true,
      calendar: false,
      hide_volume: false,
      support_host: 'https://www.tradingview.com',
      // Enable all drawing tools and indicator panels
      withdateranges: true,
      studies: [
        'STD;RSI',
        'STD;VWAP',
        'STD;EMA@tv-basicstudies'
      ],
      toolbar_bg: '#121721',
      backgroundColor: '#121721',
      gridColor: '#1e293b'
    });

    containerRef.current.appendChild(script);

    return () => {
      if (containerRef.current) {
        containerRef.current.innerHTML = '';
      }
    };
  }, [tvSymbol, interval]);

  return (
    <div className="relative w-full h-full bg-dark-800">
      <div
        ref={containerRef}
        className="tradingview-widget-container w-full h-full"
        style={{ height: '100%', minHeight: '480px' }}
      />
    </div>
  );
}
