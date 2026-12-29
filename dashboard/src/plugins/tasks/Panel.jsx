import { useEffect, useRef, useState } from "react";
import { api } from "../../core/api.js";
import { cachedGet, dropOutboxItem, queuedId, sendOrQueue, withWaiting } from "../../core/cache.js";
import EditSheet from "../../core/EditSheet.jsx";
import Icon from "../../core/Icon.jsx";
import useMedia from "../../core/useMedia.js";
import OfflineNote from "../../core/OfflineNote.jsx";
import { Busy, Loading } from "../../core/Spinner.jsx";
import { useLeaving } from "../../core/motion.js";

const FILTER = "M4 6h16M7 12h10M10 18h4";
const CAL = "M4 6h16v14H4zM4 10h16M8 3v4M16 3v4";

const VIEWS = [
  { id: "today", label: "Today" },
  { id: "upcoming", label: "Upcoming" },
  { id: "inbox", label: "Inbox" },
  { id: "all", label: "All" },
  { id: "done", label: "Done" },
];
// A list (Follow up, To buy) is a view too, named "list:<name>". Its tasks come with /api/tasks/lists.
const LIST = "list:";
const same = (a, b) => (a || "").toLowerCase() === (b || "").toLowerCase();
const UPCOMING_DAYS = 14;

// Dates as YYYY-MM-DD in this browser's time, not UTC.
function iso(d) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
function addDays(day, n) { const d = new Date(day + "T00:00"); d.setDate(d.getDate() + n); return iso(d); }
function shortDate(day) {
  return new Date(day + "T00:00").toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
}
function dayName(day, today) {
  if (day === today) return "Today";
  if (day === addDays(today, 1)) return "Tomorrow";
  return shortDate(day);
}
function timeOf(t) {
  return t.due && t.due.length > 10
    ? new Date(t.due).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }) : "";
}
function when(t, today) {
  if (!t.due) return "";
  return [dayName(t.due.slice(0, 10), today), timeOf(t)].filter(Boolean).join(" ");
}

// Changes made offline wait in this browser's outbox (core/cache.js) and are sent when Noggin can be
// reached again. Until then the lists show them as they will be: ticked or deleted tasks are left out,
// edits are laid over the task and new tasks are added, each marked "waiting to be sent".
const TASKS = "/api/tasks/tasks";

// A task with an edit that waits laid over it. When and deadline are words the backend reads, so a
// date typed as words shows as typed until it is sent.
function laid(row, b) {
  const r = { ...row };
  for (const k of ["content", "description", "project"]) if (k in b) r[k] = b[k];
  if (b.priority) r.priority = b.priority;
  if ("deadline" in b) r.deadline = b.deadline && b.deadline !== "none" ? b.deadline : null;
  if ("due" in b) {
    const words = b.due && b.due !== "no date" ? b.due : "";
    r.due = /^\d{4}-\d{2}-\d{2}$/.test(words) ? words : null;
    r.due_string = words;
    r.waiting_due = r.due ? "" : words;
  }
  return r;
}

function waiting(list, adds = () => true) {
  return withWaiting(list, TASKS, { removes: ["close"], apply: laid, adds }).map((t) => (queuedId(t) ? laid({ ...t, priority: t.priority || 4 }, t) : t));
}

// Tick a task off. Offline the tick waits; it resolves to the outbox id then (for Undo), else null.
// A task that was itself only waiting to be added is taken back out of the outbox instead.
async function closeTask(t) {
  if (queuedId(t)) { dropOutboxItem(queuedId(t)); return null; }
  const { queued, id } = await sendOrQueue(`${TASKS}/${t.id}/close`, { method: "POST" }, `Done: ${t.content}`);
  return queued ? id : null;
}

// Undo a tick: one still waiting is simply taken back.
async function reopenTask(t) {
  if (t.waiting_close) { dropOutboxItem(t.waiting_close); return; }
  await sendOrQueue(`${TASKS}/${t.id}/reopen`, { method: "POST" }, `Not done: ${t.content}`);
}

const queuedText = (what, queued) => (queued ? `You're offline. ${what} will be sent when you're back online.` : "");

