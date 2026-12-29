import { useEffect, useRef, useState } from "react";
import Kind from "../../core/Kind.jsx";
import { api, getSpace } from "../../core/api.js";
import { cachedGet, dropOutboxItem, peek, queuedId, sendOrQueue, waitingFor, withWaiting } from "../../core/cache.js";
import Icon from "../../core/Icon.jsx";
import LinkField from "../../core/LinkField.jsx";
import Markdown from "../../core/Markdown.jsx";
import { useLeaving } from "../../core/motion.js";
import OfflineNote from "../../core/OfflineNote.jsx";
import RichMarkdown from "../../core/RichMarkdown.jsx";
import { Busy, Loading } from "../../core/Spinner.jsx";

// The Today view: agenda, tasks, the task Inbox, bills due and the Capacities daily note side by side, with the
// morning brief on top. Each section comes from another plugin and shows only when it's set up.
// Writes (complete a task, mark a bill paid, add to the daily note) call those plugins' APIs.
//
// Opening the tab shows the last answer at once (kept in memory, or this browser's offline copy) and
// checks for a newer one in the background. The backend reuses the sections for a few minutes
// (BRIEF_VIEW_CACHE_SECONDS); after a change anywhere in the dashboard, or with Refresh, they're fetched fresh.
// The brief itself is the one saved for the day: only "Rewrite" (or the 07:30 job) asks the brain again.

const VIEW = "/api/brief/view";
const kept = new Map(); // space -> { version, view }: the last answer, while the page stays open

const hm = (iso) => new Date(iso).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
const allDay = (e) => !e.start || e.start.length <= 10;

// "3:00 PM" for a time today, "Fri, Dec 12" for another day, nothing for an all-day task due today.
function dueText(t, day) {
  if (!t.due) return "";
  if (t.due.slice(0, 10) === day) return t.due.length > 10 ? hm(t.due) : "";
  const d = new Date(t.due.length > 10 ? t.due : t.due + "T00:00");
  return d.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
}

function eventTime(e, day) {
  if (allDay(e)) return "All day";
  const started = e.start.slice(0, 10) < day;
  const ends = e.end && e.end.length > 10 && e.end.slice(0, 10) === day;
  if (started) return ends ? `until ${hm(e.end)}` : "All day";
  return hm(e.start);
}

function eventState(e, now) {
  if (allDay(e) || !e.end || e.end.length <= 10) return "";
  if (new Date(e.end) <= now) return "past";
  if (new Date(e.start) <= now) return "now";
  return "";
}

function Section({ title, tab, children, error, onOpen }) {
  // Switches tabs in place; without onOpen (or in a new browser tab) the link loads the page as before.
  const go = (e) => { if (onOpen && !e.metaKey && !e.ctrlKey && !e.shiftKey) { e.preventDefault(); onOpen(tab); } };
  return (
    <section className="today-card card">
      <div className="row today-head">
        <h3>{title}</h3>
        {tab && <a className="small-text" href={`?tab=${tab}`} onClick={go}>Open</a>}
      </div>
      {error ? <p className="error small-text">{error}</p> : children}
    </section>
  );
}

function Agenda({ events, day, onOpen }) {
  const now = new Date();
  if (!events.length) return <p className="muted">Nothing on the calendar today.</p>;
  return (
    <ul className="list compact agenda">
      {events.map((e) => {
        const state = eventState(e, now);
        return (
          <li key={`${e.source}:${e.id}:${e.start}`} className={`cal-event ${state}`} style={{ borderLeftColor: e.color || undefined }}>
            <span className="when muted small-text">{state === "now" ? "Now" : eventTime(e, day)}</span>
            <span className="cal-what">
              {e.link ? <a href={e.link} target="_blank" rel="noreferrer">{e.title}</a>
                : e.source === "noggin" ? <button type="button" className="linklike" onClick={() => openItem("calendar", "event", e.id, onOpen)}>{e.title}</button> : e.title}
              {e.location && <span className="muted small-text"> · {e.location}</span>}
            </span>
            {e.source === "feed" && <span className="cal-tag" style={{ color: e.color, borderColor: e.color }}>{e.calendar}</span>}
          </li>
        );
      })}
    </ul>
  );
}

