// Central configuration for API and WebSocket endpoints
// In development on localhost, it defaults to http://127.0.0.1:8000
// In production, it connects to your live Render backend: https://stockgpt-wd1p.onrender.com

const isLocalhost = 
  typeof window !== 'undefined' && 
  (window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1');

const envApiUrl = import.meta.env.VITE_API_URL;

export const API_BASE_URL = envApiUrl 
  ? envApiUrl.replace(/\/+$/, '') 
  : isLocalhost 
    ? 'http://127.0.0.1:8000' 
    : 'https://stockgpt-wd1p.onrender.com';

export const WS_BASE_URL = API_BASE_URL.startsWith('https://')
  ? API_BASE_URL.replace(/^https:\/\//, 'wss://')
  : API_BASE_URL.startsWith('http://')
  ? API_BASE_URL.replace(/^http:\/\//, 'ws://')
  : 'ws://127.0.0.1:8000';

