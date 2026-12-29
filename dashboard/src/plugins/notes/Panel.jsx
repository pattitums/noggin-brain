import { useEffect, useState } from "react";
import { api } from "../../core/api.js";
import Kind from "../../core/Kind.jsx";
import LinkField from "../../core/LinkField.jsx";
import MarkdownEditor from "../../core/MarkdownEditor.jsx";
import Markdown from "../../core/Markdown.jsx";
import Folders from "./Folders.jsx";
import NoteEditor from "./NoteEditor.jsx";
import { when } from "../../core/format.js";

// Every note in one list, each marked with where it comes from: Noggin's own notes folders,
// Obsidian vaults, and Capacities objects when that plugin is on. Search, read with links and
// backlinks, start notes, add to the end of one, or edit a whole note's Markdown. Capacities
// objects open read-only here; you add to them in the Capacities tab.
const noteParam = () => new URLSearchParams(window.location.search).get("note");

export default function NotesPanel({ version, onChange }) {
  const [sources, setSources] = useState([]);
  const [kinds, setKinds] = useState([]);
  const [newNoteFolder, setNewNoteFolder] = useState("");
  const [kind, setKind] = useState("");
  const [source, setSource] = useState("");
  const [q, setQ] = useState("");
  const [hits, setHits] = useState(null);
  const [note, setNote] = useState(null);
  const [error, setError] = useState("");
  const [adding, setAdding] = useState("");
  const [creating, setCreating] = useState(false);
  const [managing, setManaging] = useState(false);
  const [editing, setEditing] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [draft, setDraft] = useState({ title: "", body: "", folder: "", source: "" });

  useEffect(() => {
    api("/api/notes/sources").then((d) => {
      setSources(d.sources); setKinds(d.kinds || []); setNewNoteFolder(d.new_note_folder || "");
      if (!d.sources.length && !(d.kinds || []).length) setManaging(true);
    }).catch((e) => setError(e.message));
  }, [version]);

  // A link to one of Noggin's own notes (?tab=notes&note=Journal/Idea.md) opens it.
  useEffect(() => { const p = noteParam(); if (p) open(p); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const t = setTimeout(() => {
      api("/api/notes/search", { params: { q, kind: kind || null, source: source || null, limit: 40 } })
        .then((d) => { setHits(d); setError(""); }).catch((e) => setError(e.message));
    }, 250);
    return () => clearTimeout(t);
  }, [q, kind, source, version]);

  // Leaving a note you are editing asks first, so unsaved edits aren't lost.
  const leave = () => !editing || !dirty || window.confirm("Discard your changes to this note?");

  async function open(path) {
    try { setNote(await api("/api/notes/note", { params: { path } })); setCreating(false); setEditing(false); setDirty(false); }
    catch (e) { setError(e.message); }
  }

  async function append(e) {
    e.preventDefault();
    try {
      await api("/api/notes/note/append", { method: "POST", body: { path: note.path, text: adding } });
      setAdding(""); await open(note.path); onChange();
    } catch (err) { setError(err.message); }
  }

  async function create(e) {
    e.preventDefault();
    try {
      const out = await api("/api/notes/notes", { method: "POST", body: {
        title: draft.title, body: draft.body, source: draft.source || null, folder: draft.folder || null } });
      setDraft({ title: "", body: "", folder: "", source: draft.source });
      await open(out.path); onChange();
    } catch (err) { setError(err.message); }
  }

  const writable = sources.filter((s) => !s.read_only);
  const readOnly = note && (note.read_only || sources.find((s) => s.name === note.source)?.read_only);
  const kindLabel = (k) => kinds.find((x) => x.kind === k)?.label || k;
  // Where a new note goes: the folder you pick, else the default one (NOTES_DEFAULT_SOURCE), and
  // the subfolder you type, else NOTES_NEW_NOTE_FOLDER. Shown under the form as the file it makes.
  const defaultName = (writable.find((s) => s.default) || writable[0])?.name || "";
  const folderLabel = (s) => {
    const kl = kindLabel(s.kind);
    return `${s.name}${kl && kl.toLowerCase() !== s.name.toLowerCase() ? ` (${kl})` : ""}${s.default ? " · default" : ""}`;
  };
  const fileName = (draft.title.replace(/[\\/:*?"<>|#^[\]]/g, " ").replace(/\s+/g, " ").trim().replace(/\.+$/, "") || "Untitled") + ".md";
  const target = defaultName && [draft.source || defaultName, (draft.folder || newNoteFolder).replace(/^\/+|\/+$/g, ""), fileName].filter(Boolean).join("/");
  const folders = sources.filter((s) => !kind || s.kind === kind);
  // Picking a filter or searching goes back to the list, so an open note never hides it.
  const toList = () => { if (!leave()) return false; setNote(null); setEditing(false); setDirty(false); return true; };
  // A new note you haven't started closes too; one you have started stays, and a folder chip
  // becomes its Save to, so the form never points somewhere other than the folder you're looking at.
  const blankDraft = !draft.title.trim() && !draft.body.trim();
  const followFilter = (name) => {
    if (!creating) return;
    if (blankDraft) setCreating(false);
    else if (name && writable.some((s) => s.name === name)) setDraft((d) => ({ ...d, source: name }));
  };
  const pickKind = (k) => { if (toList()) { setKind(k); setSource(""); followFilter(""); } };
  const pickSource = (name) => { if (toList()) { setSource(name); followFilter(name); } };

  return (
    <div>
      <div className="row">
        <h2 className="tab-title">Notes</h2>
        <span className="row">
          <button className="ghost small" onClick={() => { if (leave()) { setManaging(!managing); setCreating(false); setNote(null); } }}>
            {managing ? "Done" : "Folders"}</button>
          {!managing && <button className="small" onClick={() => { if (leave()) { setCreating(!creating); setNote(null); } }}>{creating ? "Cancel" : "New note"}</button>}
        </span>
      </div>
      {error && <p className="error">{error}</p>}
      {managing ? <Folders sources={sources} onChange={onChange} /> : <>

      {kinds.length > 1 && (
        <div className="pills kind-pills" role="group" aria-label="Where notes come from">
          <button className={`pill ${kind === "" ? "on" : ""}`} onClick={() => pickKind("")}>All</button>
          {kinds.map((k) => (
            <button key={k.kind} className={`pill ${kind === k.kind ? "on" : ""}`} onClick={() => pickKind(k.kind)}>
              <Kind kind={k.kind} label={k.label} /> <span className="muted">{k.notes}</span>
            </button>
          ))}
        </div>
      )}
      {kind !== "capacities" && folders.length > 1 && (
        <div className="pills" role="group" aria-label="Notes folders">
          <button className={`pill ${source === "" ? "on" : ""}`} onClick={() => pickSource("")}>All folders</button>
          {folders.map((s) => (
            <button key={s.name} className={`pill ${source === s.name ? "on" : ""}`} onClick={() => pickSource(s.name)}
              title={`${s.name}: ${kindLabel(s.kind)} notes`}>
              {!kind && <Kind kind={s.kind} label={kindLabel(s.kind)} iconOnly />} {s.name} <span className="muted">{s.notes}</span>{s.read_only && " 🔒"}
            </button>
          ))}
        </div>
      )}
      <input placeholder="Search notes, tags, text…" value={q} onChange={(e) => { if (note && !toList()) return; setQ(e.target.value); }} />

      {creating && (
        <form className="card note-new" onSubmit={create}>
          <input placeholder="Title" value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} required />
          <div className="grid save-to">
            <label>Save to
              <select value={draft.source || defaultName} onChange={(e) => setDraft({ ...draft, source: e.target.value })}>
                {writable.map((s) => <option key={s.name} value={s.name}>{folderLabel(s)}</option>)}
              </select>
            </label>
            <label>Subfolder
              <input placeholder={newNoteFolder ? `${newNoteFolder} (usual)` : "None: top of the folder"} value={draft.folder}
                onChange={(e) => setDraft({ ...draft, folder: e.target.value })} />
            </label>
          </div>
          {target && <p className="muted small-text save-hint">Saves as <code>{target}</code>. Change where new notes go in Folders.</p>}
          <MarkdownEditor className="note-new" placeholder="Write your note. Type [[ to link a note, page or task." value={draft.body}
            label="Note text" wikiScope={draft.source || sources.find((s) => s.default)?.name}
            onValue={(body) => setDraft((d) => ({ ...d, body }))} />
          <button>Create note</button>
        </form>
      )}

      {note ? (
        <div className="note-view">
          <div className="row">
            <button className="ghost small" onClick={() => { if (leave()) setNote(null); }}>← Back</button>
            <span className="row">
              {note.url && note.kind === "obsidian" && <a href={note.url}>Open in Obsidian</a>}
              {note.url && note.kind === "capacities" && <a href={note.url} target="_blank" rel="noreferrer">Open in Capacities</a>}
              {!editing && note.kind !== "capacities" && (readOnly
                ? <span className="muted small-text" title="This folder is read-only. Change it in Folders.">🔒 Read-only</span>
                : <button className="small" onClick={() => setEditing(true)}>Edit</button>)}
            </span>
          </div>
          <h3 className="note-title">{note.title}</h3>
          <p className="muted small-text note-where">
            <Kind kind={note.kind} label={kindLabel(note.kind)} />{" "}
            {note.kind === "capacities"
              ? <>{note.folder || "Object"}{note.modified && ` · edited ${when(note.modified)}`}</>
              : <>{note.path} · edited {when(note.modified)}</>}
          </p>
          {note.kind === "capacities" && (
            <p className={note.offline ? "offline-note" : "muted small-text"}>
              {note.offline ? "Capacities can't be reached, so this is the copy from the last nightly sync. " : "Kept in Capacities. "}
              Add to it in the Capacities tab, or ask the brain.
            </p>
          )}
          {editing ? (
            <NoteEditor key={note.version} note={note} onDirty={setDirty}
              onCancel={() => open(note.path)}
              onSaved={async (path) => { await open(path || note.path); onChange(); }} />
          ) : <>
          {note.tags.length > 0 && <p>{note.tags.map((t) => <span key={t} className="tag">#{t}</span>)}</p>}
          {Object.keys(note.frontmatter).length > 0 && (
            <table className="table props"><tbody>
              {Object.entries(note.frontmatter).filter(([k]) => k !== "tags").map(([k, v]) => (
                <tr key={k}><th>{k}</th><td>{Array.isArray(v) ? v.join(", ") : String(v)}</td></tr>))}
            </tbody></table>
          )}
          <div className="card"><Markdown text={note.body} onLink={(name) => {
            const hit = note.outlinks.find((l) => l.name === name);
            hit?.path ? open(hit.path) : setError(`No note called ${name} in the mounted folders`);
          }} /></div>
          {note.backlinks.length > 0 && (
            <>
              <h3>Linked from</h3>
              <ul className="list compact">{note.backlinks.map((b) => (
                <li key={b.path}><a href="#" onClick={(e) => { e.preventDefault(); open(b.path); }}>{b.title}</a></li>))}</ul>
            </>
          )}
          {!readOnly && (
            <form className="row" onSubmit={append}>
              <LinkField as="input" hint={false} placeholder="Add to this note…" value={adding}
                wikiScope={note.source} onValue={setAdding} required />
              <button>Add</button>
            </form>
          )}
          </>}
        </div>
      ) : (
        <ul className="list">
          {(hits || []).map((h) => (
            <li key={h.path} className="note-hit">
              <Kind kind={h.kind} label={kindLabel(h.kind)} />{" "}
              <a href="#" onClick={(e) => { e.preventDefault(); open(h.path); }}>{h.title}</a>
              <span className="muted"> · {h.kind === "capacities" ? (h.folder || "Object") : `${h.source}${h.folder ? ` / ${h.folder}` : ""}`}
                {h.modified && ` · ${when(h.modified)}`}</span>
              {h.snippet && <div className="muted small-text"><Markdown text={h.snippet} /></div>}
            </li>
          ))}
          {hits && hits.length === 0 && <li className="muted">{q ? "No notes match." : "No notes yet."}</li>}
        </ul>
      )}
      </>}
    </div>
  );
}
