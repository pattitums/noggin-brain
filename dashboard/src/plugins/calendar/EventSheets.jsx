import { useState } from "react";
import { api } from "../../core/api.js";
import RichMarkdown from "../../core/RichMarkdown.jsx";
import EditSheet from "../../core/EditSheet.jsx";
import Sheet from "../../core/Sheet.jsx";
import { addDays, dayKey, fromKey, localInput, whenLabel } from "./dates.js";
import { Busy } from "../../core/Spinner.jsx";
import { readRepeat, reminderChoices, repeatChoices, writeRepeat } from "./repeat.js";

// Details of one event. Edit opens the edit pop-up (where Delete is too); subscriptions are read-only.
export function EventDetail({ ev, cals, onClose, onChanged }) {
  const sub = ev.source === "subscription";
  const [editing, setEditing] = useState(false);

  if (editing) return <EventForm ev={ev} cals={cals} onClose={onClose} onSaved={onChanged} />;

  return (
    <Sheet title={ev.title || "(no title)"} onClose={onClose} accent={ev.color}>
      <p className="ev-when">{whenLabel(ev)}</p>
      <p>
        <span className="cal-tag inline-tag" style={ev.color ? { color: `color-mix(in srgb, ${ev.color} 65%, var(--text))`, borderColor: ev.color } : undefined}>{ev.label}</span>
        <span className="muted small-text"> {sub ? "Subscribed calendar, read-only" : ev.source === "noggin" ? "Kept in Noggin" : ev.recurring ? "Repeating event" : "Google Calendar"}</span>
      </p>
      {ev.repeat_text && <p>🔁 {ev.repeat_text[0].toUpperCase() + ev.repeat_text.slice(1)}</p>}
      {ev.location && <p>📍 {ev.location}</p>}
      {ev.description && <div className="ev-desc"><RichMarkdown text={ev.description} /></div>}
      {ev.link && <p><a href={ev.link} target="_blank" rel="noreferrer">Open in Google Calendar ↗</a></p>}
      {!sub && (
        <div className="edit-actions">
          <span className="grow" />
          <button type="button" className="ghost" onClick={onClose}>Close</button>
          <button type="button" onClick={() => setEditing(true)}>Edit</button>
        </div>
      )}
    </Sheet>
  );
}

// Which events of a repeating one a change or a delete is for.
const SCOPES = [["this", "Only this one"], ["following", "This and later ones"], ["all", "All of them"]];

