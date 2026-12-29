import { useEffect, useState } from "react";
import { api } from "../../core/api.js";
import RichMarkdown from "../../core/RichMarkdown.jsx";
import EditSheet from "../../core/EditSheet.jsx";
import { Busy, Loading } from "../../core/Spinner.jsx";

const when = (iso) => new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });

export default function SkillsPanel({ version, onChange }) {
  const [items, setItems] = useState(null);
  const [suggested, setSuggested] = useState([]);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(null); // a skill, {} for a new one, or null
  const [open, setOpen] = useState({});
  const [look, setLook] = useState(null); // whether Noggin looks back for habits, and the last look
  const [looking, setLooking] = useState(false);

  const load = () => {
    api("/api/skills").then((d) => { setItems(d); setError(""); }).catch((e) => setError(e.message));
    api("/api/skills", { params: { status: "suggested" } }).then(setSuggested).catch(() => setSuggested([]));
    api("/api/skills/lookback/status").then(setLook).catch(() => setLook(null));
  };
  useEffect(load, [version]);
  const saved = () => { setEditing(null); load(); onChange(); };

  async function lookNow() {
    setLooking(true); setError("");
    try { await api("/api/skills/lookback/run", { method: "POST" }); load(); onChange(); }
    catch (e) { setError(e.message); }
    setLooking(false);
  }

  return (
    <div>
      <div className="row">
        <h2 className="tab-title">Skills</h2>
        <button className="small" onClick={() => setEditing({})}>New skill</button>
      </div>
      <p className="muted small-text explainer">
        Ways of doing things Noggin worked out with you, so it does them the same way next time. Ask it to "save
        that as my weekly review", then just say "do my weekly review". To run one on a schedule, add a routine that
        says "Follow the skill Weekly review".
      </p>
      <LookBack look={look} looking={looking} onLook={lookNow} />
      {error && <p className="error">{error}</p>}

      {suggested.length > 0 && (
        <div className="card suggestions">
          <h3>Suggested for you</h3>
          <p className="muted small-text">Noggin noticed you do these. Keep the ones you'll want again.</p>
          <ul className="list skills">
            {suggested.map((s) => <Suggested key={s.id} s={s} onEdit={() => setEditing({ ...s, keep: true })} onDone={saved} />)}
          </ul>
        </div>
      )}

      {!items && !error && <Loading />}
      {items && items.length === 0 && <p className="muted">No skills yet. Ask Noggin to save one, or add it here.</p>}
      <ul className="list skills">
        {items?.map((s) => (
          <li key={s.id}>
            <div className="row">
              <span>
                <button className="linkish skill-name" onClick={() => setOpen((o) => ({ ...o, [s.id]: !o[s.id] }))}
                  aria-expanded={!!open[s.id]}>{open[s.id] ? "▾" : "▸"} <b>{s.name}</b></button>
                {s.use_when && <><br /><span className="muted small-text">{s.use_when}</span></>}
                <br />
                <span className="muted small-text">
                  {s.uses ? `Used ${s.uses} time${s.uses === 1 ? "" : "s"}, last ${when(s.last_used)}` : "Not used yet"}
                  {s.source === "owner" ? " · added by you" : s.source === "suggested" ? " · suggested" : " · saved by Noggin"}
                </span>
              </span>
              <button className="small ghost" onClick={() => setEditing(s)}>Edit</button>
            </div>
            {open[s.id] && <div className="skill-steps"><RichMarkdown text={s.steps} /></div>}
          </li>
        ))}
      </ul>
      {editing && <SkillForm skill={editing} onClose={() => setEditing(null)} onSaved={saved} />}
    </div>
  );
}

