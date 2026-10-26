// Central configuration for API and WebSocket endpoints
// In development, it defaults to localhost:8000
// In production on Vercel, set VITE_API_URL to your backend URL (e.g. https://stockgpt-backend.onrender.com)

const envApiUrl = import.meta.env.VITE_API_URL;

export const API_BASE_URL = envApiUrl 
  ? envApiUrl.replace(/\/+$/, '') 
  : 'http://127.0.0.1:8000';

export const WS_BASE_URL = API_BASE_URL.startsWith('https://')
  ? API_BASE_URL.replace(/^https:\/\//, 'wss://')
  : API_BASE_URL.startsWith('http://')
  ? API_BASE_URL.replace(/^http:\/\//, 'ws://')
  : 'ws://127.0.0.1:8000';
