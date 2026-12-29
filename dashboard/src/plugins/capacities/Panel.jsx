import { useState } from "react";
import { api } from "../../core/api.js";
import MarkdownHelp from "../../core/MarkdownHelp.jsx";
import * as offline from "../../core/offline.js";
import LinkField from "../../core/LinkField.jsx";
import RichMarkdown from "../../core/RichMarkdown.jsx";

const when = (iso) => new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

export default function CapacitiesPanel({ onChange }) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState(null);
  const [offlineHits, setOfflineHits] = useState(false);
  const [open, setOpen] = useState(null);
  const [note, setNote] = useState("");
  const [preview, setPreview] = useState(false);
  const [link, setLink] = useState({ url: "", note: "" });
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(() => offline.listNotes("capacities"));

  const run = (fn) => async (e) => {
    e?.preventDefault();
    setError(""); setMsg("");
    try { await fn(); } catch (err) { setError(err.message); }
  };

  async function search(e) {
    e?.preventDefault();
    setError("");
    try {
      setResults(await api("/api/capacities/search", { params: { q } }));
      setOfflineHits(false);
    } catch (err) {
      // Backend or Capacities unreachable: search the copies kept in this browser.
      setResults(offline.searchNotes("capacities", q).map((n) => ({ id: n.id, title: n.title, structureId: n.type })));
      setOfflineHits(true);
      setError(`Couldn't reach Capacities (${err.message}). Showing notes saved for offline reading.`);
    }
  }

  async function openNote(r) {
    setError("");
    try {
      const got = await api(`/api/capacities/objects/${r.id}`);
      const n = { id: r.id, title: r.title || r.id, type: r.structureId, markdown: got.markdown };
      offline.saveNote("capacities", n);
      setSaved(offline.listNotes("capacities"));
      setOpen({ ...n, offline: false });
    } catch (err) {
      const copy = offline.getNote("capacities", r.id);
      if (copy) setOpen({ ...copy, offline: true });
      else setError(`Couldn't open this note (${err.message}), and there's no offline copy yet.`);
    }
  }

  return (
    <div>
      <h2 className="tab-title">Capacities</h2>
      {error && <p className="error">{error}</p>}
      {msg && <p className="ok-text">{msg}</p>}

      <form className="inline" onSubmit={search}>
        <input value={q} placeholder="Search notes" onChange={(e) => setQ(e.target.value)} />
        <button disabled={!q}>Search</button>
      </form>

      {open ? (
        <div className="reader">
          <div className="row">
            <b>{open.title}</b>
            <button className="ghost small" onClick={() => setOpen(null)}>Close</button>
          </div>
          {open.offline
            ? <p className="offline-note">Offline copy from {when(open.savedAt)}. It may be out of date.</p>
            : <p className="muted small-text">Saved in this browser for offline reading.</p>}
          <RichMarkdown text={open.markdown} images />
        </div>
      ) : (
        <>
          {results && (
            <ul className="list">
              {results.map((r) => (
                <li key={r.id}>
                  <button className="link" onClick={() => openNote(r)}>{r.title || r.id}</button>
                  {offlineHits && <span className="tag">offline</span>}
                </li>
              ))}
              {results.length === 0 && <li className="muted">No notes match.</li>}
            </ul>
          )}
          {!results && saved.length > 0 && (
            <>
              <div className="row">
                <h3>Available offline ({saved.length})</h3>
                <button className="ghost small" title="Remove the copies kept in this browser"
                  onClick={() => { offline.forget("capacities"); setSaved([]); }}>Clear</button>
              </div>
              <ul className="list compact">
                {saved.slice(0, 8).map((n) => (
                  <li key={n.key}>
                    <button className="link" onClick={() => openNote({ id: n.id, title: n.title, structureId: n.type })}>{n.title}</button>
                    <span className="muted"> · opened {when(n.savedAt)}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}

      <div className="row">
        <h3>Add to today's daily note</h3>
        <span>
          <button type="button" className="ghost small" onClick={() => setPreview(!preview)} disabled={!note}>
            {preview ? "Edit" : "Preview"}
          </button>
          <MarkdownHelp />
        </span>
      </div>
      <p className="muted small-text explainer">Added at the end of today's daily note, starting with <b>Note:</b> so you can tell it came from here.</p>
      <form onSubmit={run(async () => { await api("/api/capacities/daily-note", { method: "POST", body: { markdown: note } }); setNote(""); setPreview(false); setMsg("Added to today's daily note."); onChange(); })}>
        {preview && note
          ? <div className="reader"><RichMarkdown text={note} images /></div>
          : <LinkField rows={4} value={note} placeholder="Write in Markdown: **bold**, - lists, [[ to link a note, page or task" onValue={setNote} />}
        <button disabled={!note}>Add note</button>
      </form>

      <h3>Save a link</h3>
      <p className="muted small-text explainer">
        Saved as a <b>Weblink</b> object in your Capacities space: open <b>Weblinks</b> in Capacities' left sidebar to find it.
        Your note is saved with the link.
      </p>
      <form className="grid" onSubmit={run(async () => { await api("/api/capacities/weblinks", { method: "POST", body: link }); setLink({ url: "", note: "" }); setMsg("Link saved to Weblinks in Capacities."); onChange(); })}>
        <input type="url" placeholder="https://…" value={link.url} onChange={(e) => setLink({ ...link, url: e.target.value })} required />
        <input placeholder="Note (optional)" value={link.note} onChange={(e) => setLink({ ...link, note: e.target.value })} />
        <button>Save link</button>
      </form>
    </div>
  );
}