// "every Mon, Wed, Fri" without the time, which is shown beside it already.
function repeatText(t) {
  const words = (t.due_string || "repeats").replace(/ at \d{1,2}:\d{2}( ?[ap]m)?$/i, "");
  return words.replace(/\b(mon|tue|wed|thu|fri|sat|sun)\b/g, (d) => d[0].toUpperCase() + d.slice(1)).replace(/,(?=\S)/g, ", ");
}

// "When" in words, with a small calendar beside it. A picked date replaces the date words and
// keeps a time already typed ("9am").
function WhenField({ value, onChange, placeholder = "When? (Fri 9am)" }) {
  const pick = useRef(null);
  function picked(e) {
    if (!e.target.value) return;
    const time = (value.match(/\b\d{1,2}(:\d{2})?\s*(am|pm)\b|\b\d{1,2}:\d{2}\b/i) || [""])[0];
    onChange([e.target.value, time].filter(Boolean).join(" "));
  }
  function open() {
    const el = pick.current;
    try { el.showPicker(); } catch { el.focus(); el.click(); }
  }
  const iso = (value.match(/\d{4}-\d{2}-\d{2}/) || [""])[0];
  return (
    <span className="when-field">
      <input placeholder={placeholder} aria-label="When" value={value} onChange={(e) => onChange(e.target.value)} />
      <button type="button" className="ghost when-pick" onClick={open} aria-label="Pick a date" title="Pick a date">
        <Icon path={CAL} size={18} />
      </button>
      <input ref={pick} type="date" className="when-native" tabIndex={-1} aria-hidden="true" value={iso} onChange={picked} />
    </span>
  );
}

// The filter for the search row: words, priority and project, joined with &.
function buildFilter({ words, priority, project }) {
  return [words.trim() && `search: ${words.trim()}`, priority && `p${priority}`, project && `#${project}`]
    .filter(Boolean).join(" & ");
}

function Flags({ t, today, showProject = true, showDate = false }) {
  const late = t.deadline && t.deadline <= today;
  return (
    <>
      {t.priority < 4 && <span className={`tag prio p${t.priority}`}>p{t.priority}</span>}
      {t.deadline && <span className={`tag deadline${late ? " due" : ""}`} title="Deadline">⚑ {dayName(t.deadline, today)}</span>}
      <br />
      <span className={t.overdue ? "error small-text" : "muted small-text"}>
        {[t.queued && "Waiting to be sent", t.waiting_due, t.overdue && "Overdue", showDate ? when(t, today) : timeOf(t), t.recurring && repeatText(t),
          showProject && t.project, ...(t.labels || []).map((l) => "@" + l),
          t.subtasks > 0 && `${t.subtasks} subtask${t.subtasks > 1 ? "s" : ""}`,
          t.comments > 0 && `${t.comments} comment${t.comments > 1 ? "s" : ""}`].filter(Boolean).join(" · ")}
      </span>
    </>
  );
}

// Only the tickbox completes a task; a click anywhere else on the row opens it.
function TaskRow({ t, today, onDone, onEdit, showProject, showDate, depth = 0, leaving = [] }) {
  const going = leaving.includes(t.id);
  return (
    <li className={[depth && "subtask", going && "leaving"].filter(Boolean).join(" ") || undefined} style={depth ? { paddingLeft: `${Math.min(depth, 4) * 28}px` } : undefined}>
      <div className="task task-row">
        <label className="tick"><input type="checkbox" checked={going} onChange={() => onDone(t)} aria-label={`Complete ${t.content}`} /></label>
        <button type="button" className="task-open" onClick={() => onEdit(t)} disabled={!!queuedId(t)} aria-label={`Open ${t.content}`}
          title={queuedId(t) ? "You can open it once it's sent" : undefined}>
          <span className="task-name">{t.content}</span>
          <Flags t={t} today={today} showProject={showProject} showDate={showDate} />
        </button>
      </div>
    </li>
  );
}

