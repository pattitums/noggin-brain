import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api } from "../../core/api.js";
import useMedia from "../../core/useMedia.js";
import useSwipe from "../../core/useSwipe.js";
import { addDays, byDayMap, compare, dayKey, dayLabel, normalize, rangeTitle, sameDay, shift, startOfDay, timeLabel, viewRange } from "./dates.js";
import CalendarsSheet from "./CalendarsSheet.jsx";
import { EventDetail, EventForm } from "./EventSheets.jsx";
import MonthView from "./MonthView.jsx";
import TimeGrid from "./TimeGrid.jsx";
import ActionLink from "../../core/ActionLink.jsx";
import Spinner from "../../core/Spinner.jsx";

const VIEWS = [["month", "Month"], ["week", "Week"], ["day", "Day"], ["list", "List"]];
const VIEW_KEY = "kms.calendar.view";
const BIG_KEY = "kms.calendar.fullscreen";

const TASK_COLOR = "#7c4ddb";

// A task with a date (from the Tasks plugin) as a calendar entry: all day, or 30 minutes at its time.
function taskEvent(t) {
  const timed = t.due.length > 10;
  const end = timed ? new Date(new Date(t.due).getTime() + 30 * 60000) : null;
  return { id: t.id, title: `☐ ${t.content}`, start: timed ? t.due : t.due.slice(0, 10),
    end: end ? end.toISOString() : null, calendar: "tasks", color: TASK_COLOR, task: t };
}

// What a task and its calendar copy have in common: the day and the title, without the ☐.
function sameTaskKey(e) {
  return `${dayKey(e.s)}|${String(e.title || "").replace(/^☐\s*/, "").trim().toLowerCase()}`;
}

