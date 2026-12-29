// Thin client for the Noggin backend. The API token (if the backend sets API_TOKEN)
// is kept in this browser only.
import { plainError } from "./format.js";

const TOKEN_KEY = "kms.apiToken";

export function getToken() {
  try { return localStorage.getItem(TOKEN_KEY) || ""; } catch { return ""; }
}
export function setToken(t) {
  try { localStorage.setItem(TOKEN_KEY, t); } catch { /* ignore */ }
}

// Which space (Personal, Work...) this browser is looking at. Every request says so in a header,
// so the backend answers from that space's sources, memory and documents. See core/spaces.py.
const SPACE_KEY = "kms.space";
export const MAIN_SPACE = "personal";

export function getSpace() {
  try { return localStorage.getItem(SPACE_KEY) || MAIN_SPACE; } catch { return MAIN_SPACE; }
}
export function setSpace(id) {
  try { localStorage.setItem(SPACE_KEY, id); } catch { /* ignore */ }
}
// A link the browser opens itself (a sign-in, a download) can't send the header: it carries ?space= instead.
export function spaceUrl(href) {
  if (!href || getSpace() === MAIN_SPACE) return href;
  const url = new URL(href, window.location.origin);
  if (url.origin !== window.location.origin) return href;
  url.searchParams.set("space", getSpace());
  return url.pathname + url.search + url.hash;
}

// A plugin's sign-in link (/auth/<id>/...) is opened by the browser, so it can't send the token.
// Clicking one fetches a one-time ticket with a signed-in call and adds it (core/tickets.py).
export async function openSignIn(href) {
  const url = new URL(spaceUrl(href), window.location.origin);
  if (url.origin === window.location.origin && url.pathname.startsWith("/auth/") && getToken()) {
    const { ticket } = await api("/api/auth/ticket", { method: "POST" });
    url.searchParams.set("ticket", ticket);
  }
  window.location.assign(url.pathname + url.search + url.hash);
}

function baseHeaders(space) {
  const headers = { "Content-Type": "application/json", "X-KMS-Space": space || getSpace() };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  return headers;
}

// An Error with a message a person can read; `detail` keeps what the backend said.
function httpError(status, data) {
  let raw = data.error || data.detail || `HTTP ${status}`;
  if (Array.isArray(raw)) raw = `Check what you entered: ${raw.map((d) => d.msg).filter(Boolean).join("; ")}`;
  const err = new Error(plainError(String(raw), status));
  err.status = status;
  err.detail = String(raw);
  return err;
}

export async function api(path, { method = "GET", body, params, space } = {}) {
  const url = new URL(path, window.location.origin);
  Object.entries(params || {}).forEach(([k, v]) => v != null && url.searchParams.set(k, v));
  const headers = baseHeaders(space);
  const res = await fetch(url, { method, headers, body: body ? JSON.stringify(body) : undefined });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw httpError(res.status, data);
  return data;
}

// A file from the backend (e.g. a kept photo) as an object URL for <img src>, since an <img>
// can't send the token. Revoke it with URL.revokeObjectURL when done.
export async function blobUrl(path) {
  const res = await fetch(new URL(path, window.location.origin), { headers: baseHeaders() });
  if (!res.ok) throw httpError(res.status, await res.json().catch(() => ({})));
  return URL.createObjectURL(await res.blob());
}

// POSTs to a server-sent-events route and calls onEvent(event) for each `data:` event as it
// arrives. Resolves when the stream ends. An HTTP error throws like api() does.
export async function stream(path, body, onEvent) {
  const headers = { ...baseHeaders(), Accept: "text/event-stream" };
  const res = await fetch(new URL(path, window.location.origin), { method: "POST", headers, body: JSON.stringify(body) });
  if (!res.ok) {
    throw httpError(res.status, await res.json().catch(() => ({})));
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    let cut;
    while ((cut = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, cut);
      buf = buf.slice(cut + 2);
      const data = chunk.split("\n").filter((l) => l.startsWith("data:")).map((l) => l.slice(5).trimStart()).join("\n");
      if (data) onEvent(JSON.parse(data));
    }
  }
}

// POSTs a file (a voice clip) as the request body and returns the JSON answer, like api().
export async function upload(path, blob, params) {
  const url = new URL(path, window.location.origin);
  Object.entries(params || {}).forEach(([k, v]) => v != null && url.searchParams.set(k, v));
  const headers = { ...baseHeaders(), "Content-Type": blob.type || "application/octet-stream" };
  const res = await fetch(url, { method: "POST", headers, body: blob });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw httpError(res.status, data);
  return data;
}

// Behind Cloudflare Access, an expired sign-in turns every request into a redirect to the
// sign-in page, which fetch can't follow, so it looks like being offline. This tells them apart.
export async function signInExpired() {
  try {
    const res = await fetch(new URL("/health", window.location.origin), { redirect: "manual", cache: "no-store" });
    return res.type === "opaqueredirect";
  } catch {
    return false;
  }
}

// Owner preferences from /health (currency, locale). App.jsx fills this in on load.
// `voice`: how the mic listens (core/voice.py): "browser", "device" (on the device only) or "server" (VOICE_URL).
export const prefs = { currency_symbol: "$", locale: navigator.language || "en-US", owner: "", voice: "browser" };

export function money(n) {
  if (n == null || n === "") return "";
  const v = Number(n);
  // Whole amounts show no cents (₱320); any cents show both digits (₱4,549.50, not ₱4,549.5).
  const cents = Math.round(Math.abs(v) * 100) % 100 !== 0;
  return (v < 0 ? "-" : "") + prefs.currency_symbol + Math.abs(v).toLocaleString(prefs.locale, { minimumFractionDigits: cents ? 2 : 0, maximumFractionDigits: 2 });
}