// Subtasks right under their task when both are in the list; the rest keep their place.
function nest(list) {
  const ids = new Set(list.map((t) => t.id));
  const kids = new Map();
  for (const t of list) if (t.parent_id && ids.has(t.parent_id)) {
    if (!kids.has(t.parent_id)) kids.set(t.parent_id, []);
    kids.get(t.parent_id).push(t);
  }
  const out = [];
  const walk = (t, depth) => { out.push({ t, depth }); (kids.get(t.id) || []).forEach((k) => walk(k, depth + 1)); };
  list.filter((t) => !(t.parent_id && ids.has(t.parent_id))).forEach((t) => walk(t, 0));
  return out;
}

// Subtasks of one open task, with tickboxes and a box to add one.
function Subtasks({ task, onOpen, onError }) {
  const [list, setList] = useState(null);
  const [text, setText] = useState("");
  const load = () => cachedGet(`${TASKS}/${task.id}/subtasks`)
    .then((r) => setList(waiting(r.data, (b) => b.parent_id === task.id)))
    .catch((e) => { setList([]); onError(e.message); });
  useEffect(() => { load(); }, [task.id]);
  async function add() {
    if (!text.trim()) return;
    try {
      await sendOrQueue(TASKS, { method: "POST", body: { content: text, parent_id: task.id } }, `Subtask: ${text}`);
      setText(""); load();
    } catch (e) { onError(e.message); }
  }
  const { leaving, leave, forget } = useLeaving();
  async function tick(k) {
    try {
      await leave(k.id, () => closeTask(k));
      setList((l) => (l || []).filter((x) => x.id !== k.id)); forget(k.id); load();
    } catch (e) { onError(e.message); }
  }
  return (
    <div className="task-comments">
      <span className="field-label">Subtasks</span>
      {list && list.length === 0 && <p className="muted small-text">No subtasks.</p>}
      <ul className="list compact">
        {(list || []).map((k) => (
          <li key={k.id} className={leaving.includes(k.id) ? "leaving" : undefined}>
            <div className="task task-row">
              <label className="tick"><input type="checkbox" checked={leaving.includes(k.id)} onChange={() => tick(k)} aria-label={`Complete ${k.content}`} /></label>
              <button type="button" className="task-open" onClick={() => onOpen(k)} disabled={!!queuedId(k)}><span className="task-name">{k.content}</span>
                {k.queued && <span className="muted small-text"> · waiting to be sent</span>}
                {k.due && <span className="muted small-text"> · {k.due_string || k.due}</span>}</button>
            </div>
          </li>
        ))}
      </ul>
      <div className="inline comment-add">
        <input placeholder="Add a subtask" value={text} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }} />
        <button type="button" onClick={add} disabled={!text.trim()}>Add</button>
      </div>
    </div>
  );
}

