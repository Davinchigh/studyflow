// API client: workspace id, authenticated fetch, and moving a plan to another browser.
// Every browser gets its own private workspace on the server: a random id kept in this browser.
// Opening a link with ?workspace=<id> moves an unsaved workspace to another device; a workspace
// saved to an account only opens for that signed-in account.
import { authToken, forgetToken } from './auth.js';

export const API = import.meta.env.VITE_API_URL || 'http://localhost:8000/api';

const KEY = 'studyflow-workspace';
const VALID = /^[a-f0-9]{32}$/;

/** A random 32-character workspace id. */
function newId() {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return [...bytes].map((byte) => byte.toString(16).padStart(2, '0')).join('');
}

/** Read the workspace from a share link or this browser, creating one if needed. */
function resolveWorkspace() {
  const params = new URLSearchParams(window.location.search);
  const fromLink = (params.get('workspace') || '').toLowerCase();
  if (VALID.test(fromLink)) {
    try { localStorage.setItem(KEY, fromLink); } catch { /* storage blocked: still use it for this visit */ }
    params.delete('workspace');
    const query = params.toString();
    window.history.replaceState(null, '', `${window.location.pathname}${query ? `?${query}` : ''}${window.location.hash}`);
    return fromLink;
  }
  try {
    const saved = localStorage.getItem(KEY);
    if (VALID.test(saved || '')) return saved;
    const created = newId();
    localStorage.setItem(KEY, created);
    return created;
  } catch {
    return newId();
  }
}

export const WORKSPACE = resolveWorkspace();

/** A link that opens this unsaved workspace on another device. */
export function workspaceLink() {
  return `${window.location.origin}${window.location.pathname}?workspace=${WORKSPACE}`;
}

/** Point this browser at another workspace (an account's saved plan, or a fresh one) and reload. */
export function switchWorkspace(id = newId()) {
  try { localStorage.setItem(KEY, id); } catch { /* the reload makes a new one */ }
  // Drop any ?workspace= link. With no query, replacing the URL with itself plus a #section only scrolls
  // and doesn't reload, so reload() instead, or the app keeps showing the old plan.
  if (window.location.search) window.location.replace(`${window.location.pathname}${window.location.hash}`);
  else window.location.reload();
}

/** Attach the workspace id and optional sign-in token, then fetch. */
function send(url, options, token) {
  const headers = { ...(options.headers || {}), 'X-Workspace': WORKSPACE };
  if (token) headers.Authorization = `Bearer ${token}`;
  return fetch(url, { ...options, headers });
}

/** Fetch the API, retrying once with a fresh token after a 401. */
export async function apiFetch(url, options = {}) {
  const token = await authToken();
  const response = await send(url, options, token);
  // An expired sign-in token: fetch a fresh one once and retry.
  if (response.status === 401 && token) {
    forgetToken();
    const fresh = await authToken();
    if (fresh && fresh !== token) return send(url, options, fresh);
  }
  return response;
}
