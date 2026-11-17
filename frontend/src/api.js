// Central API client: attaches the session token, parses JSON and surfaces readable errors.
import { API_BASE_URL } from './config';

const USER_KEY = 'stockgpt_user';
const GUEST_KEY = 'stockgpt_guest_user';

export function loadStoredUser() {
  for (const [store, key] of [[localStorage, USER_KEY], [sessionStorage, GUEST_KEY], [localStorage, GUEST_KEY]]) {
    try {
      const raw = store.getItem(key);
      if (raw) {
        const u = JSON.parse(raw);
        if (u && u.token) return u; // pre-token sessions are discarded → user logs in again once
      }
    } catch { /* ignore */ }
  }
  return null;
}

export function storeUser(user) {
  try {
    localStorage.removeItem(USER_KEY);
    localStorage.removeItem(GUEST_KEY);
    sessionStorage.removeItem(GUEST_KEY);
    if (!user) return;
    // Guests persist across tabs/reloads (server expires them after 48h idle); registered users for 30 days
    localStorage.setItem(user.is_guest ? GUEST_KEY : USER_KEY, JSON.stringify(user));
  } catch { /* storage blocked */ }
}

export function getToken() {
  return loadStoredUser()?.token || null;
}

export class ApiError extends Error {
  constructor(message, status, data) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

/**
 * apiFetch('/api/portfolio') → parsed JSON. Throws ApiError with the backend's `detail` message.
 * Fires a global 'stockgpt:unauthorized' event on 401 so the app can show the login modal.
 */
export async function apiFetch(path, { method = 'GET', body, headers = {}, signal, auth = true, timeoutMs = 60000 } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  if (signal) signal.addEventListener('abort', () => controller.abort(), { once: true });

  const finalHeaders = { ...headers };
  const token = auth ? getToken() : null;
  if (token) finalHeaders.Authorization = `Bearer ${token}`;
  const isForm = typeof FormData !== 'undefined' && body instanceof FormData;
  if (body !== undefined && !isForm) finalHeaders['Content-Type'] = 'application/json';

  let res;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers: finalHeaders,
      body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
      signal: controller.signal,
    });
  } catch (err) {
    clearTimeout(timer);
    if (err?.name === 'AbortError') throw new ApiError('The server took too long to respond.', 0);
    throw new ApiError("Can't reach the StockGPT server. Check your connection.", 0);
  }
  clearTimeout(timer);

  let data = null;
  try { data = await res.json(); } catch { /* empty / non-JSON */ }

  if (!res.ok) {
    if (res.status === 401 && auth && token) {
      window.dispatchEvent(new CustomEvent('stockgpt:unauthorized', { detail: data?.detail }));
    }
    const detail = Array.isArray(data?.detail)
      ? data.detail.map((d) => d.msg).join(', ')
      : data?.detail || `Request failed (HTTP ${res.status})`;
    throw new ApiError(detail, res.status, data);
  }
  return data;
}
