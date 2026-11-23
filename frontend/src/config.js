// Central configuration for API and WebSocket endpoints
// In development on localhost or local network, it defaults to port 8000 on the same host
// In production, it connects to your live Hugging Face backend: https://jns-qwerty567-stockgpt-api.hf.space

const hostname = typeof window !== 'undefined' ? window.location.hostname : 'localhost';

const isLocal =
  hostname === 'localhost' ||
  hostname === '127.0.0.1' ||
  hostname === '[::1]' ||
  hostname.endsWith('.local') ||
  /^192\.168\.\d+\.\d+$/.test(hostname) ||
  /^10\.\d+\.\d+\.\d+$/.test(hostname) ||
  /^172\.(1[6-9]|2\d|3[01])\.\d+\.\d+$/.test(hostname);

const envApiUrl = import.meta.env.VITE_API_URL;
// If an old stale Render URL is still set in Vercel environment variables, ignore it
const effectiveEnvUrl = envApiUrl && !envApiUrl.includes('onrender.com') ? envApiUrl : null;

export const API_BASE_URL = effectiveEnvUrl 
  ? effectiveEnvUrl.replace(/\/+$/, '') 
  : isLocal 
    ? (hostname === 'localhost' || hostname === '127.0.0.1' || hostname === '[::1]')
      ? 'http://127.0.0.1:8000'
      : `http://${hostname}:8000` 
    : 'https://jns-qwerty567-stockgpt-api.hf.space';

export const WS_BASE_URL = API_BASE_URL.startsWith('https://')
  ? API_BASE_URL.replace(/^https:\/\//, 'wss://')
  : API_BASE_URL.startsWith('http://')
  ? API_BASE_URL.replace(/^http:\/\//, 'ws://')
  : `ws://${hostname}:8000`;

