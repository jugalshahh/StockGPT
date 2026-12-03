import { useSyncExternalStore } from 'react';

// App-wide light/dark theme. Dark is the original look; light is applied by adding
// the `light` class to <html> (see index.css + theme-light.css).
const STORAGE_KEY = 'stockgpt_theme';
const listeners = new Set();

function readStored() {
  try {
    const v = localStorage.getItem(STORAGE_KEY);
    if (v === 'light' || v === 'dark') return v;
  } catch { /* storage blocked */ }
  return 'dark';
}

let current = readStored();

function apply(theme) {
  document.documentElement.classList.toggle('light', theme === 'light');
}
apply(current);

export function getTheme() {
  return current;
}

export function setTheme(theme) {
  if (theme === current) return;
  current = theme;
  apply(theme);
  try { localStorage.setItem(STORAGE_KEY, theme); } catch { /* storage blocked */ }
  listeners.forEach((fn) => fn());
}

export function toggleTheme() {
  setTheme(current === 'light' ? 'dark' : 'light');
}

function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function useTheme() {
  return useSyncExternalStore(subscribe, getTheme, getTheme);
}

// Colours for canvas-drawn charts (lightweight-charts can't read CSS classes)
export const CHART_THEMES = {
  dark: {
    background: 'rgba(10, 16, 30, 0.55)',
    subBackground: 'rgba(8, 13, 25, 0.6)',
    text: '#94a3b8',
    grid: 'rgba(99, 120, 170, 0.12)',
    crosshair: '#475569',
    border: '#334155',
    midLine: '#64748b',
    ema9: '#00e5ff',
    ema21: '#ffd600',
    ema50: '#e040fb',
    vwap: '#2979ff',
    rsi: '#b388ff',
  },
  light: {
    background: '#ffffff',
    subBackground: '#fafbfd',
    text: '#475569',
    grid: '#eef1f5',
    crosshair: '#94a3b8',
    border: '#d5dce6',
    midLine: '#94a3b8',
    ema9: '#0891b2',
    ema21: '#d97706',
    ema50: '#c026d3',
    vwap: '#2962ff',
    rsi: '#7c3aed',
  },
};
