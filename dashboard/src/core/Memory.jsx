import { useEffect, useState } from "react";
import { api } from "./api.js";
import { RecentChanges } from "./Changes.jsx";
import EditSheet from "./EditSheet.jsx";
import ReplyBox from "./ReplyBox.jsx";
import SyncStatus from "./Sync.jsx";
import { Busy } from "./Spinner.jsx";
import { when as whenAt } from "./format.js";

export default function Memory({ version, onChange }) {
  const [mems, setMems] = useState([]);
  const [activity, setActivity] = useState([]);
  const [text, setText] = useState("");
  const [kind, setKind] = useState("fact");
  const [q, setQ] = useState("");
  const [docs, setDocs] = useState([]);
  const [index, setIndex] = useState(null);
  const [indexing, setIndexing] = useState(false);
  const [mcp, setMcp] = useState(null);
  const [suggested, setSuggested] = useState([]);

  const load = () => {
    api("/api/brain/memories", { params: { q: q || undefined } }).then(setMems).catch(() => {});
    api("/api/brain/activity").then(setActivity).catch(() => {});
    api("/api/brain/suggestions").then(setSuggested).catch(() => setSuggested([]));
    api("/api/brain/index").then(setIndex).catch(() => {});
    api("/api/mcp/status").then(setMcp).catch(() => setMcp(null));
    if (q) api("/api/brain/search", { params: { q, kinds: "document", limit: 8 } }).then((r) => setDocs(r.documents || [])).catch(() => setDocs([]));
    else setDocs([]);
  };
  useEffect(load, [version, q]);
  // Claude apps and other devices add memories too: reload when you come back to this tab or window.
  useEffect(() => {
    const again = () => { if (document.visibilityState === "visible") load(); };
    window.addEventListener("focus", again);
    document.addEventListener("visibilitychange", again);
    return () => { window.removeEventListener("focus", again); document.removeEventListener("visibilitychange", again); };
  });

  async function indexNow() {
    setIndexing(true);
    try { setIndex(await api("/api/brain/index/run", { method: "POST" })); } catch { /* status shows the error */ }
    setIndexing(false);
    load();
  }

  async function add(e) {
    e.preventDefault();
    await api("/api/brain/memories", { method: "POST", body: { text, kind } });
    setText(""); onChange();
  }

  return (
    <div>
      <h2>What the brain remembers</h2>
      <form className="inline memory-add" onSubmit={add}>
        <select value={kind} onChange={(e) => setKind(e.target.value)}>
          {["fact", "preference", "person", "project", "event"].map((k) => <option key={k}>{k}</option>)}
        </select>
        <input value={text} placeholder="Teach it something" onChange={(e) => setText(e.target.value)} />
        <button disabled={!text}>Save</button>
      </form>
      <Suggestions items={suggested} onChange={onChange} />
      <SearchStatus index={index} indexing={indexing} onIndex={indexNow} />
      <ClaudeApps mcp={mcp} />
      <input className="search" value={q} placeholder={index?.mode === "semantic" ? "Search memories by meaning" : "Filter memories"} onChange={(e) => setQ(e.target.value)} />
      <ul className="list">
        {mems.map((m) => <MemoryItem key={m.id} m={m} onChange={onChange} />)}
        {mems.length === 0 && <li className="muted">{q ? "No memories match." : "No memories yet."}</li>}
      </ul>

      {docs.length > 0 && (
        <>
          <h3>In your documents</h3>
          <ul className="list compact">
            {docs.map((d) => (
              <li key={d.id}>
                <span className="tag">{d.source}</span>{" "}
                {d.url ? <a href={d.url} target="_blank" rel="noreferrer">{d.title || "Untitled"}</a> : (d.title || "Untitled")}
                {d.snippet && <div className="muted small-text">{d.snippet}</div>}
              </li>
            ))}
          </ul>
        </>
      )}

      <RecentChanges version={version} onChange={onChange} />

      <SyncStatus version={version} onChange={onChange} />

      <h3>Recent activity</h3>
      <ul className="list compact">
        {activity.map((a) => <li key={a.id}><span className="tag">{a.source}</span> {a.summary}</li>)}
        {activity.length === 0 && <li className="muted">Nothing added through the app yet.</li>}
      </ul>
    </div>
  );
}

const KINDS = ["fact", "preference", "person", "project", "event"];

// One saved memory: edit it (or forget it) in the edit pop-up, or reply so the brain fixes it (and what
// it's about). Edits and forgets are listed under Changes, with Undo.
function MemoryItem({ m, onChange }) {
  const [mode, setMode] = useState(null); // null | "edit" | "reply"
  return (
    <li className="memory-item">
      <div className="memory-row">
        <span className="memory-text"><span className="tag">{m.kind}</span> {m.text}
          {m.match === "meaning" && <span className="muted small-text"> · similar meaning</span>}</span>
        <span className="memory-actions">
          <button className="ghost small" onClick={() => setMode("edit")}>Edit</button>
          <button className="ghost small" onClick={() => setMode(mode === "reply" ? null : "reply")}>Reply</button>
        </span>
      </div>
      {mode === "reply" && (
        <ReplyBox kind="memory" id={m.id} placeholder="Tell the brain what to change: “she moved to Cebu”"
          onChange={onChange} onClose={() => setMode(null)} />
      )}
      {mode === "edit" && (
        <MemoryEdit title="Edit memory" m={m} onClose={() => setMode(null)} deleteLabel="Forget"
          onSave={async (body) => { await api(`/api/brain/memories/${m.id}`, { method: "PATCH", body }); setMode(null); onChange(); }}
          onDelete={async () => { await api(`/api/brain/memories/${m.id}`, { method: "DELETE" }); setMode(null); onChange(); }}
          note="You can undo this under Changes." />
      )}
    </li>
  );
}

