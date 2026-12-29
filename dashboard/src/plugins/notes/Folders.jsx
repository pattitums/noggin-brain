import { useEffect, useState } from "react";
import { api, getSpace } from "../../core/api.js";
import Kind from "../../core/Kind.jsx";

// Pick which folders are notes sources. Folders inside the library (one parent
// folder, NOTES_LIBRARY_PATH in .env, such as your iCloud Obsidian folder) can be added,
// created, renamed, made read-only or removed here; removing never deletes files.

// How to point the library somewhere else. Shown under the picker.
function LibraryHint({ host }) {
  const label = !host ? "Use another library folder"
    : host === "./notes" ? "Library: the notes folder inside the Noggin folder (the default)"
    : <>Library: <code>{host}</code></>;
  return (
    <details className="muted small-text library-hint">
      <summary>{label}</summary>
      <p>
        To pick from another folder, such as your iCloud Obsidian folder or your home folder, set it in <code>.env</code>
        {" "}with its full path in quotes, then run <code>docker compose up -d</code>. The folders you picked keep working
        if they're still inside it.
      </p>
      <pre>NOTES_LIBRARY_PATH="/Users/you/Library/Mobile Documents/iCloud~md~obsidian/Documents"</pre>
    </details>
  );
}
export default function Folders({ sources, onChange }) {
  const [here, setHere] = useState(null);
  const [path, setPath] = useState("");
  const [error, setError] = useState("");
  const [adding, setAdding] = useState(null); // { path, name, read_only }
  const [newFolder, setNewFolder] = useState("");

  function load(p = path) {
    api("/api/notes/library", { params: { path: p } })
      .then((d) => { setHere(d); setPath(d.path); setError(""); })
      .catch((e) => setError(e.message));
  }
  useEffect(() => { load(path); }, []);

  async function run(fn) {
    try { await fn(); setError(""); onChange(); load(); } catch (e) { setError(e.message); }
  }

  const add = (e) => { e.preventDefault(); run(async () => {
    await api("/api/notes/library/sources", { method: "POST", body: adding }); setAdding(null);
  }); };
  const create = (e) => { e.preventDefault(); run(async () => {
    const out = await api("/api/notes/library/folders", { method: "POST", body: { parent: path, name: newFolder } });
    setNewFolder(""); setAdding({ path: out.path, name: newFolder, read_only: false });
  }); };
  const setReadOnly = (s) => run(() => api(`/api/notes/library/sources/${encodeURIComponent(s.name)}`,
    { method: "PATCH", body: { read_only: !s.read_only } }));
  const setKind = (s) => run(() => api(`/api/notes/library/sources/${encodeURIComponent(s.name)}`,
    { method: "PATCH", body: { kind: s.kind === "obsidian" ? "noggin" : "obsidian" } }));
  const startNoggin = () => run(() => api("/api/notes/library/noggin", { method: "POST" }));
  // Saves NOTES_DEFAULT_SOURCE for this space, the same setting as Settings > Notes.
  const makeDefault = (s) => run(() => api("/api/settings", { method: "PUT", body: { space: getSpace(), values: { NOTES_DEFAULT_SOURCE: s.name } } }));
  const remove = (s) => run(() => api(`/api/notes/library/sources/${encodeURIComponent(s.name)}`, { method: "DELETE" }));

  const crumbs = path ? path.split("/") : [];
  const startAdd = (p, name) => setAdding({ path: p, name: name.replace(/\s+/g, ""), read_only: false });

  return (
    <div className="folders">
      {error && <p className="error">{error}</p>}

      <h3>Your notes folders</h3>
      <ul className="list">
        {sources.map((s) => (
          <li key={s.name} className="row folder-row">
            <span>
              <Kind kind={s.kind} /> <b>{s.name}</b> <span className="muted">· {s.notes} {s.notes === 1 ? "note" : "notes"} · {s.added === "mounted" ? "mounted" : s.path || "library"}</span>
              {s.read_only && <span className="tag">read-only</span>}
              {s.default && <span className="tag" title="New notes go here unless you pick another folder">default for new notes</span>}
            </span>
            <span className="row folder-actions">
            {!s.default && !s.read_only && (
              <button className="ghost small" onClick={() => makeDefault(s)} title="New notes go here unless you pick another folder">
                Use for new notes</button>
            )}
            {s.added === "dashboard" ? (
              <span className="row">
                <button className="ghost small" onClick={() => setKind(s)}
                  title={s.kind === "obsidian" ? "Show these as Noggin's own notes, opened here and not in Obsidian"
                    : "Show these as Obsidian notes, with Open in Obsidian links"}>
                  {s.kind === "obsidian" ? "Mark as Noggin" : "Mark as Obsidian"}</button>
                <button className="ghost small" onClick={() => setReadOnly(s)}>{s.read_only ? "Allow writing" : "Make read-only"}</button>
                <button className="ghost small" onClick={() => remove(s)} title="Stops using this folder. Your files stay as they are.">Remove</button>
              </span>
            ) : <span className="muted small-text">in docker-compose.override.yml</span>}
            </span>
          </li>
        ))}
        {sources.length === 0 && <li className="muted">No notes folders yet. Pick one below.</li>}
      </ul>
      <p className="muted small-text explainer">
        <Kind kind="obsidian" /> folders are Obsidian vaults: their notes open in Obsidian too.{" "}
        <Kind kind="noggin" /> folders hold Noggin's own notes, plain Markdown kept only here.
      </p>
      {here?.configured && !sources.some((s) => s.kind === "noggin") && (
        <div className="card noggin-start">
          <p><b>Keep notes in Noggin too.</b> Makes a <b>Noggin</b> folder in your library for notes that don't belong in
            Obsidian. New notes can go there, and you edit them here.</p>
          <button className="small" onClick={startNoggin}>Start Noggin notes</button>
        </div>
      )}

      <h3>Add a folder</h3>
      {here && !here.configured ? (
        <>
          <p className="muted">
            No notes library is mounted. Set <code>NOTES_LIBRARY_PATH</code> in <code>.env</code> to the folder that holds
            your notes, run <code>docker compose up -d</code>, then pick folders here. See docs/setup.md.
          </p>
          <LibraryHint host="" />
        </>
      ) : here && (
        <div className="card">
          <div className="crumbs">
            <a href="#" onClick={(e) => { e.preventDefault(); load(""); }}>Library</a>
            {crumbs.map((c, i) => (
              <span key={i}> / <a href="#" onClick={(e) => { e.preventDefault(); load(crumbs.slice(0, i + 1).join("/")); }}>{c}</a></span>
            ))}
          </div>
          <div className="row">
            <span className="muted small-text">
              {here.vault ? `Obsidian vault: ${here.vault}` : "Not inside an Obsidian vault"}
            </span>
            {here.source ? <span className="tag">added as {here.source}</span>
              : <button className="small" onClick={() => startAdd(here.path, here.name)}>Add this folder</button>}
          </div>
          <ul className="list compact">
            {here.folders.map((f) => (
              <li key={f.path} className="row folder-row">
                <a href="#" onClick={(e) => { e.preventDefault(); load(f.path); }}>📁 {f.name}</a>
                <span className="row">
                  {f.vault && <span className="tag">vault</span>}
                  {f.source ? <span className="tag">added as {f.source}</span>
                    : <button className="ghost small" onClick={() => startAdd(f.path, f.name)}>Add</button>}
                </span>
              </li>
            ))}
            {here.folders.length === 0 && <li className="muted">No folders in here.</li>}
          </ul>
          <form className="row" onSubmit={create}>
            <input placeholder="New folder here…" value={newFolder} onChange={(e) => setNewFolder(e.target.value)} required />
            <button className="small">Create</button>
          </form>
          <LibraryHint host={here.host} />
        </div>
      )}

      {adding && (
        <form className="card folder-add" onSubmit={add}>
          <p>Add <b>{adding.path || "the whole library"}</b> as a notes folder called:</p>
          <input value={adding.name} onChange={(e) => setAdding({ ...adding, name: e.target.value })} required autoFocus />
          <label className="check">
            <input type="checkbox" checked={adding.read_only} onChange={(e) => setAdding({ ...adding, read_only: e.target.checked })} />
            Read-only (search and read, never write)
          </label>
          <div className="row">
            <button>Add folder</button>
            <button type="button" className="ghost" onClick={() => setAdding(null)}>Cancel</button>
          </div>
        </form>
      )}
    </div>
  );
}