// Done: what was ticked off this week, by day, with Undo on each.
function Done({ items, today, onUndo }) {
  if (!items.length) return <p className="muted">Nothing ticked off in the last 7 days.</p>;
  const days = [...new Set(items.map((x) => (x.done_at ? iso(new Date(x.done_at)) : "")))];
  return (
    <div className="upcoming">
      {days.map((d) => (
        <section key={d}>
          <h4>{d ? dayName(d, today) : "Earlier"}</h4>
          <ul className="list compact">
            {items.filter((x) => (x.done_at ? iso(new Date(x.done_at)) : "") === d).map((x, i) => (
              <li key={`${x.id}-${i}`} className="done-row">
                <span className="done-name">✓ {x.content}</span>
                <span className="muted small-text">{x.done_at ? new Date(x.done_at).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }) : ""}</span>
                {x.can_undo ? <button type="button" className="ghost small" onClick={() => onUndo(x)}>Undo</button>
                  : x.recurring ? <span className="muted small-text" title="Todoist can't put a repeating task back on its old date">repeats</span> : null}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

// Upcoming: overdue first, then each of the next days with its tasks, and deadlines on their own day.
function Upcoming({ tasks, today, onDone, onEdit, leaving }) {
  const overdue = tasks.filter((t) => t.due && t.due.slice(0, 10) < today);
  const days = Array.from({ length: UPCOMING_DAYS + 1 }, (_, i) => addDays(today, i));
  return (
    <div className="upcoming">
      {overdue.length > 0 && (
        <section>
          <h4 className="error">Overdue</h4>
          <ul className="list compact">{overdue.map((t) => <TaskRow key={t.id} t={t} today={today} onDone={onDone} onEdit={onEdit} leaving={leaving} showDate />)}</ul>
        </section>
      )}
      {days.map((d) => {
        const due = tasks.filter((t) => t.due && t.due.slice(0, 10) === d);
        const deadlines = tasks.filter((t) => t.deadline === d && (!t.due || t.due.slice(0, 10) !== d));
        const empty = !due.length && !deadlines.length;
        if (empty && d > addDays(today, 6)) return null;  // the first week always shows, later days only when busy
        return (
          <section key={d} className={empty ? "empty" : ""}>
            <h4>{dayName(d, today)}{d <= addDays(today, 1) && <span className="muted small-text"> · {shortDate(d)}</span>}</h4>
            {empty && <p className="muted small-text">Nothing planned.</p>}
            <ul className="list compact">
              {due.map((t) => <TaskRow key={t.id} t={t} today={today} onDone={onDone} onEdit={onEdit} leaving={leaving} />)}
              {deadlines.map((t) => (
                <li key={`dl-${t.id}`} className="deadline-row">
                  <span className={`tag deadline${d <= today ? " due" : ""}`}>⚑ Deadline</span> {t.content}
                  <span className="muted small-text"> · {t.due ? `planned ${dayName(t.due.slice(0, 10), today)}` : "no date planned"}</span>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}

// Comments on one task, oldest first, with a box to add one. Saved at once, apart from Save.
function Comments({ task, onError }) {
  const [list, setList] = useState(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    cachedGet(`${TASKS}/${task.id}/comments`)
      .then((r) => setList(withWaiting(r.data, `${TASKS}/${task.id}/comments`).map((c) => (queuedId(c) ? { ...c, at: null } : c))))
      .catch((e) => { setList([]); onError(e.message); });
  }, [task.id]);
  async function add() {
    if (!text.trim()) return;
    setBusy(true);
    try {
      const { data: c, queued, id } = await sendOrQueue(`${TASKS}/${task.id}/comments`, { method: "POST", body: { text } },
        `Comment on ${task.content}: ${text}`);
      setList((l) => [...(l || []), queued ? { id: `queued:${id}`, text, queued: true } : c]); setText("");
    } catch (e) { onError(e.message); }
    setBusy(false);
  }
  async function remove(c) {
    try {
      if (queuedId(c)) dropOutboxItem(queuedId(c));
      else await sendOrQueue(`/api/tasks/comments/${c.id}`, { method: "DELETE" }, `Delete comment: ${c.text.slice(0, 40)}`);
      setList((l) => l.filter((x) => x.id !== c.id));
    }
    catch (e) { onError(e.message); }
  }
  return (
    <div className="task-comments">
      <span className="field-label">Comments</span>
      {list === null && <Loading small />}
      {list && list.length === 0 && <p className="muted small-text">No comments yet.</p>}
      <ul className="list compact">
        {(list || []).map((c) => (
          <li key={c.id} className="comment">
            <span className="comment-text">{c.text}</span>
            <span className="muted small-text">{c.queued ? "waiting to be sent" : c.at ? new Date(c.at).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : ""}</span>
            <button type="button" className="ghost small" onClick={() => remove(c)} aria-label="Delete comment">✕</button>
          </li>
        ))}
      </ul>
      <div className="inline comment-add">
        <textarea rows={1} placeholder="Add a comment" value={text} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); add(); } }} />
        <button type="button" onClick={add} disabled={busy || !text.trim()}>Comment</button>
      </div>
    </div>
  );
}

// The pop-up for one task. Subtasks and comments below the form are saved as you add them;
// the fields above are saved with Save (only the ones you changed).
function Editor({ t, projects, onSaved, onClose, onOpen }) {
  const start = { content: t.content, due: t.due_string || "", deadline: t.deadline || "",
    priority: String(t.priority), project: t.project || "Inbox", description: t.description || "" };
  const [f, setF] = useState(start);
  const [error, setError] = useState(""); // from subtasks and comments
  const body = {};
  if (f.content.trim() !== start.content) body.content = f.content.trim();
  if (f.due !== start.due) body.due = f.due.trim() || "no date";
  if (f.deadline !== start.deadline) body.deadline = f.deadline.trim() || "none";
  if (f.priority !== start.priority) body.priority = Number(f.priority);
  if (f.project !== start.project) body.project = f.project;
  if (f.description !== start.description) body.description = f.description;
  const dirty = Object.keys(body).length > 0;

  async function save() {
    if (dirty) await sendOrQueue(`${TASKS}/${t.id}`, { method: "PATCH", body }, `Edit task: ${body.content || t.content}`);
    onSaved();
  }
  async function remove() {
    await sendOrQueue(`${TASKS}/${t.id}`, { method: "DELETE" }, `Delete task: ${t.content}`);
    onSaved();
  }
  const openParent = () => cachedGet(`${TASKS}/${t.parent_id}`).then((r) => onOpen(r.data)).catch((e) => setError(e.message));

  return (
    <EditSheet title="Edit task" onClose={onClose} onSave={save} onDelete={remove} canSave={!!f.content.trim() && dirty}
      note={t.url?.startsWith("http") && <a href={t.url} target="_blank" rel="noreferrer">Open in Todoist ↗</a>}
      after={(
        <div className="edit-after">
          {t.parent_id && <p className="muted small-text">A subtask. <button type="button" className="linklike" onClick={openParent}>Open its task</button></p>}
          <Subtasks task={t} onOpen={onOpen} onError={setError} />
          <Comments task={t} onError={setError} />
          {error && <p className="error small-text">{error}</p>}
        </div>
      )}>
      <label>Task<input value={f.content} onChange={(e) => setF({ ...f, content: e.target.value })} /></label>
      <div className="two">
        <label>When<WhenField placeholder="e.g. fri 9am, every monday" value={f.due} onChange={(v) => setF({ ...f, due: v })} /></label>
        <label>Deadline<input type="date" value={f.deadline} onChange={(e) => setF({ ...f, deadline: e.target.value })} /></label>
      </div>
      <div className="two">
        <label>Priority
          <select value={f.priority} onChange={(e) => setF({ ...f, priority: e.target.value })}>
            {[1, 2, 3, 4].map((p) => <option key={p} value={p}>{p === 4 ? "p4 (none)" : `p${p}`}</option>)}
          </select>
        </label>
        <label>Project
          <input list="task-projects" value={f.project} onChange={(e) => setF({ ...f, project: e.target.value })} />
        </label>
      </div>
      <label>Notes<textarea rows={2} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></label>
      <datalist id="task-projects">{projects.map((p) => <option key={p} value={p} />)}</datalist>
    </EditSheet>
  );
}

function Where({ store, onDone, onError }) {
  const [copying, setCopying] = useState(false);
  if (!store) return null;
  async function copy() {
    setCopying(true);
    try {
      const r = await api("/api/tasks/import-todoist", { method: "POST" });
      onDone(`Copied ${r.copied} tasks (${r.skipped} were copied before). ${r.note}`);
    } catch (e) { onError(e.message); }
    setCopying(false);
  }
  const canCopy = store.todoist_ready;
  return (
    <p className="muted small-text explainer">
      {store.store === "todoist" ? <>Kept in Todoist. Ticking a task completes it there; a repeating one moves to its next date. </>
        : <>Kept in Noggin ({store.local_open} open). A repeating task moves to its next date when you tick it. </>}
      {canCopy && <button className="ghost small" onClick={copy} disabled={copying}>{copying ? <Busy>Copying…</Busy> : "Copy into Noggin"}</button>}
      {store.store === "todoist" && " Then set TASKS_STORE to local on the Settings tab: Todoist stays in step both ways."}
    </p>
  );
}

export default function TasksPanel({ version, onChange }) {
  const today = iso(new Date());
  const [view, setView] = useState("today");
  const [search, setSearch] = useState({ words: "", priority: "", project: "" });
  const [tasks, setTasks] = useState(null);
  const [offline, setOffline] = useState(null); // the saved copy shown while Noggin can't be reached
  const [projects, setProjects] = useState([]);
  const [lists, setLists] = useState([]);       // the lists with their own button, each with its open tasks
  const [store, setStore] = useState(null);
  const [done, setDone] = useState([]);
  const [editing, setEditing] = useState(null);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");
  const [draft, setDraft] = useState({ content: "", due: "", deadline: "", priority: "" });
  const [busy, setBusy] = useState(false);
  const [undo, setUndo] = useState(null);   // the task just ticked off, for a few seconds
  const [saved, setSaved] = useState([]);       // saved filters
  const [useSaved, setUseSaved] = useState(null); // the saved filter in use
  const [naming, setNaming] = useState(null);     // name being typed for "Save search"
  const list = view.startsWith(LIST) ? view.slice(LIST.length) : null;
  const filter = useSaved ? useSaved.query : buildFilter(search);

  // Opened from a notification or the Today view: ?task=<id> opens that task.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const id = params.get("task");
    if (!id) return;
    params.delete("task");
    window.history.replaceState(null, "", `${window.location.pathname}?${params}`);
    cachedGet(`${TASKS}/${id}`).then((r) => setEditing(waiting([r.data])[0] || r.data)).catch(() => {});
  }, []);

  // A new view or search starts from "Loading…"; a refresh after a change keeps the list on
  // screen and swaps it in place, so rows don't flash or jump.
  const shownFor = useRef("");
  useEffect(() => {
    const key = `${view}|${filter}`;
    if (shownFor.current !== key) { setTasks(null); shownFor.current = key; }
    if (list && !filter) return; // loaded with the lists below
    const req = filter ? cachedGet(TASKS, { filter })
      : view === "today" ? cachedGet("/api/tasks/today")
      : view === "upcoming" ? cachedGet("/api/tasks/upcoming", { days: UPCOMING_DAYS })
      : view === "inbox" ? cachedGet("/api/tasks/inbox")
      : view === "done" ? cachedGet("/api/tasks/done", { days: 7 })
      : cachedGet(TASKS);
    // Tasks added offline show in the views they'd land in once sent (not under Done or a search).
    const adds = (b) => !b.parent_id && !filter && view !== "done" && (view !== "inbox" || b.inbox);
    req.then((r) => {
      setTasks(view === "done" ? r.data : waiting(r.data, adds));
      setOffline(r.offline ? r : null); setError(""); setDone([]);
    }).catch((e) => setError(e.message));
  }, [version, view, filter]);

  // The lists load with the tab, so their buttons can show how much is on each.
  useEffect(() => {
    cachedGet("/api/tasks/lists").then((r) => {
      setLists(r.data.map((l) => ({ ...l, tasks: waiting(l.tasks, (b) => !b.parent_id && same(b.project, l.name)).filter((t) => same(t.project, l.name)) })));
      if (list && !filter) { setOffline(r.offline ? r : null); setError(""); setDone([]); }
    }).catch((e) => { if (list) setError(e.message); });
  }, [version, view, filter]);

  useEffect(() => {
    cachedGet("/api/tasks/store").then((r) => setStore(r.data)).catch(() => {});
    cachedGet("/api/tasks/projects").then((r) => setProjects(r.data)).catch(() => {});
    cachedGet("/api/tasks/filters").then((r) => setSaved(r.data)).catch(() => {});
  }, [version]);

  // The tick shows at once, the row fades and folds away, and only then the list refreshes.
  const { leaving, leave, forget } = useLeaving();
  async function complete(t) {
    try {
      const waitingClose = await leave(t.id, () => closeTask(t));
      setDone((d) => [...d, t.id]); forget(t.id);
      if (!queuedId(t)) setUndo({ ...t, waiting_close: waitingClose });
      onChange();
    } catch (e) { setError(e.message); }
  }

  useEffect(() => {
    if (!undo) return undefined;
    const timer = setTimeout(() => setUndo(null), 8000);
    return () => clearTimeout(timer);
  }, [undo]);

  async function reopen(t) {
    setUndo(null);
    try { await reopenTask(t); setDone((d) => d.filter((x) => x !== t.id)); onChange(); }
    catch (e) { setError(e.message); }
  }

  const [more, setMore] = useState(false); // deadline and priority in the add form
  // On a phone the search and the add form are one line each, so your tasks start near the top: the
  // priority and project pickers open with the filter button, and When and More once you start a task.
  const phone = useMedia("(max-width: 760px)");
  const [filtering, setFiltering] = useState(false);
  const [adding, setAdding] = useState(false);
  const showFilters = !phone || filtering || !!search.priority || !!search.project;
  const showWhen = !phone || adding || more || !!draft.content || !!draft.due;
  const searching = Boolean(filter);
  function show(id) {
    setView(id); setAdding(false); setFiltering(false); setUseSaved(null);
    setSearch({ words: "", priority: "", project: "" });
  }
  async function add(e) {
    e.preventDefault();
    if (!draft.content.trim()) return;
    setBusy(true);
    try {
      const { queued } = await sendOrQueue(TASKS, { method: "POST", body: {
        content: draft.content, due: draft.due || null, deadline: draft.deadline || null,
        priority: draft.priority ? Number(draft.priority) : null, inbox: view === "inbox",
        ...(list && !searching ? { project: list } : {}) } }, `Task: ${draft.content}`);
      setDraft({ content: "", due: "", deadline: "", priority: "" });
      setError(""); setMsg(queuedText("The task", queued));
      onChange();
    } catch (err) { setError(err.message); }
    setBusy(false);
  }

  const shown = list && !searching ? lists.find((l) => l.name === list)?.tasks : tasks;
  const open = (shown || []).filter((t) => !done.includes(t.id));
  const emptyText = searching ? "No open tasks match." : view === "today" ? "Nothing due today. ✓"
    : view === "inbox" ? "Your Inbox is empty. ✓" : list ? `Nothing on ${list}. ✓` : "No open tasks here.";

  return (
    <div>
      <h2 className="tab-title">Tasks</h2>
      <div className="segmented" role="tablist">
        {VIEWS.map((v) => (
          <button key={v.id} role="tab" aria-selected={!searching && view === v.id} className={!searching && view === v.id ? "on" : ""}
            onClick={() => show(v.id)}>{v.label}</button>
        ))}
      </div>
      {lists.length > 0 && (
        <div className="pills task-lists" role="group" aria-label="Lists">
          {lists.map((l) => {
            const on = !searching && list === l.name;
            const n = l.tasks.filter((t) => !done.includes(t.id)).length;
            return (
              <button key={l.name} type="button" className={`pill${on ? " on" : ""}`} aria-pressed={on}
                onClick={() => show(LIST + l.name)}>{l.name}{n > 0 && <span className="muted"> {n}</span>}</button>
            );
          })}
        </div>
      )}
      <div className="inline task-search">
        <input type="search" placeholder="Search tasks" value={search.words} onChange={(e) => { setUseSaved(null); setSearch({ ...search, words: e.target.value }); }} />
        {phone && (
          <button type="button" className={`ghost icon-only filter-btn${showFilters ? " on" : ""}`} aria-expanded={showFilters}
            aria-label="Filter by priority or project" onClick={() => {
              if (showFilters) setSearch({ ...search, priority: "", project: "" });
              setFiltering(!showFilters);
            }}><Icon path={FILTER} size={20} /></button>
        )}
        {showFilters && <><select value={search.priority} onChange={(e) => { setUseSaved(null); setSearch({ ...search, priority: e.target.value }); }} aria-label="Priority">
          <option value="">Any priority</option>
          {[1, 2, 3, 4].map((p) => <option key={p} value={p}>{p === 4 ? "p4 (none)" : `p${p}`}</option>)}
        </select>
        <select value={search.project} onChange={(e) => { setUseSaved(null); setSearch({ ...search, project: e.target.value }); }} aria-label="Project">
          <option value="">Any project</option>
          {projects.map((p) => <option key={p} value={p}>{p}</option>)}
        </select></>}
      </div>
      {(saved.length > 0 || (filter && !useSaved)) && (
        <div className="saved-filters">
          {saved.map((f) => (
            <span key={f.id} className={`cal-chip saved-filter ${useSaved?.id === f.id ? "on" : ""}`} title={f.query}>
              <button type="button" className="linklike" aria-pressed={useSaved?.id === f.id}
                onClick={() => { setSearch({ words: "", priority: "", project: "" }); setUseSaved(useSaved?.id === f.id ? null : f); }}>{f.name}</button>
              <button type="button" className="linklike" aria-label={`Remove ${f.name}`} onClick={async () => {
                try { await api(`/api/tasks/filters/${f.id}`, { method: "DELETE" }); setSaved((l) => l.filter((x) => x.id !== f.id)); if (useSaved?.id === f.id) setUseSaved(null); }
                catch (e) { setError(e.message); }
              }}>×</button>
            </span>
          ))}
          {filter && !useSaved && (naming === null
            ? <button type="button" className="ghost small" onClick={() => setNaming("")}>Save this search</button>
            : <form className="inline save-filter" onSubmit={async (e) => {
                e.preventDefault();
                try {
                  const f = await api("/api/tasks/filters", { method: "POST", body: { name: naming, query: filter } });
                  setSaved((l) => [...l.filter((x) => x.id !== f.id), f].sort((a, b) => a.name.localeCompare(b.name)));
                  setNaming(null); setUseSaved(f); setSearch({ words: "", priority: "", project: "" });
                } catch (err) { setError(err.message); }
              }}>
                <input autoFocus placeholder="Name, e.g. Work urgent" value={naming} onChange={(e) => setNaming(e.target.value)} />
                <button disabled={!naming.trim()}>Save</button>
                <button type="button" className="ghost" onClick={() => setNaming(null)}>Cancel</button>
              </form>)}
        </div>
      )}
      {offline && <OfflineNote savedAt={offline.savedAt} what="your tasks" error={offline.error} />}
      {error && <p className="error">{error}</p>}
      {msg && <p className="muted small-text">{msg}</p>}
      <form className={`inline task-add ${more ? "more" : ""}`} onSubmit={add}>
        <input placeholder={list && !searching ? "Add to this list" : "Add a task"} aria-label="New task" value={draft.content} enterKeyHint="done"
          onFocus={() => setAdding(true)} onChange={(e) => setDraft({ ...draft, content: e.target.value })} />
        {showWhen && <WhenField value={draft.due} onChange={(v) => setDraft({ ...draft, due: v })} />}
        {more && (
          <>
            <label className="task-add-field">Deadline<input type="date" value={draft.deadline} onChange={(e) => setDraft({ ...draft, deadline: e.target.value })} /></label>
            <label className="task-add-field">Priority
              <select value={draft.priority} onChange={(e) => setDraft({ ...draft, priority: e.target.value })}>
                <option value="">None</option>
                {[1, 2, 3].map((p) => <option key={p} value={p}>p{p}</option>)}
              </select>
            </label>
          </>
        )}
        {showWhen && <button type="button" className="ghost task-add-more" aria-expanded={more} onClick={() => setMore(!more)}>{more ? "Less" : "More"}</button>}
        <button className="task-add-go" disabled={busy || !draft.content.trim()}>Add</button>
      </form>
      {more && <p className="muted small-text task-add-tip">Tip: type #Project, @label or p1 in the task and they're filled in for you.</p>}
      {editing && <Editor key={editing.id} t={editing}
        projects={[...projects, ...lists.map((l) => l.name).filter((n) => !projects.some((p) => same(p, n)))]} onOpen={setEditing}
        onSaved={() => { setEditing(null); onChange(); }} onClose={() => setEditing(null)} />}
      {!shown && !error && <Loading />}
      {shown && !searching && view === "done" ? <Done items={shown || []} today={today} onUndo={reopen} />
        : shown && !searching && view === "upcoming" ? <Upcoming tasks={open} today={today} onDone={complete} onEdit={setEditing} leaving={leaving} />
        : shown && (
          <>
            {open.length === 0 && <p className="muted">{emptyText}</p>}
            <ul className="list">
              {nest(open).map(({ t, depth }) => <TaskRow key={t.id} t={t} depth={depth} today={today} onDone={complete} leaving={leaving}
                onEdit={setEditing} showProject={(view !== "inbox" && !list) || searching} showDate />)}
            </ul>
          </>
        )}
      {undo && (
        <div className="toast" role="status">
          <span>Done: {undo.content}{undo.waiting_close && " (sent when you're back online)"}</span>
          <button type="button" className="ghost small" onClick={() => reopen(undo)}>Undo</button>
        </div>
      )}
      <Where store={store} onDone={(m) => { setMsg(m); onChange(); }} onError={setError} />
    </div>
  );
}
