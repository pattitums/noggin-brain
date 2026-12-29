// Plain words for what the backend sends: error messages, months and times.
import { prefs } from "./api.js";

const locale = () => prefs.locale || undefined;

// "2026-11" -> "November" (this year) or "November 2025".
export function monthName(ym) {
  const m = /^(\d{4})-(\d{2})$/.exec(ym || "");
  if (!m) return ym || "";
  const d = new Date(Number(m[1]), Number(m[2]) - 1, 1);
  const sameYear = d.getFullYear() === new Date().getFullYear();
  return d.toLocaleDateString(locale(), sameYear ? { month: "long" } : { month: "long", year: "numeric" });
}

// "2026-12-12 04:19" or an ISO time -> "Today 4:19 PM", "Yesterday 9:02 AM", "Mon, Dec 7" or "Dec 7, 2025".
// A time without a zone is read as the owner's local time, which is how the backend writes it.
export function when(value) {
  if (!value) return "";
  const d = new Date(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}/.test(value) ? value.replace(" ", "T") : value);
  if (Number.isNaN(d.getTime())) return value;
  const now = new Date();
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const days = Math.round((day(now) - day(d)) / 86400000);
  const time = d.toLocaleTimeString(locale(), { hour: "numeric", minute: "2-digit" });
  if (days === 0) return `Today ${time}`;
  if (days === 1) return `Yesterday ${time}`;
  if (days > 1 && days < 7) return d.toLocaleDateString(locale(), { weekday: "short", month: "short", day: "numeric" });
  return d.toLocaleDateString(locale(), d.getFullYear() === now.getFullYear()
    ? { month: "short", day: "numeric" } : { month: "short", day: "numeric", year: "numeric" });
}

// Turns what an HTTP error or a Python exception says into a sentence a person can act on.
// The original text stays on the error as `detail` for anyone who wants it.
export function plainError(message, status) {
  const raw = String(message || "").trim();
  if (status === 401) return "Your sign-in was refused. Enter your password again in the sidebar (or the More menu on a phone).";
  if (status === 413) return "That file is too big to send.";
  if (status === 429) return "Too many requests at once. Wait a minute and try again.";
  if (/failed to fetch|networkerror|load failed/i.test(raw)) return "Can't reach Noggin right now. Check that it's running and that you're online.";
  if (/^HTTP 5\d\d$/.test(raw) || /internal server error/i.test(raw)) return "Noggin hit a problem it didn't expect. Try again; if it keeps happening, the backend log says why.";
  if (/^HTTP 404$/.test(raw) || raw === "Not Found") return "That isn't there any more. It may have been moved or deleted.";
  // The AI service refused or had no key: say where to add one, not what the SDK said.
  if (/could not resolve authentication method|invalid x-api-key|authentication_error|api[_ ]key.*(missing|not set|required)/i.test(raw))
    return "The brain has no working AI key yet. Add one in Settings (the brain section), or open the setup guide from there.";
  // "ValueError: could not load …" -> "Could not load …". Tracebacks and class names mean nothing to most people.
  const py = /^(?:[\w.]+\.)?[A-Z]\w*(?:Error|Exception): ?(.*)$/s.exec(raw);
  if (py) return sentence(py[1] || "Something went wrong.");
  return raw;
}

function sentence(s) {
  const t = s.trim().replace(/\.+$/, "");
  return t ? `${t[0].toUpperCase()}${t.slice(1)}.` : "Something went wrong.";
}

// Markdown as one plain line, for previews such as a notification: no **, #, list marks or link syntax.
export function plainText(md) {
  return String(md || "")
    .replace(/\[\[([^\]|]+)(?:\|([^\]]+))?\]\]/g, (_, a, b) => b || a)
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/^\s{0,3}(?:#{1,6}\s+|>\s?|[-*+]\s+(?:\[[ xX]\]\s+)?|\d+[.)]\s+)/gm, "")
    .replace(/(\*\*|__|~~|`)(.+?)\1/g, "$2")
    .replace(/(^|[^\w*])[*_]([^*_\n]+)[*_](?=$|[^\w*])/g, "$1$2")
    .replace(/\s*\n+\s*/g, " · ")
    .trim();
}