export default function CalendarPanel({ version, onChange, onOpen }) {
  const phone = useMedia("(max-width: 760px)");
  const [view, setViewState] = useState(() => { try { return localStorage.getItem(VIEW_KEY) || "month"; } catch { return "month"; } });
  const [anchor, setAnchor] = useState(() => startOfDay(new Date()));
  const [selected, setSelected] = useState(() => startOfDay(new Date()));
  const [listDays, setListDays] = useState(7);
  const [events, setEvents] = useState([]);
  const [subs, setSubs] = useState({ events: [], errors: [] });
  const [tasks, setTasks] = useState(null); // null: the Tasks plugin is off
  const [feeds, setFeeds] = useState([]);
  const [cals, setCals] = useState([]);
  const [hidden, setHidden] = useState(new Set());
  const [error, setError] = useState("");
  const [problems, setProblems] = useState([]); // calendars that couldn't be read, e.g. Google
  const [managing, setManaging] = useState(false);
  const [loading, setLoading] = useState(false);
  const [detail, setDetail] = useState(null);
  const [adding, setAdding] = useState(null); // { start: Date, allDay }

  // Full screen covers the sidebar, brain and phone bars, like a calendar app. Remembered in this browser.
  const [big, setBigState] = useState(() => { try { return localStorage.getItem(BIG_KEY) === "1"; } catch { return false; } });
  const setBig = (v) => { setBigState(v); try { localStorage.setItem(BIG_KEY, v ? "1" : "0"); } catch { /* private mode */ } };
  // Month, week and day fill the window down to its bottom edge; the phone month stays short so the day's list shows.
  const fill = view === "week" || view === "day" || (view === "month" && !phone);
  const box = useRef(null);
  useFillHeight(box, fill && !big, phone);
  useEffect(() => {
    if (!big) return undefined;
    const key = (e) => { if (e.key === "Escape" && !document.querySelector(".sheet-backdrop")) setBig(false); };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [big]);

  const setView = (v) => { setViewState(v); try { localStorage.setItem(VIEW_KEY, v); } catch { /* private mode */ } };

  const range = view === "list" ? { start: startOfDay(new Date()), days: listDays } : viewRange(view, anchor);
  const rangeKey = `${dayKey(range.start)}+${range.days}`;
  // On a phone the Today button only shows when today is off screen, to leave room for the title.
  const now0 = startOfDay(new Date());
  const showsToday = view === "month" ? anchor.getMonth() === now0.getMonth() && anchor.getFullYear() === now0.getFullYear()
    : now0 >= range.start && now0 < addDays(range.start, range.days);

  useEffect(() => {
    let live = true;
    const params = { start: range.start.toISOString(), days: range.days };
    setLoading(true);
    Promise.all([
      api("/api/calendar/events", { params }).then((r) => { if (live) { setEvents(r.events); setProblems(r.errors); setError(""); } })
        .catch((e) => { if (live) { setEvents([]); setProblems([]); setError(e.message); } }),
      // Subscribed iCal calendars (the "feeds" plugin), if it's enabled. Read-only.
      api("/api/feeds/events", { params }).then((s) => live && setSubs(s))
        .catch(() => live && setSubs({ events: [], errors: [] })),
      // Tasks with a date (the "tasks" plugin), if it's enabled. A click opens the task in the Tasks tab.
      api("/api/tasks/range", { params: { start: dayKey(range.start), days: range.days } })
        .then((t) => live && setTasks(t)).catch(() => live && setTasks(null)),
    ]).finally(() => live && setLoading(false));
    return () => { live = false; };
  }, [rangeKey, version]);

  useEffect(() => {
    api("/api/feeds/feeds").then(setFeeds).catch(() => setFeeds([]));
    api("/api/calendar/calendars").then(setCals).catch(() => setCals([]));
  }, [version]);

  // A link such as a reminder's opens its event: ?event=<id>.
  useEffect(() => {
    const url = new URL(window.location.href);
    const id = url.searchParams.get("event");
    if (!id) return;
    url.searchParams.delete("event");
    window.history.replaceState(window.history.state, "", url);
    api(`/api/calendar/events/${encodeURIComponent(id)}`).then((e) => {
      const ev = { ...normalize(e), label: e.calendar_name, uid: e.id };
      setAnchor(startOfDay(ev.s)); setSelected(startOfDay(ev.s)); setDetail(ev);
    }).catch(() => {}); // deleted since
  }, []);

  // One chip per calendar: Noggin's own, each Google calendar (named in GOOGLE_CALENDAR_IDS or by Google), then subscriptions.
  const chips = [
    ...cals.map((c) => ({ key: `c:${c.id}`, name: c.name, color: c.color, title: c.source === "google" ? "Google Calendar" : "Kept in Noggin" })),
    ...feeds.map((f) => ({ key: `f:${f.name}`, name: f.name, color: f.color, sub: true,
      title: `Subscribed calendar, read-only${f.error ? ` · ${f.error}` : ""}` })),
    ...(tasks ? [{ key: "t:tasks", name: "Tasks", color: TASK_COLOR, title: "Tasks with a date" }] : []),
  ];
  const toggle = (k) => setHidden((h) => { const n = new Set(h); n.has(k) ? n.delete(k) : n.add(k); return n; });

  const all = useMemo(() => [
    ...events.map((e) => ({ ...e, key: `c:${e.calendar}`, label: e.calendar_name || "Google" })),
    ...(subs.events || []).map((e) => ({ ...e, source: "subscription", key: `f:${e.calendar}`, label: e.calendar })),
    ...(tasks || []).filter((t) => t.due).map((t) => ({ ...taskEvent(t), source: "task", key: "t:tasks", label: "Tasks" })),
  ].map((e, i) => ({ ...normalize(e), uid: `${e.source}:${e.calendar}:${e.id}:${e.start}:${i}` })), [events, subs, tasks]);

  // A task opens in the Tasks tab (it reads ?task=<id>); events open here.
  const openEntry = (ev) => {
    if (ev.source !== "task") { setDetail(ev); return; }
    const url = new URL(window.location.href);
    url.searchParams.set("task", ev.id);
    window.history.replaceState(window.history.state, "", url);
    if (onOpen) onOpen("tasks");
  };
  // A task that also comes in as an event (Todoist or another app copying tasks into a calendar)
  // shows once, as the task, while the Tasks layer is on. Same day and same title, ignoring case.
  const taskKeys = new Set(hidden.has("t:tasks") ? [] : all.filter((e) => e.source === "task").map(sameTaskKey));
  const shown = all.filter((e) => !hidden.has(e.key) && (e.source === "task" || !taskKeys.has(sameTaskKey(e)))).sort(compare);
  const byDay = useMemo(() => byDayMap(shown), [shown]);

  const go = (dir) => {
    const a = shift(view, anchor, dir);
    setAnchor(a);
    if (view === "month") setSelected(sameDay(new Date(a.getFullYear(), a.getMonth(), 1), new Date(new Date().getFullYear(), new Date().getMonth(), 1)) ? startOfDay(new Date()) : a);
    else setSelected(a);
  };
  const swipe = useSwipe(go); // a sideways swipe on the month, week or day moves to the next or previous one
  const today = () => { const t = startOfDay(new Date()); setAnchor(t); setSelected(t); };
  const pickDay = (d) => { setAnchor(d); setSelected(d); setView("day"); };
  const addAt = (start, allDay = false) => setAdding({ start, allDay });
  const addOnDay = (d) => {
    const s = new Date(d); s.setHours(sameDay(d, new Date()) ? new Date().getHours() + 1 : 9, 0, 0, 0);
    addAt(s);
  };

  const tabs = (
    <div className="segmented cal-views" role="tablist" aria-label="Calendar view">
      {VIEWS.map(([id, label]) => (
        <button key={id} type="button" role="tab" aria-selected={view === id} className={view === id ? "on" : ""}
          onClick={() => setView(id)}>{label}</button>
      ))}
    </div>
  );

  return (
    <div ref={box} className={`cal ${fill ? "fill" : ""} ${big ? "big" : ""}`}>
      <div className="cal-toolbar">
        {view !== "list" ? (
          <div className="cal-nav">
            <button type="button" className="ghost icon-btn" onClick={() => go(-1)} aria-label="Previous">‹</button>
            <button type="button" className="ghost icon-btn" onClick={() => go(1)} aria-label="Next">›</button>
            <h2>{rangeTitle(view, anchor, phone)}</h2>
            {loading && <span className="loading muted small-text" role="status"><Spinner />Loading…</span>}
          </div>
        ) : (
          <div className="cal-nav">
            <h2>Upcoming</h2>
            <select value={listDays} onChange={(e) => setListDays(+e.target.value)} style={{ width: "auto" }}>
              <option value={1}>Today</option><option value={7}>7 days</option><option value={30}>30 days</option>
            </select>
          </div>
        )}
        {!phone && tabs}
        <div className="cal-actions">
          {view !== "list" && !(phone && showsToday) && <button type="button" className="ghost" onClick={today}>Today</button>}
          <button type="button" onClick={() => addOnDay(view === "list" ? new Date() : selected)} aria-label="New event">{phone ? "+" : "+ New"}</button>
          <button type="button" className="ghost icon-btn cal-big" onClick={() => setBig(!big)}
            aria-label={big ? "Exit full screen" : "Full screen"} title={big ? "Exit full screen (Esc)" : "Full screen"}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d={big ? "M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5" : "M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"} />
            </svg>
          </button>
        </div>
      </div>

      {phone && tabs}

      {chips.length > 0 && (
        <div className="legend">
          {chips.map((c) => (
            <button key={c.key} type="button" className={`cal-chip ${hidden.has(c.key) ? "off" : ""}`} title={c.title}
              aria-pressed={!hidden.has(c.key)} onClick={() => toggle(c.key)}>
              <i style={c.color ? { background: c.color } : undefined} />{c.name}{c.sub && " 🔗"}
            </button>
          ))}
          <button type="button" className="cal-chip cal-manage" onClick={() => setManaging(true)}>Edit calendars</button>
        </div>
      )}
      {error && <p className="error">{error}</p>}
      {problems.map((p) => <p key={p.calendar} className="error">{p.calendar}: {p.error}{p.action && <> <ActionLink action={p.action} /></>}</p>)}
      {(subs.errors || []).map((e) => <p key={e.calendar} className="error">{e.calendar}: {e.error}</p>)}

      {view === "month" && (
        <div className="cal-month">
          <div className="cal-swipe" {...swipe}><MonthView start={range.start} anchor={anchor} selected={selected} byDay={byDay}
            onSelect={setSelected} onOpen={openEntry} onAdd={addOnDay} onMore={pickDay} fit={!phone} /></div>
          <DayAgenda day={selected} events={byDay.get(dayKey(selected)) || []} onOpen={openEntry}
            onAdd={() => addOnDay(selected)} onPick={() => pickDay(selected)} />
        </div>
      )}

      {view === "week" && <div className="cal-swipe" {...swipe}><TimeGrid days={Array.from({ length: 7 }, (_, i) => addDays(range.start, i))} byDay={byDay}
        onOpen={openEntry} onAdd={addAt} onPickDay={pickDay} maxAllDay={phone ? 2 : 3} compact={phone} hour={phone ? 48 : 60} /></div>}

      {view === "day" && <div className="cal-swipe" {...swipe}><TimeGrid days={[range.start]} byDay={byDay} onOpen={openEntry} onAdd={addAt} hour={phone ? 56 : 64} /></div>}

      {view === "list" && (
        <>
          {[...byDay.keys()].sort().filter((k) => k >= dayKey(range.start)).map((k) => (
            <DayAgenda key={k} day={new Date(k + "T00:00")} events={byDay.get(k)} onOpen={openEntry} compact />
          ))}
          {shown.length === 0 && !error && !loading && <p className="muted">Nothing scheduled.</p>}
        </>
      )}

      {detail && <EventDetail key={detail.uid} ev={detail} cals={cals} onClose={() => setDetail(null)} onChanged={onChange} />}
      {adding && <EventForm start={adding.start} allDay={adding.allDay} cals={cals}
        onClose={() => setAdding(null)} onSaved={onChange} />}
      {managing && <CalendarsSheet cals={cals.filter((c) => c.source !== "google")} onClose={() => setManaging(false)} onChanged={onChange} />}
    </div>
  );
}

// Sets the calendar's height so it reaches the bottom of the window (above the phone's bottom bar),
// wherever it starts on the page. Off, the calendar is as tall as its content.
function useFillHeight(ref, on, phone) {
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    if (!on) { el.style.removeProperty("--cal-h"); return undefined; }
    const fit = () => {
      const top = el.getBoundingClientRect().top + window.scrollY;
      const pad = parseFloat(getComputedStyle(el.parentElement).paddingBottom) || 0;
      const bar = phone ? document.querySelector(".bottom-nav")?.offsetHeight || 0 : 0;
      const below = pad + bar + (phone ? 8 : 24);
      el.style.setProperty("--cal-h", `${Math.max(phone ? 360 : 480, window.innerHeight - top - below)}px`);
    };
    fit();
    // Things above the calendar (a capture bar, an offline notice) can change its top.
    const ro = new ResizeObserver(fit);
    ro.observe(document.body);
    window.addEventListener("resize", fit);
    return () => { ro.disconnect(); window.removeEventListener("resize", fit); };
  }, [ref, on, phone]);
}

