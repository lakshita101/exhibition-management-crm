import axios from 'axios';

const authTransport = axios.create();
let refreshPromise = null;

function authStorage() {
  if (localStorage.getItem('refresh_token') || localStorage.getItem('token')) return localStorage;
  if (sessionStorage.getItem('refresh_token') || sessionStorage.getItem('token')) return sessionStorage;
  return null;
}

function tokenExpiresSoon(token, bufferSeconds = 60) {
  try {
    const encoded = token.split('.')[1].replaceAll('-', '+').replaceAll('_', '/');
    const segment = encoded.padEnd(Math.ceil(encoded.length / 4) * 4, '=');
    const payload = JSON.parse(atob(segment));
    return !payload.exp || payload.exp * 1000 <= Date.now() + bufferSeconds * 1000;
  } catch {
    return true;
  }
}

export function clearAuthStorage() {
  for (const storage of [localStorage, sessionStorage]) {
    ['token', 'refresh_token', 'user', 'user_role'].forEach((key) => storage.removeItem(key));
  }
}

export async function refreshAccessToken() {
  if (refreshPromise) return refreshPromise;
  const storage = authStorage();
  const refreshToken = storage?.getItem('refresh_token');
  if (!storage || !refreshToken) throw new Error('No refresh session is available.');
  refreshPromise = authTransport.post('http://localhost:8000/auth/refresh', { refresh_token: refreshToken })
    .then(({ data }) => {
      storage.setItem('token', data.access_token);
      if (data.refresh_token) storage.setItem('refresh_token', data.refresh_token);
      return data.access_token;
    })
    .finally(() => { refreshPromise = null; });
  return refreshPromise;
}

export async function validAccessToken() {
  const storage = authStorage();
  const token = storage?.getItem('token');
  if (token && !tokenExpiresSoon(token)) return token;
  return refreshAccessToken();
}

function sessionExpired() {
  clearAuthStorage();
  window.dispatchEvent(new CustomEvent('crm:session-expired', { detail: 'Your session expired. Please sign in again.' }));
}

export function attachAuthInterceptors(client) {
  client.interceptors.request.use(async (config) => {
    const url = String(config.url || '');
    if (url.includes('/auth/login') || url.includes('/auth/refresh') || url.includes('/auth/logout')) return config;
    if (!authStorage()) return config;
    try {
      const token = await validAccessToken();
      config.headers = config.headers || {};
      config.headers.Authorization = `Bearer ${token}`;
    } catch {
      sessionExpired();
    }
    return config;
  });
  client.interceptors.response.use(
    (response) => response,
    async (error) => {
      const original = error.config || {};
      if (error.response?.status !== 401 || original.__crmRetried || String(original.url || '').includes('/auth/')) return Promise.reject(error);
      original.__crmRetried = true;
      try {
        const token = await refreshAccessToken();
        original.headers = original.headers || {};
        original.headers.Authorization = `Bearer ${token}`;
        return client(original);
      } catch {
        sessionExpired();
        return Promise.reject(error);
      }
    },
  );
  return client;
}

export async function revokeCurrentSession() {
  const refreshToken = authStorage()?.getItem('refresh_token');
  if (!refreshToken) return;
  try {
    await authTransport.post('http://localhost:8000/auth/logout', { refresh_token: refreshToken });
  } catch {
    // A local logout still succeeds if the backend is temporarily unavailable.
  }
}

export async function authenticatedFetch(input, init = {}) {
  const send = async (token) => fetch(input, {
    ...init,
    headers: { ...(init.headers || {}), Authorization: `Bearer ${token}` },
  });
  let token = await validAccessToken();
  let response = await send(token);
  if (response.status === 401) {
    try {
      token = await refreshAccessToken();
      response = await send(token);
    } catch (error) {
      sessionExpired();
      throw error;
    }
  }
  return response;
}

attachAuthInterceptors(axios);