// One line on looking back over past chats, captures and routines, with a button to look now.
function LookBack({ look, looking, onLook }) {
  if (!look) return null;
  const last = look.last;
  const day = (iso) => new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  let said = "Noggin hasn't looked back over what you've done yet.";
  if (last?.error) said = `The last look, ${day(last.at)}, didn't finish: ${last.error}`;
  else if (last) {
    said = `Last looked back ${day(last.at)}, over ${last.days} days: `
      + (last.suggested?.length ? `suggested ${last.suggested.join(", ")}.`
        : last.habits ? `found ${last.habits} thing${last.habits === 1 ? "" : "s"} you do often, nothing new to suggest.`
          : "nothing you do again and again yet.");
  }
  return (
    <p className="muted small-text lookback">
      {said} {look.enabled ? `It looks again every ${look.every_days} days.` : "Looking back is off (Settings)."}
      <button className="ghost small" disabled={looking} onClick={onLook}>{looking ? <Busy>Looking…</Busy> : "Look for skills"}</button>
    </p>
  );
}

function Suggested({ s, onEdit, onDone }) {
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");
  async function decide(action) {
    setBusy(true); setError("");
    try { await api(`/api/skills/${s.id}/${action}`, { method: "POST" }); onDone(); }
    catch (e) { setError(e.message); setBusy(false); }
  }
  return (
    <li>
      <button className="linkish skill-name" onClick={() => setOpen(!open)} aria-expanded={open}>{open ? "▾" : "▸"} <b>{s.name}</b></button>
      {s.use_when && <div className="muted small-text">{s.use_when}</div>}
      {s.why && <div className="skill-why small-text">{s.why}</div>}
      {open && <div className="skill-steps"><RichMarkdown text={s.steps} /></div>}
      <div className="suggestion-actions">
        {s.chat_title && <span className="muted small-text">From “{s.chat_title}”</span>}
        <button className="small" disabled={busy} onClick={() => decide("keep")}>Keep</button>
        <button className="ghost small" disabled={busy} onClick={onEdit}>Edit</button>
        <button className="ghost small" disabled={busy} onClick={() => decide("skip")}>Skip</button>
      </div>
      {error && <div className="error small-text">{error}</div>}
    </li>
  );
}

function SkillForm({ skill, onClose, onSaved }) {
  const isNew = !skill.id;
  const [name, setName] = useState(skill.name || "");
  const [useWhen, setUseWhen] = useState(skill.use_when || "");
  const [steps, setSteps] = useState(skill.steps || "");

  async function save() {
    const body = { name, when: useWhen, steps };
    if (skill.keep) await api(`/api/skills/${skill.id}/keep`, { method: "POST", body });
    else await api(isNew ? "/api/skills" : `/api/skills/${skill.id}`, { method: isNew ? "POST" : "PUT", body });
    onSaved();
  }

  async function remove() {
    await api(`/api/skills/${skill.id}`, { method: "DELETE" });
    onSaved();
  }

  return (
    <EditSheet title={skill.keep ? "Keep suggested skill" : isNew ? "New skill" : "Edit skill"} onClose={onClose}
      onSave={save} onDelete={!isNew && !skill.keep ? remove : null} canSave={!!name.trim() && !!steps.trim() && (isNew || skill.keep || name !== skill.name || useWhen !== (skill.use_when || "") || steps !== skill.steps)}
      saveLabel={skill.keep ? "Keep skill" : isNew ? "Add skill" : "Save"}>
      <input placeholder="Name, e.g. Weekly review" aria-label="Name" value={name} onChange={(e) => setName(e.target.value)} required autoFocus={isNew} />
      <label>When to use it
        <input value={useWhen} onChange={(e) => setUseWhen(e.target.value)} placeholder="e.g. When I ask for a weekly review or to plan my week" />
      </label>
      <label>Steps <span className="muted">(Markdown; a numbered list works best)</span>
        <textarea rows={10} className="mono" value={steps} onChange={(e) => setSteps(e.target.value)} required
          placeholder={"1. List my overdue tasks (tasks_list).\n2. Sum up this week's spending (money_summary).\n3. Write three lines: what went well, what slipped, the top three for next week."} />
      </label>
    </EditSheet>
  );
}