// Create an event (`start` is a Date) or edit one (`ev`, a normalized event). Repeats, reminders and
// notes are for events kept in Noggin; Google's keep theirs in Google Calendar.
export function EventForm({ ev, start, allDay: allDay0, cals, onClose, onSaved }) {
  const editing = !!ev;
  const s0 = editing ? ev.s : start || nextHour();
  const e0 = editing ? ev.e : new Date(s0.getTime() + 3600000);
  const isAllDay = editing ? ev.allDay : !!allDay0;
  // All-day ends are exclusive (an event on the 5th ends on the 6th); the form shows the last day instead.
  const lastDay = isAllDay ? addDays(e0, -1) : e0;
  const [form, setForm] = useState(() => ({
    title: ev?.title || "", location: ev?.location || "", description: ev?.description || "", allDay: isAllDay,
    start: localInput(s0), end: localInput(isAllDay && editing ? new Date(s0.getTime() + 3600000) : e0),
    startDate: dayKey(s0), endDate: dayKey(lastDay < s0 ? s0 : lastDay),
    remind: ev?.remind ?? "", repeat: readRepeat(ev?.repeat, ev?.repeat_text, s0),
  }));
  const [first] = useState(form);
  const [calendar, setCalendar] = useState(ev?.calendar || (cals.find((c) => c.default) || cals[0])?.id || "");
  const [scope, setScope] = useState("this");
  const [quick, setQuick] = useState("");
  const [quickBusy, setQuickBusy] = useState(false);
  const [quickError, setQuickError] = useState("");
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const setRepeat = (k) => (e) => setForm({ ...form, repeat: { ...form.repeat, [k]: e.target.value } });

  // Until the calendars have loaded, a new event goes to the default one, so it can't say what that one allows.
  const ours = editing ? ev.source === "noggin" : cals.find((c) => c.id === calendar)?.source === "noggin";
  const choices = editing ? cals.filter((c) => c.source === ev.source) : cals;
  const series = ours && editing && ev.recurring;
  const day = form.allDay ? fromKey(form.startDate || dayKey(s0)) : new Date(form.start || s0);
  const moved = JSON.stringify([form.allDay, form.start, form.end, form.startDate, form.endDate])
    !== JSON.stringify([first.allDay, first.start, first.end, first.startDate, first.endDate]);
  const repeatChanged = JSON.stringify(form.repeat) !== JSON.stringify(first.repeat);
  // One event can't have a repeat of its own, so changing it is for this and later ones at least.
  const which = series && repeatChanged && scope === "this" ? "following" : scope;

  async function send(body) {
    if (editing) await api(`/api/calendar/events/${encodeURIComponent(ev.id)}`, { method: "PATCH", body: { ...body, calendar: ev.calendar } });
    else await api("/api/calendar/events", { method: "POST", body: { ...body, calendar: calendar || null } });
    onSaved();
    onClose();
  }

  function times() {
    if (form.allDay) {
      const end = form.endDate < form.startDate ? form.startDate : form.endDate;
      return { start: form.startDate, end: dayKey(addDays(fromKey(end), 1)) };
    }
    return { start: form.start, end: form.end > form.start ? form.end : localInput(new Date(new Date(form.start).getTime() + 3600000)) };
  }

  function save() {
    const remind = form.remind === "" ? null : +form.remind;
    if (!editing) {
      return send({ title: form.title, location: form.location || null, ...times(),
        ...(ours ? { description: form.description || null, remind, repeat: form.repeat.every === "none" ? null : writeRepeat(form.repeat, day) } : {}) });
    }
    // Only what changed, so "All of them" doesn't copy this one's own title or time to the rest.
    const body = moved ? times() : {};
    for (const k of ["title", "location", "description"]) if (form[k] !== first[k]) body[k] = form[k];
    if (ours) {
      if (series) body.scope = which;
      if (form.remind !== first.remind) Object.assign(body, remind === null ? { default_remind: true } : { remind });
      if (repeatChanged) body.repeat = writeRepeat(form.repeat, day);
      if (calendar !== ev.calendar) body.to_calendar = calendar;
    }
    return send(body);
  }

  async function remove() {
    await api(`/api/calendar/events/${encodeURIComponent(ev.id)}`, { method: "DELETE",
      params: { calendar: ev.calendar, scope: series ? which : null } });
    onSaved();
    onClose();
  }

  async function sendQuick(e) {
    e.preventDefault();
    if (!quick) return;
    setQuickBusy(true); setQuickError("");
    try { await send({ quick }); } catch (err) { setQuickError(err.message); setQuickBusy(false); }
  }

  // Keep the length of the event when the start moves (as calendar apps do).
  function moveStart(e) {
    const v = e.target.value;
    const len = Math.max(15 * 60000, new Date(form.end) - new Date(form.start)) || 3600000;
    setForm({ ...form, start: v, end: v ? localInput(new Date(new Date(v).getTime() + len)) : form.end });
  }
  function moveStartDate(e) {
    const v = e.target.value;
    const len = Math.max(0, fromKey(form.endDate) - fromKey(form.startDate));
    setForm({ ...form, startDate: v, endDate: v ? dayKey(new Date(fromKey(v).getTime() + len)) : form.endDate });
  }

  return (
    <EditSheet title={editing ? "Edit event" : "New event"} onClose={onClose} onSave={save} onDelete={editing ? remove : null}
      saveLabel={editing ? "Save" : "Add event"} canSave={!!form.title.trim() && (!editing || JSON.stringify(form) !== JSON.stringify(first) || calendar !== ev.calendar)} busy={quickBusy} accent={ev?.color}
      deleteLabel={series && which !== "this" ? (which === "all" ? "Delete all" : "Delete these") : "Delete"}
      note={editing && !ours ? <>On {ev.label}{ev.recurring ? ". Save and Delete change only this occurrence; to change the whole series, open it in Google Calendar." : "."}</> : null}
      after={!editing && (
        <form className="inline quick" onSubmit={sendQuick}>
          <input value={quick} placeholder='Or type it: "Dentist Fri 3pm"' onChange={(e) => setQuick(e.target.value)} />
          <button className="ghost" disabled={!quick || quickBusy}>{quickBusy ? <Busy>Adding…</Busy> : "Add"}</button>
          {quickError && <p className="error">{quickError}</p>}
        </form>
      )}>
      {choices.length > 1 && (ours || !editing) && (
        <label>Calendar
          <select value={calendar} onChange={(e) => setCalendar(e.target.value)}>
            {choices.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </label>
      )}
      <input placeholder="Title" aria-label="Title" value={form.title} onChange={set("title")} required autoFocus={!editing} />
      <label className="check"><input type="checkbox" checked={form.allDay} onChange={set("allDay")} /> All day</label>
      {form.allDay ? (
        <div className="two">
          <label>From <input type="date" value={form.startDate} onChange={moveStartDate} required /></label>
          <label>To <input type="date" value={form.endDate} min={form.startDate} onChange={set("endDate")} required /></label>
        </div>
      ) : (
        <div className="two">
          <label>Starts <input type="datetime-local" value={form.start} onChange={moveStart} required /></label>
          <label>Ends <input type="datetime-local" value={form.end} min={form.start} onChange={set("end")} required /></label>
        </div>
      )}
      <input placeholder="Location (optional)" aria-label="Location" value={form.location} onChange={set("location")} />
      {ours && (
        <>
          <div className="two">
            <label>Repeat
              <select value={form.repeat.every} onChange={setRepeat("every")}>
                {repeatChoices(day).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
                {form.repeat.every === "last" && !repeatChoices(day).some(([id]) => id === "last") && <option value="last">Every month, last week</option>}
                {form.repeat.every === "nth" && !repeatChoices(day).some(([id]) => id === "nth") && <option value="nth">Every month, last week</option>}
              </select>
            </label>
            <label>Remind me
              <select value={form.remind} onChange={set("remind")}>
                {reminderChoices(form.allDay, form.remind).map(([v, label]) => <option key={v} value={v}>{label}</option>)}
              </select>
            </label>
          </div>
          {form.repeat.every === "custom" && (
            <label>How often
              <input placeholder="every mon, wed" value={form.repeat.words} onChange={setRepeat("words")} required />
              <span className="muted small-text">In plain words: every 3 days, every mon and thu, every 2 weeks on fri, every month on the last day.</span>
            </label>
          )}
          {form.repeat.every !== "none" && (
            <div className="two">
              <label>Stops repeating
                <select value={form.repeat.ends} onChange={setRepeat("ends")}>
                  <option value="never">Never</option><option value="on">On a date</option><option value="after">After a number of times</option>
                </select>
              </label>
              {form.repeat.ends === "on" && <label>Last day <input type="date" value={form.repeat.until} min={dayKey(day)} onChange={setRepeat("until")} required /></label>}
              {form.repeat.ends === "after" && <label>Times <input type="number" min="1" max="999" value={form.repeat.count} onChange={setRepeat("count")} required /></label>}
            </div>
          )}
          <textarea rows={2} placeholder="Notes (optional)" aria-label="Notes" value={form.description} onChange={set("description")} />
          {series && (
            <fieldset className="cal-scope">
              <legend>Change or delete</legend>
              {SCOPES.map(([id, label]) => (
                <label key={id} className="check">
                  <input type="radio" name="scope" checked={which === id} disabled={id === "this" && repeatChanged} onChange={() => setScope(id)} /> {label}
                </label>
              ))}
            </fieldset>
          )}
        </>
      )}
    </EditSheet>
  );
}

function nextHour() {
  const d = new Date();
  d.setMinutes(0, 0, 0);
  d.setHours(d.getHours() + 1);
  return d;
}
