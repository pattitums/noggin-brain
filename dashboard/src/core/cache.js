// Offline mode for any GET: the last good answer of each request is kept in this browser
// (localStorage), and shown when the backend, the internet or the source is unreachable.
// Writes made while offline wait in an outbox and are sent when the connection is back.
import { MAIN_SPACE, api, getSpace } from "./api.js";

const PREFIX = "kms.cache:";
const OUTBOX = "kms.outbox";
const MAX_ENTRY_CHARS = 1_500_000; // skip caching one answer bigger than this
const MAX_TOTAL_CHARS = 4_000_000; // localStorage is usually about 5 MB per site

const read = (k) => { try { return JSON.parse(localStorage.getItem(k) || "null"); } catch { return null; } };
const keyFor = (path, params) => {
  const q = Object.entries(params || {}).filter(([, v]) => v != null).sort(([a], [b]) => a.localeCompare(b))
    .map(([k, v]) => `${k}=${v}`).join("&");
  // Each space keeps its own copies; the main space keeps the keys it always had.
  const space = getSpace() === MAIN_SPACE ? "" : `@${getSpace()}`;
  return PREFIX + space + path + (q ? "?" + q : "");
};

// Remove the oldest cached answers until `need` more characters fit under the total cap.
function makeRoom(need) {
  const entries = [];
  let total = 0;
  for (let i = 0; i < localStorage.length; i++) {
    const k = localStorage.key(i);
    if (!k?.startsWith(PREFIX)) continue;
    const v = localStorage.getItem(k) || "";
    total += v.length;
    entries.push({ k, size: v.length, at: read(k)?.savedAt || "" });
  }
  entries.sort((a, b) => a.at.localeCompare(b.at));
  while (total + need > MAX_TOTAL_CHARS && entries.length) {
    const e = entries.shift();
    localStorage.removeItem(e.k);
    total -= e.size;
  }
}

function save(key, data) {
  try {
    const text = JSON.stringify({ savedAt: new Date().toISOString(), data });
    if (text.length > MAX_ENTRY_CHARS) return;
    localStorage.removeItem(key);
    makeRoom(text.length);
    localStorage.setItem(key, text);
  } catch { /* storage full or blocked: carry on without a copy */ }
}

/**
 * GET with an offline copy. Resolves to `{ data, offline, savedAt, error }`:
 * `offline` is false for a fresh answer; when the request fails and a copy exists, it is true and
 * `savedAt` says when the copy was made. With no copy, the request's error is thrown as usual.
 */
export async function cachedGet(path, params, keyParams = params) {
  const key = keyFor(path, keyParams); // keyParams: the params that pick the copy (leave out ones like fresh=true)
  try {
    const data = await api(path, { params });
    save(key, data);
    return { data, offline: false };
  } catch (err) {
    const copy = read(key);
    if (!copy) throw err;
    return { data: copy.data, offline: true, savedAt: copy.savedAt, error: err.message };
  }
}

/** The copy this browser kept of a GET, `{ data, savedAt }`, or null. Shown while the fresh answer loads. */
export function peek(path, params) {
  return read(keyFor(path, params));
}

// --- Outbox: writes made while offline ---

// A fetch that never reached the backend (no network, Tailscale off, backend down behind nginx,
// Cloudflare Tunnel down (530) or its sign-in expired).
const unreachable = (err) => err instanceof TypeError || /^HTTP 5(0[234]|30)$/.test(err.detail || err.message);

const listeners = new Set();
const notify = () => listeners.forEach((f) => f(pending()));

export function pending() {
  return read(OUTBOX) || [];
}

