// Date helpers for the calendar views. Everything is in the browser's local time.
import { prefs } from "../../core/api.js";

export const DAY = 86400000;

export const startOfDay = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
export const addDays = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
export const sameDay = (a, b) => a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
const p2 = (n) => String(n).padStart(2, "0");
export const dayKey = (d) => `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())}`;
export const fromKey = (k) => new Date(k + "T00:00");
// Value for <input type="datetime-local">.
export const localInput = (d) => `${dayKey(d)}T${p2(d.getHours())}:${p2(d.getMinutes())}`;

// First day of the week from the owner's locale (Sunday in en-US and en-PH, Monday in most of Europe).
export function weekStartsOn() {
  try {
    const loc = new Intl.Locale(prefs.locale || navigator.language);
    const info = loc.getWeekInfo?.() || loc.weekInfo;
    if (info?.firstDay) return info.firstDay % 7; // Intl: 1 = Monday … 7 = Sunday
  } catch { /* older browsers */ }
  return 0;
}

export const startOfWeek = (d) => addDays(startOfDay(d), -((d.getDay() - weekStartsOn() + 7) % 7));

// The days a view shows: a 6-week month grid, a week, or one day.
export function viewRange(view, anchor) {
  if (view === "month") {
    const first = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
    const start = startOfWeek(first);
    return { start, days: 42 };
  }
  if (view === "week") return { start: startOfWeek(anchor), days: 7 };
  return { start: startOfDay(anchor), days: 1 };
}

export function shift(view, anchor, dir) {
  if (view === "month") return new Date(anchor.getFullYear(), anchor.getMonth() + dir, 1);
  return addDays(anchor, dir * (view === "week" ? 7 : 1));
}

export function rangeTitle(view, anchor, short = false) {
  if (view === "month") return anchor.toLocaleDateString(undefined, { month: short ? "short" : "long", year: "numeric" });
  if (view === "week") {
    const s = startOfWeek(anchor), e = addDays(s, 6);
    const sameMonth = s.getMonth() === e.getMonth();
    return `${s.toLocaleDateString(undefined, { month: "short", day: "numeric" })} – ${e.toLocaleDateString(undefined, sameMonth ? { day: "numeric" } : { month: "short", day: "numeric" })}${short ? "" : `, ${e.getFullYear()}`}`;
  }
  return anchor.toLocaleDateString(undefined, short ? { weekday: "short", month: "short", day: "numeric" } : { weekday: "long", month: "long", day: "numeric" });
}

// Adds Date fields to an event: s, e (end, exclusive) and allDay. All-day ends from Google and iCal are exclusive dates.
export function normalize(ev) {
  const allDay = !ev.start || ev.start.length === 10;
  const s = allDay ? fromKey(ev.start) : new Date(ev.start);
  let e = ev.end ? (ev.end.length === 10 ? fromKey(ev.end) : new Date(ev.end)) : null;
  if (!e || e <= s) e = allDay ? addDays(s, 1) : new Date(s.getTime() + 3600000);
  return { ...ev, s, e, allDay };
}

// Day keys an event covers, e.g. a 3-day trip shows on each of its days.
export function daysOf(ev) {
  const out = [];
  for (let d = startOfDay(ev.s); d < ev.e && out.length < 62; d = addDays(d, 1)) out.push(dayKey(d));
  return out.length ? out : [dayKey(ev.s)];
}

export function byDayMap(events) {
  const m = new Map();
  for (const ev of events) for (const k of daysOf(ev)) {
    if (!m.has(k)) m.set(k, []);
    m.get(k).push(ev);
  }
  for (const list of m.values()) list.sort(compare);
  return m;
}

// All-day first, then by start time.
export const compare = (a, b) => (b.allDay - a.allDay) || (a.s - b.s) || String(a.title).localeCompare(String(b.title));

export const timeLabel = (d) => d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });

export function whenLabel(ev) {
  const day = (d) => d.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
  if (ev.allDay) {
    const last = addDays(ev.e, -1);
    return sameDay(ev.s, last) ? `${day(ev.s)} · all day` : `${day(ev.s)} – ${day(last)} · all day`;
  }
  return sameDay(ev.s, ev.e) || ev.e - startOfDay(ev.e) === 0 && ev.e - ev.s <= DAY
    ? `${day(ev.s)} · ${timeLabel(ev.s)} – ${timeLabel(ev.e)}`
    : `${day(ev.s)} ${timeLabel(ev.s)} – ${day(ev.e)} ${timeLabel(ev.e)}`;
}

export function dayLabel(d) {
  const diff = Math.round((startOfDay(d) - startOfDay(new Date())) / DAY);
  const date = d.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
  return diff === 0 ? `Today · ${date}` : diff === 1 ? `Tomorrow · ${date}` : diff === -1 ? `Yesterday · ${date}` : date;
}