// The edit pop-up for a memory or a suggested one: its kind and text.
function MemoryEdit({ title, m, onClose, onSave, onDelete, deleteLabel, saveLabel = "Save", note, keepUnchanged = false }) {
  const [text, setText] = useState(m.text);
  const [kind, setKind] = useState(m.kind);
  const changed = text.trim() !== m.text || kind !== m.kind;
  return (
    <EditSheet title={title} onClose={onClose} onSave={() => onSave({ text: text.trim(), kind })} onDelete={onDelete}
      deleteLabel={deleteLabel} saveLabel={saveLabel} note={note} canSave={!!text.trim() && (changed || keepUnchanged)}>
      <label>Kind
        <select value={kind} onChange={(e) => setKind(e.target.value)}>
          {KINDS.map((k) => <option key={k}>{k}</option>)}
        </select>
      </label>
      <label>Memory<textarea rows={3} value={text} autoFocus onChange={(e) => setText(e.target.value)} /></label>
    </EditSheet>
  );
}

// Memories the brain suggested after chats: keep (as is or edited) or skip each one.
function Suggestions({ items, onChange }) {
  if (!items.length) return null;
  return (
    <div className="card suggestions">
      <h3>Suggested from your chats</h3>
      <p className="muted small-text">The brain picked these out of recent chats. Keep the ones worth remembering.</p>
      <ul className="list">
        {items.map((s) => <Suggestion key={s.id} s={s} onChange={onChange} />)}
      </ul>
    </div>
  );
}

function Suggestion({ s, onChange }) {
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function decide(action, body) {
    setBusy(true); setError("");
    try { await api(`/api/brain/suggestions/${s.id}/${action}`, { method: "POST", body }); onChange(); }
    catch (e) { setError(e.message); setBusy(false); }
  }
  return (
    <li>
      <span className="tag">{s.kind}</span> {s.text}
      <div className="suggestion-actions">
        {s.chat_title && <span className="muted small-text">From “{s.chat_title}”</span>}
        <button className="small" disabled={busy} onClick={() => decide("keep")}>Keep</button>
        <button className="ghost small" disabled={busy} onClick={() => setEditing(true)}>Edit</button>
        <button className="ghost small" disabled={busy} onClick={() => decide("skip")}>Skip</button>
      </div>
      {editing && (
        <MemoryEdit title="Edit suggested memory" m={s} saveLabel="Keep" keepUnchanged onClose={() => setEditing(false)}
          onSave={async (body) => { await api(`/api/brain/suggestions/${s.id}/keep`, { method: "POST", body }); setEditing(false); onChange(); }} />
      )}
      {error && <div className="error small-text">{error}</div>}
    </li>
  );
}

// One line on how search works: by meaning (with how much is indexed) or by words only.
function SearchStatus({ index, indexing, onIndex }) {
  if (!index) return null;
  if (!index.model) return <p className="muted small-text">Search matches words. Turn on EMBED_BUILTIN, or set EMBED_MODEL, to search by meaning (see docs/setup.md).</p>;
  if (index.loading) return <p className="muted small-text">Getting search by meaning ready: the built-in model is loading (the first start downloads about 120 MB). Matching words for now.</p>;
  const items = Object.values(index.items || {});
  const done = items.reduce((n, i) => n + i.indexed, 0);
  const total = items.reduce((n, i) => n + i.total, 0);
  return (
    <p className="muted small-text">
      {index.error
        ? <>Search by meaning is off for now, so search matches your exact words. <span title={index.error}>(Its model couldn't load.)</span></>
        : <>Search by meaning with {index.provider === "builtin" ? "the built-in model" : index.model}: {done} of {total} items indexed.</>}
      {(index.error || done < total) && (
        <button className="ghost small" disabled={indexing} onClick={onIndex}>{indexing ? <Busy>Indexing…</Busy> : index.error ? "Try again" : "Index now"}</button>
      )}
    </p>
  );
}

// One line on Claude apps (the MCP server): off, or when a Claude app last used a tool.
function ClaudeApps({ mcp }) {
  if (!mcp?.enabled) return null;
  const last = mcp.last_call;
  return (
    <p className="muted small-text">
      Claude apps: {last ? <>last used <code>{last.tool}</code> {whenAt(last.at)}.</>
        : mcp.last_seen ? <>connected {whenAt(mcp.last_seen)}, no tool used yet.</> : "on, no app has connected yet."}
      {!mcp.has_token && " Set MCP_TOKEN to let them in."}
    </p>
  );
}
