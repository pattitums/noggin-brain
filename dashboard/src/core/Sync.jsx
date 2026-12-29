import { useEffect, useState } from "react";
import { api } from "./api.js";
import { Busy } from "./Spinner.jsx";
import { when as whenAt } from "./format.js";

// The Memory tab's "Kept in step" section: built-ins synced both ways with outside services
// (core/twoway.py), with Sync now, and the conflicts where both sides changed the same item.
// Shows nothing while no plugin syncs anything.

const WHO = { local: "Your change in Noggin won (it was newer).", remote: "The change from {name} won (it was newer).",
  failed: "{name} refused this change." };

function show(v) {
  if (v == null || v === "" || (Array.isArray(v) && !v.length)) return "none";
  if (Array.isArray(v)) return v.join(", ");
  if (typeof v === "boolean") return v ? "yes" : "no";
  return String(v);
}

// What differs between the two versions, in a line: "title: Call mum → Call mum today".
function differences(lost, kept) {
  if (!lost || !kept) return lost ? "" : "It was finished or deleted there.";
  return Object.keys({ ...lost, ...kept })
    .filter((k) => k !== "updated" && JSON.stringify(lost[k] ?? null) !== JSON.stringify(kept[k] ?? null))
    .map((k) => `${k}: ${show(lost[k])} → ${show(kept[k])}`)
    .join(" · ");
}

export default function SyncStatus({ version, onChange }) {
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const refresh = () => api("/api/sync").then(setData).catch(() => setData(null));
  useEffect(() => { refresh(); }, [version]);

  async function act(key, fn) {
    setBusy(key); setError("");
    try {
      await fn();
      await refresh();
      onChange?.();
    } catch (e) {
      setError(e.message);
    }
    setBusy("");
  }

  if (!data?.connections?.length) return null;
  const nameOf = (c) => data.connections.find((x) => x.connector === c.connector)?.name || c.connector;
  return (
    <>
      <h3>Kept in step</h3>
      <ul className="list compact">
        {data.connections.map((c) => (
          <li key={`${c.connector}:${c.kind}`}>
            <span><b>{c.kind[0].toUpperCase() + c.kind.slice(1)}</b> with {c.name}</span>
            <span className="muted small-text">
              {" "}
              {c.on
                ? `· both ways every ${c.every_minutes} min · ${c.linked} paired${c.waiting ? ` · ${c.waiting} waiting to go out` : ""}`
                : `· off: ${c.why}`}
              {c.last_run && ` · last: ${c.last_run.result} (${whenAt(c.last_run.at)})`}
            </span>
            {c.on && c.job && (
              <button className="ghost small" disabled={!!busy}
                onClick={() => act(c.job, () => api(`/api/jobs/${c.job}/run`, { method: "POST" }))}>
                {busy === c.job ? <Busy>Syncing…</Busy> : "Sync now"}
              </button>
            )}
          </li>
        ))}
      </ul>
      {data.conflicts.length > 0 && (
        <>
          <p className="muted small-text">Both sides changed these at about the same time. The newer change was kept; put
            the other one back if it was the one you wanted.</p>
          <ul className="list compact change-list">
            {data.conflicts.map((c) => (
              <li key={c.id} className="change">
                <span>{c.title}</span>
                <span className="muted small-text">
                  {" "}{(WHO[c.winner] || "").replace("{name}", nameOf(c))}
                  {c.winner === "failed" ? ` ${c.note.replace(/^.*?refused it: /, "")}` : ` ${differences(c.lost, c.kept)}`}
                  {` · ${whenAt(c.created_at)}`}
                </span>
                <span className="changes-actions">
                <button className="ghost small" disabled={!!busy}
                  onClick={() => act(`u${c.id}`, () => api(`/api/sync/conflicts/${c.id}/undo`, { method: "POST" }))}>
                  {c.winner === "failed" ? "Try again" : "Put the other back"}
                </button>
                <button className="ghost small" disabled={!!busy}
                  onClick={() => act(`d${c.id}`, () => api(`/api/sync/conflicts/${c.id}/dismiss`, { method: "POST" }))}>
                  {c.winner === "failed" ? "Drop it" : "Keep this"}
                </button>
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
      {error && <p className="error small-text">{error}</p>}
    </>
  );
}