// One day's events as a list. Used under the month grid, for the week on a phone, and for List.
function DayAgenda({ day, events, onOpen, onAdd, onPick, compact }) {
  return (
    <div className={`cal-day ${compact ? "compact" : "agenda"}`}>
      <div className="cal-day-head">
        <h4>{onPick ? <button type="button" className="link" onClick={onPick}>{dayLabel(day)}</button> : dayLabel(day)}</h4>
        {onAdd && <button type="button" className="ghost small" onClick={onAdd}>+ Add</button>}
      </div>
      <ul className="list">
        {events.map((e) => (
          <li key={e.uid} className="cal-event" style={e.color ? { borderLeftColor: e.color } : undefined}>
            <span className="when">{e.allDay || e.e - e.s >= 86400000 ? "All day" : sameDay(e.s, day) ? timeLabel(e.s) : `until ${timeLabel(e.e)}`}</span>
            <button type="button" className="link cal-what" onClick={() => onOpen(e)}>
              {e.title}{e.location && <span className="muted"> · {e.location}</span>}
            </button>
            <span className="cal-tag" title={e.label} style={e.color ? { color: `color-mix(in srgb, ${e.color} 65%, var(--text))`, borderColor: e.color } : undefined}>{e.label}</span>
          </li>
        ))}
        {events.length === 0 && !compact && <li className="muted">Nothing scheduled.</li>}
      </ul>
    </div>
  );
}
