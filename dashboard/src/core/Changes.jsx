import { useEffect, useState } from "react";
import { api } from "./api.js";
import { when as whenAt } from "./format.js";

// What each status means to you, shown beside a change.
const STATUS = {
  pending: "Waiting for your OK",
  done: "Done",
  failed: "Didn't go through",
  cancelled: "Cancelled",
  expired: "Not confirmed in time",
  undone: "Undone",
};

// Changes the brain made (see core/changes.py), grouped by space, as the routes take them.
async function act(action, items) {
  const bySpace = {};
  items.forEach((c) => { (bySpace[c.space] ||= []).push(c.id); });
  const out = await Promise.all(Object.entries(bySpace).map(([space, ids]) =>
    api(`/api/brain/changes/${action}`, { method: "POST", body: { ids, space }, space })));
  return out.flat();
}

async function load(refs) {
  const bySpace = {};
  refs.forEach((c) => { (bySpace[c.space] ||= []).push(c.id); });
  const out = await Promise.all(Object.entries(bySpace).map(([space, ids]) =>
    api("/api/brain/changes", { params: { ids: ids.join(","), space }, space })));
  return out.flat();
}

// Under a brain reply: changes waiting for your OK (Confirm or Cancel) and changes you can undo.
// `changes` is either the full list from a finished reply or {space, id} refs from a reopened chat.
export function ReplyChanges({ changes, onChange }) {
  const [items, setItems] = useState(() => (changes || []).filter((c) => c.summary));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (changes?.length && !changes[0].summary) load(changes).then(setItems).catch(() => setItems([]));
  }, [changes]);

  async function run(action, list) {
    setBusy(true); setError("");
    try {
      const updated = await act(action, list);
      setItems((now) => now.map((c) => updated.find((u) => u.id === c.id && u.space === c.space) || c));
      const failed = updated.filter((u) => u.error || u.status === "failed");
      if (failed.length) setError(failed.map((u) => `${u.summary}: ${u.error}`).join(" · "));
      onChange?.();
    } catch (e) {
      setError(e.message);
    }
    setBusy(false);
  }

  const pending = items.filter((c) => c.status === "pending");
  const undoable = items.filter((c) => c.can_undo);
  if (!items.length) return null;
  return (
    <div className="changes">
      {pending.length > 0 && (
        <div className="changes-ok" role="alert">
          <b>Waiting for your OK</b>
          <ul>{pending.map((c) => <li key={`${c.space}:${c.id}`}>{c.summary}</li>)}</ul>
          <div className="changes-actions">
            <button className="small" disabled={busy} onClick={() => run("confirm", pending)}>
              {pending.length > 1 ? `Confirm all ${pending.length}` : "Confirm"}
            </button>
            <button className="ghost small" disabled={busy} onClick={() => run("cancel", pending)}>Cancel</button>
          </div>
        </div>
      )}
      <ChangeList items={items.filter((c) => c.status !== "pending")} busy={busy} onUndo={(c) => run("undo", [c])} />
      {undoable.length > 1 && (
        <button className="ghost small" disabled={busy} onClick={() => run("undo", undoable)}>Undo all {undoable.length}</button>
      )}
      {error && <p className="error small-text">{error}</p>}
    </div>
  );
}

function ChangeList({ items, busy, onUndo, showWhen }) {
  if (!items.length) return null;
  return (
    <ul className="list compact change-list">
      {items.map((c) => (
        <li key={`${c.space}:${c.id}`} className={`change ${c.status}`}>
          <span>{c.summary}</span>
          <span className="muted small-text">
            {" "}{STATUS[c.status] || c.status}{c.via && c.via !== "Brain" ? ` · ${c.via}` : ""}
            {showWhen && ` · ${whenAt(c.created_at)}`}
            {c.status === "done" && !c.can_undo && " · can't be undone here"}
          </span>
          {c.can_undo && <button className="ghost small" disabled={busy} onClick={() => onUndo(c)}>Undo</button>}
        </li>
      ))}
    </ul>
  );
}

// The Memory tab's list of everything the brain (or a Claude app) changed lately, with Undo,
// and anything still waiting for your OK.
export function RecentChanges({ version, onChange }) {
  const [items, setItems] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const refresh = () => api("/api/brain/changes", { params: { limit: 20 } }).then(setItems).catch(() => setItems([]));
  useEffect(() => { refresh(); }, [version]);

  async function run(action, list) {
    setBusy(true); setError("");
    try {
      const updated = await act(action, list);
      const failed = updated.filter((u) => u.error || u.status === "failed");
      if (failed.length) setError(failed.map((u) => `${u.summary}: ${u.error}`).join(" · "));
      await refresh();
      onChange?.();
    } catch (e) {
      setError(e.message);
    }
    setBusy(false);
  }

  const pending = items.filter((c) => c.status === "pending");
  return (
    <>
      <h3>Changes by the brain</h3>
      {items.length === 0 && <p className="muted small-text">Nothing yet. Changes the brain makes show here, with Undo.</p>}
      {pending.length > 0 && (
        <div className="changes-ok">
          <b>Waiting for your OK</b>
          <ul>{pending.map((c) => <li key={c.id}>{c.summary}</li>)}</ul>
          <div className="changes-actions">
            <button className="small" disabled={busy} onClick={() => run("confirm", pending)}>Confirm</button>
            <button className="ghost small" disabled={busy} onClick={() => run("cancel", pending)}>Cancel</button>
          </div>
        </div>
      )}
      <ChangeList items={items.filter((c) => c.status !== "pending")} busy={busy} showWhen onUndo={(c) => run("undo", [c])} />
      {error && <p className="error small-text">{error}</p>}
    </>
  );
}