export function onOutbox(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/**
 * POST/PATCH that waits in the outbox when the backend can't be reached.
 * Resolves to `{ data, queued, id }` (`id`: the outbox item, to take it back with dropOutboxItem). `label` is what the owner sees in the outbox ("Expense: Lunch 350").
 * Errors from the backend itself (bad input, the source refused it) are thrown, not queued.
 */
export async function sendOrQueue(path, { method = "POST", body, params } = {}, label = path) {
  try {
    return { data: await api(path, { method, body, params }), queued: false };
  } catch (err) {
    if (!unreachable(err)) throw err;
    const item = { id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`, path, method, body, params, label, space: getSpace(),
      queuedAt: new Date().toISOString() };
    try { localStorage.setItem(OUTBOX, JSON.stringify([...pending(), item])); } catch { throw err; }
    notify();
    return { data: null, queued: true, id: item.id };
  }
}

let flushing = false;

/** Send what waits in the outbox, oldest first. Stops at the first item that still can't get through. */
export async function flushOutbox() {
  if (flushing) return 0;
  flushing = true;
  let sent = 0;
  try {
    for (const item of pending()) {
      try {
        await api(item.path, { method: item.method, body: item.body, params: item.params, space: item.space });
      } catch (err) {
        if (unreachable(err)) break;
        // The backend answered but refused it: keep it out of the way, with the reason.
        const failed = read(OUTBOX + ".failed") || [];
        try { localStorage.setItem(OUTBOX + ".failed", JSON.stringify([...failed, { ...item, error: err.message }].slice(-20))); } catch { /* full */ }
      }
      localStorage.setItem(OUTBOX, JSON.stringify(pending().filter((i) => i.id !== item.id)));
      sent++;
      notify();
    }
  } finally {
    flushing = false;
  }
  return sent;
}

export function failedOutbox() {
  return read(OUTBOX + ".failed") || [];
}

export function dropOutboxItem(id) {
  localStorage.setItem(OUTBOX, JSON.stringify(pending().filter((i) => i.id !== id)));
  localStorage.setItem(OUTBOX + ".failed", JSON.stringify(failedOutbox().filter((i) => i.id !== id)));
  notify();
}

/** Writes waiting in the outbox for the space in view whose path starts with `prefix`, oldest first. */
export function waitingFor(prefix) {
  return pending().filter((i) => (i.space || MAIN_SPACE) === getSpace() && i.path.startsWith(prefix));
}

/**
 * A list of rows with ids as it will be once the writes waiting for `base` are sent, so a change made
 * offline shows at once and stays shown when the saved copy is read again:
 * - DELETE `base/<id>`, or POST `base/<id>/<action>` for an action in `removes` (such as "close"), leaves the row out;
 * - PATCH `base/<id>` lays the changed fields over the row (or `apply(row, body)` does);
 * - POST `base` adds `{ ...body, id: "queued:<outbox id>", queued: true }` when `adds(body)` says it belongs here.
 */
export function withWaiting(list, base, { removes = [], adds = () => true, apply = (row, body) => ({ ...row, ...body }) } = {}) {
  if (!Array.isArray(list)) return list;
  const gone = new Set();
  const changes = new Map();
  const added = [];
  for (const i of waitingFor(base)) {
    const rest = i.path.slice(base.length);
    const [, id, action] = rest.split("/").map(decodeURIComponent);
    if (!rest) { if (i.method === "POST" && adds(i.body || {})) added.push({ ...i.body, id: `queued:${i.id}`, queued: true }); }
    else if (!rest.startsWith("/")) continue;
    else if ((i.method === "DELETE" && !action) || (i.method === "POST" && removes.includes(action))) gone.add(id);
    else if (i.method === "PATCH" && !action) changes.set(id, { ...changes.get(id), ...i.body });
  }
  if (!gone.size && !changes.size && !added.length) return list;
  return [...list.filter((r) => !gone.has(String(r.id))).map((r) => (changes.has(String(r.id)) ? { ...apply(r, changes.get(String(r.id))), queued: true } : r)), ...added];
}

/** True for a row `withWaiting` added that only exists in the outbox so far; `queuedId(row)` is its outbox id. */
export const queuedId = (row) => (typeof row?.id === "string" && row.id.startsWith("queued:") ? row.id.slice(7) : null);

export const ago = (iso) => new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
