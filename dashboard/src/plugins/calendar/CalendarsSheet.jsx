import { useState } from "react";
import { api } from "../../core/api.js";
import EditSheet from "../../core/EditSheet.jsx";
import Sheet from "../../core/Sheet.jsx";

// Noggin's own calendars: add one, or tap one to rename, recolour or delete it. Google's calendars
// and subscriptions are changed where they come from.
export default function CalendarsSheet({ cals, onClose, onChanged }) {
  const [editing, setEditing] = useState(null); // a calendar, or {} for a new one
  return (
    <>
      <Sheet title="Your calendars" onClose={onClose}>
        <ul className="list cal-list">
          {cals.map((c) => (
            <li key={c.id}>
              <button type="button" className="linklike" onClick={() => setEditing(c)}>
                <i style={{ background: c.color }} /><span>{c.name}</span>
                {c.default && <span className="muted small-text">new events go here</span>}
              </button>
            </li>
          ))}
        </ul>
        <button type="button" onClick={() => setEditing({})}>+ New calendar</button>
        <p className="muted small-text">These are kept in Noggin. Google calendars and subscriptions are set up in Settings.</p>
      </Sheet>
      {editing && <CalendarForm cal={editing} only={cals.length < 2} onClose={() => setEditing(null)} onChanged={onChanged} />}
    </>
  );
}

const COLORS = [["#0b7285", "Teal"], ["#1c7ed6", "Blue"], ["#7048e8", "Violet"], ["#862e9c", "Purple"], ["#c2255c", "Pink"],
  ["#e03131", "Red"], ["#e67700", "Orange"], ["#2f9e44", "Green"], ["#5c940d", "Olive"], ["#868e96", "Grey"]];

function CalendarForm({ cal, only, onClose, onChanged }) {
  const isNew = !cal.id;
  const [name, setName] = useState(cal.name || "");
  const [color, setColor] = useState(cal.color || "");
  const url = `/api/calendar/calendars/${encodeURIComponent(cal.id || "")}`;
  const done = () => { onChanged(); onClose(); };
  const colors = !color || COLORS.some(([c]) => c === color) ? COLORS : [[color, "Its colour now"], ...COLORS];

  return (
    <EditSheet title={isNew ? "New calendar" : "Edit calendar"} onClose={onClose} accent={color || undefined}
      saveLabel={isNew ? "Add calendar" : "Save"} canSave={!!name.trim() && (isNew || name !== cal.name || color !== cal.color)}
      onSave={async () => {
        if (isNew) await api("/api/calendar/calendars", { method: "POST", body: { name, color: color || null } });
        else await api(url, { method: "PATCH", body: { name, color } });
        done();
      }}
      onDelete={isNew || only ? null : async () => { await api(url, { method: "DELETE" }); done(); }}
      note={isNew ? null : only ? "This is your only calendar, so it can't be deleted." : "Deleting a calendar moves its events to your first one."}>
      <input placeholder="Name" aria-label="Name" value={name} onChange={(e) => setName(e.target.value)} required autoFocus={isNew} />
      <div className="swatches" role="radiogroup" aria-label="Colour">
        {colors.map(([c, label]) => (
          <button key={c} type="button" role="radio" aria-checked={c === color} aria-label={label} title={label}
            className={c === color ? "on" : ""} style={{ background: c }} onClick={() => setColor(c)} />
        ))}
      </div>
    </EditSheet>
  );
}
