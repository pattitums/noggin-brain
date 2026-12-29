import { useEffect, useState } from "react";
import { api } from "../../core/api.js";
import Markdown from "../../core/Markdown.jsx";
import EditSheet from "../../core/EditSheet.jsx";
import { Busy, Loading } from "../../core/Spinner.jsx";

const DAYS = [["mon", "Mon"], ["tue", "Tue"], ["wed", "Wed"], ["thu", "Thu"], ["fri", "Fri"], ["sat", "Sat"], ["sun", "Sun"]];
const KINDS = {
  data: { label: "No AI", hint: "Runs the steps and sends their results as they are. Costs nothing." },
  summary: { label: "AI write-up", hint: "Runs the steps, then one AI call writes up the results." },
  agent: { label: "AI with tools", hint: "The brain carries out the prompt with all its tools, like a chat message." },
};
const LEVELS = [["", "Default (easy model first)"], ["local", "Easy model first"], ["middle", "Middle model first"], ["frontier", "Frontier model"]];

const when = (iso) => new Date(iso).toLocaleString(undefined, { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

export default function RoutinesPanel({ version, onChange }) {
  const [items, setItems] = useState(null);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(null); // a routine, {} for a new one, or null
  const [running, setRunning] = useState("");
  const [open, setOpen] = useState({});

  const load = () => api("/api/routines").then((d) => { setItems(d); setError(""); }).catch((e) => setError(e.message));
  useEffect(() => { load(); }, [version]);

  async function run(r) {
    setRunning(r.id); setError("");
    try { await api(`/api/routines/${r.id}/run`, { method: "POST" }); setOpen((o) => ({ ...o, [r.id]: true })); await load(); onChange(); }
    catch (e) { setError(e.message); }
    setRunning("");
  }

  async function toggle(r) {
    try { await api(`/api/routines/${r.id}`, { method: "PUT", body: { enabled: !r.enabled } }); await load(); }
    catch (e) { setError(e.message); }
  }

  return (
    <div>
      <div className="row">
        <h2 className="tab-title">Routines</h2>
        <button className="small" onClick={() => setEditing({})}>New routine</button>
      </div>
      <p className="muted small-text explainer">Things the brain does on a schedule. Results arrive in your notifications. You can also ask the brain: "every Friday at 5pm, sum up my spending".</p>
      {error && <p className="error">{error}</p>}
      {!items && !error && <Loading />}
      {items && items.length === 0 && <p className="muted">No routines yet. Add one here or ask the brain.</p>}
      <ul className="list routines">
        {items?.map((r) => {
          const last = r.last_run;
          return (
            <li key={r.id} className={r.enabled ? "" : "paused"}>
              <div className="row">
                <span>
                  <b>{r.name}</b> <span className="tag" title={KINDS[r.kind].hint}>{KINDS[r.kind].label}</span>
                  <br />
                  <span className="muted small-text">{r.when} · {r.enabled ? (r.next_run ? `next ${when(r.next_run)}` : "") : "paused"}</span>
                </span>
                <span className="routine-actions">
                  <button className="small" disabled={running === r.id || r.running} onClick={() => run(r)}>{running === r.id || r.running ? <Busy>Running…</Busy> : "Run now"}</button>
                  <button className="small ghost" onClick={() => toggle(r)}>{r.enabled ? "Pause" : "Resume"}</button>
                  <button className="small ghost" onClick={() => setEditing(r)}>Edit</button>
                </span>
              </div>
              {last ? (
                <div className="small-text">
                  <button className="linkish" onClick={() => setOpen((o) => ({ ...o, [r.id]: !o[r.id] }))}>
                    {open[r.id] ? "▾" : "▸"} Last run {when(last.started_at)}
                    {last.ok === false ? " · didn't fully work" : ""}{last.model ? ` · ${last.model}` : last.ok != null && last.trigger !== "missed" ? " · no AI" : ""}
                  </button>
                  {open[r.id] && <div className={`routine-output ${last.ok === false ? "bad" : ""}`}><Markdown text={last.output || ""} /></div>}
                </div>
              ) : <div className="muted small-text">Not run yet</div>}
            </li>
          );
        })}
      </ul>
      {editing && <RoutineForm routine={editing} onClose={() => setEditing(null)}
        onSaved={() => { setEditing(null); load(); onChange(); }} />}
    </div>
  );
}

function blankSchedule() { return { every: "week", days: ["fri"], at: "17:00" }; }

function RoutineForm({ routine, onClose, onSaved }) {
  const isNew = !routine.id;
  const [name, setName] = useState(routine.name || "");
  const [sched, setSched] = useState(routine.schedule || blankSchedule());
  const [monthDays, setMonthDays] = useState((routine.schedule?.every === "month" ? routine.schedule.days : [1]).join(", "));
  const [steps, setSteps] = useState((routine.steps || []).map((s) => ({ ...s, inputText: JSON.stringify(s.input || {}) })));
  const [prompt, setPrompt] = useState(routine.prompt || "");
  const [level, setLevel] = useState(routine.level || "");
  const [notify, setNotify] = useState(routine.notify ?? true);
  const [tools, setTools] = useState([]);
  const [dates, setDates] = useState({});

  useEffect(() => {
    api("/api/routines/tools").then(setTools).catch(() => {});
    api("/api/routines/placeholders").then(setDates).catch(() => {});
  }, []);

  const setS = (patch) => setSched({ ...sched, ...patch });
  function setEvery(every) {
    if (every === "week") setSched({ every, days: sched.days?.every?.((d) => typeof d === "string") && sched.days.length ? sched.days : ["fri"], at: sched.at || "17:00" });
    else if (every === "hours") setSched({ every, interval: 3, at: "08:00", until: "20:00" });
    else setSched({ every, at: sched.at || "08:00" });
  }
  const toggleDay = (d) => setS({ days: sched.days?.includes(d) ? sched.days.filter((x) => x !== d) : [...(sched.days || []), d] });
  const setStep = (i, patch) => setSteps(steps.map((s, j) => (j === i ? { ...s, ...patch } : s)));

  function body() {
    const schedule = { ...sched };
    if (schedule.every === "month") schedule.days = monthDays.split(/[,\s]+/).filter(Boolean).map((d) => (d.toLowerCase() === "last" ? "last" : Number(d)));
    const out = [];
    for (const [i, s] of steps.entries()) {
      let input = {};
      try { input = s.inputText.trim() ? JSON.parse(s.inputText) : {}; }
      catch { throw new Error(`Step ${i + 1}: the input isn't valid JSON.`); }
      out.push({ tool: s.tool, input, ...(s.label ? { label: s.label } : {}) });
    }
    return { name, schedule, steps: out, prompt, level, notify };
  }

  async function save() {
    const b = body();
    await api(isNew ? "/api/routines" : `/api/routines/${routine.id}`, { method: isNew ? "POST" : "PUT", body: b });
    onSaved();
  }

  async function remove() {
    await api(`/api/routines/${routine.id}`, { method: "DELETE" });
    onSaved();
  }

  // Save lights up once something differs from how the routine opened.
  const snapshot = JSON.stringify([name, sched, monthDays, steps, prompt, level, notify]);
  const [opened] = useState(snapshot);
  const kind = steps.length && !prompt.trim() ? "data" : steps.length ? "summary" : prompt.trim() ? "agent" : null;
  const toolInfo = (n) => tools.find((t) => t.name === n);

  return (
    <EditSheet title={isNew ? "New routine" : "Edit routine"} className="routine-form" onClose={onClose}
      onSave={save} onDelete={isNew ? null : remove} canSave={!!name.trim() && !!kind && (isNew || snapshot !== opened)} saveLabel={isNew ? "Add routine" : "Save"}>
      <input aria-label="Name" placeholder="Name, e.g. Weekly spending" value={name} onChange={(e) => setName(e.target.value)} required autoFocus={isNew} />

      <fieldset>
        <legend>When</legend>
        <div className="segmented">
          {[["day", "Daily"], ["week", "Weekly"], ["month", "Monthly"], ["hours", "Every few hours"]].map(([v, l]) => (
            <button type="button" key={v} className={sched.every === v ? "on" : ""} onClick={() => setEvery(v)}>{l}</button>
          ))}
        </div>
        {sched.every === "week" && (
          <div className="day-picks">
            {DAYS.map(([d, l]) => (
              <label key={d} className="check"><input type="checkbox" checked={!!sched.days?.includes(d)} onChange={() => toggleDay(d)} /> {l}</label>
            ))}
          </div>
        )}
        {sched.every === "month" && (
          <label>Days of the month (numbers, or "last")
            <input value={monthDays} onChange={(e) => setMonthDays(e.target.value)} placeholder="1, 15, last" />
          </label>
        )}
        <div className="two">
          {sched.every === "hours" && (
            <label>Every (hours) <input type="number" min="1" max="23" value={sched.interval || 1} onChange={(e) => setS({ interval: Number(e.target.value) })} /></label>
          )}
          <label>{sched.every === "hours" ? "From" : "At"} <input type="time" value={sched.at || ""} onChange={(e) => setS({ at: e.target.value })} required /></label>
          {sched.every === "hours" && (
            <label>Until <input type="time" value={sched.until || ""} onChange={(e) => setS({ until: e.target.value })} /></label>
          )}
        </div>
      </fieldset>

      <fieldset>
        <legend>Steps <span className="muted">(tool calls, no AI)</span></legend>
        {steps.map((s, i) => (
          <div key={i} className="routine-step">
            <div className="inline">
              <select value={s.tool} onChange={(e) => setStep(i, { tool: e.target.value })}>
                {!toolInfo(s.tool) && <option value={s.tool}>{s.tool}</option>}
                {tools.map((t) => <option key={t.name} value={t.name}>{t.name}</option>)}
              </select>
              <button type="button" className="small ghost" onClick={() => setSteps(steps.filter((_, j) => j !== i))} aria-label={`Remove step ${i + 1}`}>Remove</button>
            </div>
            {toolInfo(s.tool) && <p className="muted small-text">{toolInfo(s.tool).description}
              {Object.keys(toolInfo(s.tool).input_schema?.properties || {}).length > 0 && <> Inputs: {Object.keys(toolInfo(s.tool).input_schema.properties).join(", ")}.</>}</p>}
            <label>Input (JSON)
              <input className="mono" value={s.inputText} onChange={(e) => setStep(i, { inputText: e.target.value })} placeholder='{"month": "{month}"}' />
            </label>
          </div>
        ))}
        <button type="button" className="small ghost" disabled={!tools.length}
          onClick={() => setSteps([...steps, { tool: tools[0]?.name, inputText: "{}" }])}>Add a step</button>
        {Object.keys(dates).length > 0 && (
          <p className="muted small-text">Dates you can use in inputs and the prompt, worked out on each run: {Object.entries(dates).map(([k, v]) => `{${k}} = ${v}`).join(", ")}.</p>
        )}
      </fieldset>

      <label>Prompt for the brain <span className="muted">(optional with steps)</span>
        <textarea rows={3} value={prompt} onChange={(e) => setPrompt(e.target.value)}
          placeholder={steps.length ? "e.g. Sum up what I spent since {week_start}, biggest categories first." : "e.g. Look at my overdue tasks and suggest which to move."} />
      </label>
      {kind && <p className="muted small-text"><span className="tag">{KINDS[kind].label}</span> {KINDS[kind].hint}</p>}
      {kind && kind !== "data" && (
        <label>Model
          <select value={level} onChange={(e) => setLevel(e.target.value)}>
            {LEVELS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </label>
      )}
      <label className="check"><input type="checkbox" checked={notify} onChange={(e) => setNotify(e.target.checked)} /> Send the result to my notifications</label>
      {!isNew && routine.upcoming?.length > 0 && <p className="muted small-text">Next runs: {routine.upcoming.map(when).join(" · ")}</p>}
    </EditSheet>
  );
}