// "today", "tomorrow" or "Dec 20" for a deadline date (YYYY-MM-DD), relative to `day`.
function deadlineText(d, day) {
  if (d === day) return "today";
  const t = new Date(day + "T00:00"); t.setDate(t.getDate() + 1);
  const next = `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-${String(t.getDate()).padStart(2, "0")}`;
  if (d === next) return "tomorrow";
  return new Date(d + "T00:00").toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

// Opens one item in its own tab, which reads ?<key>=<id>: a task in Tasks, an event in Calendar.
function openItem(tab, key, id, onOpen) {
  const params = new URLSearchParams(window.location.search);
  params.set("tab", tab); params.set(key, id);
  window.history.replaceState(null, "", `${window.location.pathname}?${params}`);
  if (onOpen) onOpen(tab); else window.location.search = params.toString();
}
const openTask = (t, onOpen) => openItem("tasks", "task", t.id, onOpen);

// Tasks changed while Noggin can't be reached wait in this browser's outbox (core/cache.js), and the
// saved copy of the day is shown as it will be: ticked or deleted tasks left out, edits laid over,
// tasks added to the Inbox listed and marked as waiting.
const TASKS = "/api/tasks/tasks";
function waitingTasks(list, adds = () => false) {
  // Only plain fields are laid over: "when" is words the backend reads, so its old date stays until sent.
  const apply = (row, b) => ({ ...row, ...Object.fromEntries(["content", "priority", "project"].filter((k) => b[k]).map((k) => [k, b[k]])),
    ...("deadline" in b ? { deadline: b.deadline && b.deadline !== "none" ? b.deadline : null } : {}) });
  return withWaiting(list, TASKS, { removes: ["close"], adds, apply })
    .map((t) => (queuedId(t) ? { ...t, priority: t.priority || 4, due: null, deadline: t.deadline || null } : t));
}

// Only the tickbox completes a task; a click on the rest of the row opens it.
function Tasks({ tasks, day, onChange, onOpen, empty = "Nothing due today. ✓" }) {
  const [done, setDone] = useState([]);
  const [error, setError] = useState("");
  const [undo, setUndo] = useState(null);
  // The tick shows at once, the row fades and folds away, and only then the view refreshes.
  const { leaving, leave, forget } = useLeaving();
  async function complete(t) {
    try {
      let waiting = null;
      await leave(t.id, async () => {
        // A task that was itself only waiting to be added is taken back out of the outbox.
        if (queuedId(t)) return dropOutboxItem(queuedId(t));
        const r = await sendOrQueue(`${TASKS}/${t.id}/close`, { method: "POST" }, `Done: ${t.content}`);
        if (r.queued) waiting = r.id;
      });
      setDone((d) => [...d, t.id]); forget(t.id);
      if (!queuedId(t)) setUndo({ ...t, waiting_close: waiting });
      onChange();
    } catch (e) { setError(e.message); }
  }
  async function reopen(t) {
    setUndo(null);
    try {
      if (t.waiting_close) dropOutboxItem(t.waiting_close);
      else await sendOrQueue(`${TASKS}/${t.id}/reopen`, { method: "POST" }, `Not done: ${t.content}`);
      setDone((d) => d.filter((x) => x !== t.id)); onChange();
    }
    catch (e) { setError(e.message); }
  }
  useEffect(() => {
    if (!undo) return undefined;
    const timer = setTimeout(() => setUndo(null), 8000);
    return () => clearTimeout(timer);
  }, [undo]);
  const open = tasks.filter((t) => !done.includes(t.id));
  return (
    <>
      {error && <p className="error small-text">{error}</p>}
      {open.length === 0 && <p className="muted">{empty}</p>}
      <ul className="list compact">
        {open.map((t) => (
          <li key={t.id} className={leaving.includes(t.id) ? "leaving" : undefined}>
            <div className="task task-row">
              <label className="tick"><input type="checkbox" checked={leaving.includes(t.id)} onChange={() => complete(t)} aria-label={`Complete ${t.content}`} /></label>
              <button type="button" className="task-open" onClick={() => openTask(t, onOpen)} disabled={!!queuedId(t)}
                aria-label={`Open ${t.content}`} title={queuedId(t) ? "You can open it once it's sent" : undefined}>
                <span className="task-name">{t.content}</span>
                {t.priority < 4 && <span className={`tag prio p${t.priority}`}>p{t.priority}</span>}
                {t.deadline && <span className={`tag deadline${t.deadline <= day ? " due" : ""}`} title="Deadline">⚑ {deadlineText(t.deadline, day)}</span>}
                {(t.queued || t.overdue || t.project || t.due) && (
                  <span className={t.overdue ? "error small-text" : "muted small-text"}>
                    {" "}· {[t.queued && "waiting to be sent", t.overdue && "overdue", dueText(t, day), t.project].filter(Boolean).join(" · ")}
                  </span>
                )}
              </button>
            </div>
          </li>
        ))}
      </ul>
      {undo && (
        <div className="toast" role="status">
          <span>Done: {undo.content}{undo.waiting_close && " (sent when you're back online)"}</span>
          <button type="button" className="ghost small" onClick={() => reopen(undo)}>Undo</button>
        </div>
      )}
    </>
  );
}

// Inbox tasks that aren't already in the Tasks list, and a box that adds straight to the Inbox.
function Inbox({ tasks, shown, day, onChange, onOpen }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  async function add(e) {
    e.preventDefault();
    if (!text.trim()) return;
    setBusy(true); setError("");
    try {
      const { queued } = await sendOrQueue(TASKS, { method: "POST", body: { content: text, inbox: true } }, `Inbox: ${text}`);
      setText(""); setNote(queued ? "You're offline. It will be added to your Inbox when you're back online." : ""); onChange();
    }
    catch (err) { setError(err.message); }
    setBusy(false);
  }
  const rest = tasks.filter((t) => !shown.has(t.id)).map((t) => ({ ...t, project: null }));
  const empty = tasks.length ? "Everything in the Inbox is already under Tasks." : "Your Inbox is empty. ✓";
  return (
    <>
      <Tasks tasks={rest} day={day} onChange={onChange} onOpen={onOpen} empty={empty} />
      {error && <p className="error small-text">{error}</p>}
      {note && <p className="muted small-text">{note}</p>}
      <form className="inline today-add" onSubmit={add}>
        <input placeholder="Add to the Inbox" value={text} onChange={(e) => setText(e.target.value)} />
        <button disabled={busy || !text.trim()}>{busy ? <Busy>Adding…</Busy> : "Add"}</button>
      </form>
    </>
  );
}

function Bills({ items, onChange }) {
  const [paid, setPaid] = useState([]);
  const [error, setError] = useState("");
  async function markPaid(bill, item) {
    setPaid((p) => [...p, bill.id + item.due]);
    try {
      await sendOrQueue(`/api/money/bills/${bill.id}/paid`, { method: "POST", body: { month: item.due.slice(0, 7), paid: true } },
        `Mark paid: ${bill.name} (${item.due.slice(0, 7)})`);
      onChange();
    } catch (e) { setPaid((p) => p.filter((x) => x !== bill.id + item.due)); setError(e.message); }
  }
  const when = (d) => (d > 0 ? `in ${d} day${d > 1 ? "s" : ""}` : d === 0 ? "today" : `${-d} day${d < -1 ? "s" : ""} late`);
  // Bills marked paid offline stay off the list until the change is sent.
  const waiting = waitingFor("/api/money/bills/").filter((w) => w.path.endsWith("/paid") && w.body?.paid)
    .map((w) => `${decodeURIComponent(w.path.split("/")[4])}@${w.body.month}`);
  const left = items.map((i) => ({ ...i, unpaid: i.unpaid.filter((b) => !paid.includes(b.id + i.due) && !waiting.includes(`${b.id}@${i.due.slice(0, 7)}`)) }))
    .filter((i) => i.unpaid.length);
  return (
    <>
      {error && <p className="error small-text">{error}</p>}
      {left.length === 0 && <p className="muted">No unpaid bills due in the next few days. ✓</p>}
      {left.map((item) => (
        <div key={item.due + item.cycle}>
          <p className={`small-text ${item.days_left < 0 ? "error" : "muted"}`}>Due on the {item.cycle}, {when(item.days_left)}</p>
          <ul className="list compact">
            {item.unpaid.map((b) => (
              <li key={b.id} className="row">
                <a href={b.url} target="_blank" rel="noreferrer">{b.name}</a>
                <button className="small" onClick={() => markPaid(b, item)}>Mark paid</button>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </>
  );
}

function DailyNote({ note, onChange }) {
  const [text, setText] = useState("");
  const [added, setAdded] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function add(e) {
    e.preventDefault();
    if (!text.trim()) return;
    setBusy(true); setError("");
    try {
      await api("/api/capacities/daily-note", { method: "POST", body: { markdown: text } });
      setAdded((a) => [...a, text]); setText(""); onChange();
    } catch (err) { setError(err.message); }
    setBusy(false);
  }
  const body = (note.markdown || "").trim();
  return (
    <>
      {body ? <div className="today-note"><RichMarkdown text={body} /></div>
        : <p className="muted">Today's daily note is empty so far.</p>}
      {added.length > 0 && (
        <ul className="list compact">{added.map((a, i) => <li key={i} className="muted small-text">Added: {a}</li>)}</ul>
      )}
      {error && <p className="error small-text">{error}</p>}
      <form className="inline today-add" onSubmit={add}>
        <LinkField as="input" hint={false} placeholder="Add to today's note ([[ links)" value={text} onValue={setText} />
        <button disabled={busy || !text.trim()}>{busy ? <Busy>Adding…</Busy> : "Add"}</button>
      </form>
    </>
  );
}

function Brief({ brief, onChange }) {
  const [open, setOpen] = useState(() => localStorage.getItem("kms.today.briefOpen") !== "false");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const toggle = () => { localStorage.setItem("kms.today.briefOpen", String(!open)); setOpen(!open); };
  async function generate() {
    setBusy(true); setError("");
    try { await api("/api/brief/generate", { method: "POST" }); onChange(); }
    catch (e) { setError(e.message); }
    setBusy(false);
  }
  return (
    <div className="today-brief">
      <div className="row today-head">
        <button className="link-button" onClick={toggle} aria-expanded={open}>
          <h3><span className={`chev ${open ? "open" : ""}`}><Icon name="chevron" size={14} /></span>Morning brief</h3>
        </button>
        <button className="ghost small" onClick={generate} disabled={busy}
          title={brief ? "Ask the brain to write today's brief again" : "Write today's brief now"}>
          {busy ? <Busy>Writing…</Busy> : brief ? "Rewrite" : "Write it now"}</button>
      </div>
      {error && <p className="error small-text">{error}</p>}
      {open && !brief && <p className="muted small-text">Today's brief hasn't been written yet. It's written automatically each morning.</p>}
      {open && brief && (
        <>
          <div className="brief"><Markdown text={withoutDateLine(brief.markdown)} /></div>
          <p className="muted small-text">{brief.written_by === "brain" ? "Written by the brain" : "Written from your lists, without AI"}
            {elsewhere(brief.saved_to) && ` · also saved to ${elsewhere(brief.saved_to)}`}</p>
        </>
      )}
    </div>
  );
}

export default function TodayPanel({ version, onChange, onOpen }) {
  const [view, setView] = useState(() => kept.get(getSpace())?.view ?? peek(VIEW)?.data);
  const [offline, setOffline] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [tick, setTick] = useState(0);
  const force = useRef(false);

  useEffect(() => {
    let live = true;
    const space = getSpace();
    const last = kept.get(space);
    // Fresh after Refresh, or when something changed since the copy we have; otherwise the backend may reuse its own.
    const fresh = force.current || (last && last.version !== version);
    force.current = false;
    setLoading(true);
    cachedGet(VIEW, fresh ? { fresh: true } : undefined, undefined).then((r) => {
      if (!live) return;
      if (!r.offline) kept.set(space, { version, view: r.data });
      setView(r.data); setOffline(r.offline ? r : null); setError("");
    }).catch((e) => live && setError(e.message))
      .finally(() => live && setLoading(false));
    return () => { live = false; };
  }, [version, tick]);

  const refresh = () => { force.current = true; setTick((t) => t + 1); };

  if (error && !view) return <div><h2 className="tab-title">Today</h2><p className="error">{error}</p></div>;
  if (!view) return <div><h2 className="tab-title">Today</h2><Loading /></div>;

  const s = view.sections;
  const title = new Date(view.date + "T00:00").toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
  const left = [
    s.agenda && <Section key="agenda" title="Agenda" tab="calendar" onOpen={onOpen} error={s.agenda.error}>
      {s.agenda.data && <Agenda events={s.agenda.data} day={view.date} onOpen={onOpen} />}</Section>,
    s.tasks && <Section key="tasks" title="Tasks" tab="tasks" onOpen={onOpen} error={s.tasks.error}>
      {s.tasks.data && <Tasks tasks={waitingTasks(s.tasks.data)} day={view.date} onChange={onChange} onOpen={onOpen} />}</Section>,
    s.inbox && <Section key="inbox" title="Inbox" tab="tasks" onOpen={onOpen} error={s.inbox.error}>
      {s.inbox.data && <Inbox tasks={waitingTasks(s.inbox.data, (b) => b.inbox && !b.parent_id && !b.project)} shown={new Set((s.tasks?.data || []).map((t) => t.id))} day={view.date} onChange={onChange} onOpen={onOpen} />}</Section>,
    s.bills && <Section key="bills" title="Bills due" tab="reminders" onOpen={onOpen} error={s.bills.error}>
      {s.bills.data && <Bills items={s.bills.data} onChange={onChange} />}</Section>,
  ].filter(Boolean);
  const note = s.daily_note && (
    <Section title={<>Daily note <Kind kind="capacities" label="Capacities" /></>} tab="capacities" onOpen={onOpen} error={s.daily_note.error}>
      {s.daily_note.data && <DailyNote note={s.daily_note.data} onChange={onChange} />}
    </Section>
  );

  return (
    <div>
      <div className="row today-title">
        <h2>{title}</h2>
        <span className="muted small-text">
          {loading ? <Busy>Updating…</Busy> : view.fetched_at ? `Updated ${hm(view.fetched_at)}` : ""}
          {" "}<button className="ghost small" onClick={refresh} disabled={loading}
            title="Fetch the agenda, tasks, bills and daily note again (the brief stays as it is)">Refresh</button>
        </span>
      </div>
      {error && <p className="error small-text">{error}</p>}
      {offline && <OfflineNote savedAt={offline.savedAt} what="today" error={offline.error} />}
      <Brief brief={view.brief} onChange={onChange} />
      {left.length === 0 && !note && (
        <p className="muted">Set up Google Calendar, tasks, bill reminders or Capacities to see your day here.</p>
      )}
      <div className={`today-grid ${note && left.length ? "two" : ""}`}>
        {left.length > 0 && <div className="today-col">{left}</div>}
        {note && <div className="today-col">{note}</div>}
      </div>
    </div>
  );
}

// The card's header already says the day, so a brief's first line "**Sunday, December 13**" is left out here.
function withoutDateLine(md) {
  return String(md || "").replace(/^\s*\*\*[A-Z][a-z]+day,[^*\n]*\*\*\s*\n+/, "");
}

// Where else the brief was saved, in words: "the Capacities daily note". This page itself isn't news.
function elsewhere(savedTo = []) {
  const names = { capacities: "the Capacities daily note", notification: "your notifications" };
  return savedTo.filter((t) => t !== "dashboard").map((t) => names[t] || t).join(" and ");
}
