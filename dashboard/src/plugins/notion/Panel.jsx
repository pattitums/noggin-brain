import { useEffect, useState } from "react";
import { cachedGet, sendOrQueue } from "../../core/cache.js";
import EditSheet from "../../core/EditSheet.jsx";
import OfflineNote from "../../core/OfflineNote.jsx";

const EDITABLE = ["title", "rich_text", "select", "status", "multi_select", "date", "number", "checkbox", "url", "email", "phone_number"];
const PLAIN_DATE = /^\d{4}-\d{2}-\d{2}$/;
const PICK = ["status", "select", "multi_select"]; // shown as dropdowns of the database's options

export default function NotionPanel({ version, onChange }) {
  const [dbs, setDbs] = useState([]);
  const [current, setCurrent] = useState("");
  const [rows, setRows] = useState([]);
  const [values, setValues] = useState({});
  const [editing, setEditing] = useState(null); // { id, start, values } while a row's edit form is open
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");
  const [savedAt, setSavedAt] = useState(null); // set while showing an offline copy

  // Both the database list and each database's rows are kept in this browser for offline reading.
  useEffect(() => {
    cachedGet("/api/notion/databases").then(({ data }) => { setDbs(data); if (!current && data[0]) setCurrent(data[0].label); })
      .catch((e) => setError(e.message));
  }, [version]);

  useEffect(() => {
    if (!current) return;
    cachedGet(`/api/notion/databases/${encodeURIComponent(current)}/rows`)
      .then((r) => { setRows(r.data); setSavedAt(r.offline ? r.savedAt : null); setError(""); })
      .catch((e) => { setRows([]); setSavedAt(null); setError(`${e.message}. No offline copy of ${current} yet: open it once while online.`); });
  }, [current, version]);

  useEffect(() => { setEditing(null); setMsg(""); }, [current]);

  const db = dbs.find((d) => d.label === current);
  // Properties in the order set in NOTION_COLUMNS, the rest after; without it, the title comes first.
  const order = db?.columns || [];
  const rank = ([name, p]) => { const i = order.indexOf(name); return i >= 0 ? i : order.length + (p.type === "title" ? 0 : 1); };
  const all = Object.entries(db?.schema || {}).sort((a, b) => rank(a) - rank(b));
  const props = Object.fromEntries(all);
  const schema = all.filter(([, p]) => EDITABLE.includes(p.type));
  const titleProp = all.find(([, p]) => p.type === "title")?.[0];
  // Readable columns (formulas and rollups included, relations left out): every listed one, or the first six.
  const readable = all.filter(([, p]) => !["relation", "files", "people"].includes(p.type)).map(([name]) => name);
  const cols = readable.slice(0, Math.max(6, order.filter((n) => props[n]).length));
  const rowsPath = `/api/notion/databases/${encodeURIComponent(current)}/rows`;
  const editRow = editing && rows.find((r) => r.id === editing.id);
  const titleOf = (r) => show(r.properties[titleProp ?? cols[0]]) || "row";

  async function add(e) {
    e.preventDefault();
    try {
      const title = values[titleProp] || Object.values(values).find((v) => typeof v === "string" && v) || "row";
      const { queued } = await sendOrQueue(rowsPath, { method: "POST", body: { values } }, `${current}: ${title}`);
      setValues({}); setError("");
      setMsg(queued ? "You're offline. The row will be added when you're back online." : "Added.");
      onChange();
    } catch (err) { setError(err.message); }
  }

  // Send only the changed properties. The table shows the change at once and goes back if Notion refuses it.
  // Throws on failure, so the edit pop-up can show why and stay open.
  async function saveRow(row, changes) {
    if (!Object.keys(changes).length) { setEditing(null); return; }
    const before = row.properties;
    const after = { ...before };
    for (const [name, v] of Object.entries(changes)) after[name] = fromInput(props[name], v);
    setRows((rs) => rs.map((r) => (r.id === row.id ? { ...r, properties: after } : r)));
    try {
      const { queued } = await sendOrQueue(`${rowsPath}/${encodeURIComponent(row.id)}`,
        { method: "PATCH", body: { values: changes } }, `${current}: ${titleOf(row)} (${Object.keys(changes).join(", ")})`);
      setEditing(null); setError("");
      setMsg(queued ? "You're offline. The change will be sent when you're back online." : `Saved ${titleOf({ properties: after })}.`);
      if (!queued) onChange();
    } catch (err) {
      setRows((rs) => rs.map((r) => (r.id === row.id ? { ...r, properties: before } : r)));
      throw new Error(`Couldn't save: ${err.message}`);
    }
  }
  // A change right in the table shows its error above the table.
  const save = (row, changes) => saveRow(row, changes).catch((e) => setError(e.message));

  async function deleteRow(row) {
    const { queued } = await sendOrQueue(`${rowsPath}/${encodeURIComponent(row.id)}`, { method: "DELETE" }, `${current}: delete ${titleOf(row)}`);
    setRows((rs) => rs.filter((r) => r.id !== row.id));
    setEditing(null); setError("");
    setMsg(queued ? "You're offline. The row will be deleted when you're back online."
      : `Deleted ${titleOf(row)}. It's in Notion's trash for 30 days, and Undo is under Changes.`);
    if (!queued) onChange();
  }

  function openEdit(row) {
    const start = Object.fromEntries(schema.map(([name, p]) => [name, toInput(p, row.properties[name])]));
    setEditing({ id: row.id, start, values: start });
    setMsg("");
  }

  const editChanges = editing ? Object.fromEntries(Object.entries(editing.values).filter(([k, v]) => v !== editing.start[k])) : {};

  // The title opens the row's edit form. Status, option, checkbox and single-date cells change right in the table.
  function cell(row, name) {
    const v = row.properties[name];
    const p = props[name] || {};
    if (name === (titleProp ?? cols[0])) return <button type="button" className="link" title="Edit this row" onClick={() => openEdit(row)}>{show(v) || "(untitled)"}</button>;
    const label = `${name} for ${titleOf(row)}`;
    if (PICK.includes(p.type) && p.options && !(Array.isArray(v) && v.length > 1)) {
      const cur = Array.isArray(v) ? v[0] ?? "" : v ?? "";
      return <select className="cell-edit" aria-label={label} value={cur} onChange={(e) => save(row, { [name]: e.target.value })}>
        {p.type !== "status" && <option value="" />}
        {cur && !p.options.includes(cur) && <option>{cur}</option>}
        {p.options.map((o) => <option key={o}>{o}</option>)}
      </select>;
    }
    if (p.type === "checkbox") {
      return <input type="checkbox" className="cell-check" aria-label={label} checked={!!v} onChange={(e) => save(row, { [name]: e.target.checked })} />;
    }
    if (p.type === "date" && (!v || PLAIN_DATE.test(v))) {
      return <input type="date" className="cell-edit" aria-label={label} value={v || ""} onChange={(e) => save(row, { [name]: e.target.value })} />;
    }
    return show(v);
  }

  if (!dbs.length) return <p className="muted">{error || "No Notion databases configured. Set NOTION_DATABASES in .env."}</p>;

  return (
    <div>
      <div className="row">
        <h2 className="tab-title">Notion</h2>
        <select value={current} onChange={(e) => setCurrent(e.target.value)}>
          {dbs.map((d) => <option key={d.label}>{d.label}</option>)}
        </select>
      </div>
      {error && <p className="error">{error}</p>}
      {msg && <p className="ok-text">{msg}</p>}
      <OfflineNote savedAt={savedAt} what={current} />

      <h3>Add to {current}</h3>
      <form className="grid notion-add" onSubmit={add}>
        {schema.map(([name, p]) => <Field key={name} name={name} prop={p} value={values[name] ?? ""}
          onChange={(v) => setValues({ ...values, [name]: v })} />)}
        <button>Add row</button>
      </form>

      <div className="table-wrap">
        <table className="notion-rows">
          <thead><tr>{cols.map((c) => <th key={c}>{c}</th>)}</tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} className={editing?.id === r.id ? "editing" : ""}>
                {cols.map((c) => <td key={c}>{cell(r, c)}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted small-text">Change an option, tick or date right in the table. Tap a row's name to edit all of it or delete it.</p>

      {editRow && (
        <EditSheet title={`Edit ${titleOf(editRow)}`} onClose={() => setEditing(null)}
          onSave={() => saveRow(editRow, editChanges)} onDelete={() => deleteRow(editRow)} canSave={Object.keys(editChanges).length > 0}
          note={<>Only the fields you change are sent. Leave a field empty to clear it.
            {editRow.url && <> <a href={editRow.url} target="_blank" rel="noreferrer">Open in Notion</a></>}</>}>
          {schema.map(([name, p]) => <Field key={name} name={name} prop={p} value={editing.values[name]}
            onChange={(v) => setEditing({ ...editing, values: { ...editing.values, [name]: v } })} />)}
        </EditSheet>
      )}

    </div>
  );
}

function show(v) {
  if (Array.isArray(v)) return v.join(", ");
  if (v === true) return "✓";
  return v ?? "";
}

// A row's shown value as a form value, and back.
function toInput(prop, v) {
  if (prop.type === "checkbox") return !!v;
  if (v == null) return "";
  if (Array.isArray(v)) return v.join(", ");
  if (prop.type === "date") return String(v).replace(" → ", "/");
  return String(v);
}

function fromInput(prop, v) {
  if (!prop) return v;
  if (prop.type === "multi_select") return String(v).split(",").map((s) => s.trim()).filter(Boolean);
  if (prop.type === "date") return v ? String(v).replace("/", " → ") : null;
  if (prop.type === "number") return v === "" ? null : Number(v);
  return v === "" ? null : v;
}

function Field({ name, prop, value, onChange }) {
  // Options become a dropdown. A row tagged with several options keeps them as one choice, so nothing is lost.
  if (prop.options && PICK.includes(prop.type)) {
    return <label>{name}<select value={value} onChange={(e) => onChange(e.target.value)}>
      {prop.type !== "status" && <option value="" />}{value && !prop.options.includes(value) && <option>{value}</option>}
      {prop.options.map((o) => <option key={o}>{o}</option>)}</select></label>;
  }
  if (prop.type === "checkbox") return <label className="check"><input type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked)} />{name}</label>;
  // A date with a time or an end date stays as text ("2026-12-01/2026-12-31") so nothing is lost.
  const type = prop.type === "date" ? (!value || PLAIN_DATE.test(value) ? "date" : "text")
    : { number: "number", url: "url", email: "email" }[prop.type] || "text";
  const ph = prop.type === "multi_select" ? "Comma-separated" : prop.type === "date" ? "YYYY-MM-DD or start/end" : "";
  return <label>{name}<input type={type} step={prop.type === "number" ? "any" : undefined} value={value} placeholder={ph}
    onChange={(e) => onChange(e.target.value)} required={prop.type === "title"} /></label>;
}
