import { useEffect, useState } from "react";
import { api } from "../../core/api.js";
import Markdown from "../../core/Markdown.jsx";
import MarkdownEditor from "../../core/MarkdownEditor.jsx";
import { Busy } from "../../core/Spinner.jsx";

// Splits "---\nyaml\n---\n" off the top so the preview shows the body like the reader does.
function splitFrontmatter(text) {
  const m = /^---\r?\n([\s\S]*?)\r?\n---[ \t]*(\r?\n|$)/.exec(text);
  return m ? [m[1], text.slice(m[0].length).replace(/^\s*\n/, "")] : ["", text];
}

// Edit a whole note as Markdown, frontmatter included. The editor shows it formatted as you
// type (live preview); Preview shows it the way the reader does, tables and pictures too. Saving sends back the version
// that was opened; if the file changed since (in Obsidian, say), the save is refused
// and your text stays in the box so nothing is lost. Changing the title renames the file
// and updates [[links]] to it in the same folder.
export default function NoteEditor({ note, onSaved, onCancel, onDirty }) {
  const [text, setText] = useState(note.text);
  const [title, setTitle] = useState(note.title);
  const [tab, setTab] = useState("write");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);
  const retitled = title.trim() !== "" && title.trim() !== note.title;
  const dirty = text !== note.text || retitled;
  const fileName = (title.replace(/[\\/:*?"<>|#^[\]]/g, " ").replace(/\s+/g, " ").trim().replace(/\.+$/, "") || "Untitled") + ".md";
  const newPath = note.path.replace(/[^/]*$/, fileName);

  useEffect(() => { onDirty?.(dirty); }, [dirty]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!dirty) return undefined;
    const warn = (e) => { e.preventDefault(); e.returnValue = ""; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  async function save() {
    if (!dirty || saving) return;
    setSaving(true); setError("");
    try {
      let version = note.version;
      if (text !== note.text) {
        version = (await api("/api/notes/note", { method: "PUT", body: { path: note.path, text, version } })).version;
      }
      let path = note.path;
      if (retitled) {
        path = (await api("/api/notes/note/rename", { method: "POST", body: { path, title: title.trim(), version } })).path;
      }
      onSaved(path);
    } catch (e) {
      setError(e.message); setConflict(e.status === 409);
    } finally { setSaving(false); }
  }

  function cancel() {
    if (!dirty || window.confirm("Discard your changes to this note?")) onCancel();
  }

  const [props, body] = splitFrontmatter(text);
  return (
    <div className="note-editor"
      onKeyDown={(e) => { if ((e.metaKey || e.ctrlKey) && e.key === "s") { e.preventDefault(); save(); } }}>
      <label className="note-title-field">Title
        <input value={title} onChange={(e) => setTitle(e.target.value)} aria-describedby="note-rename-hint" />
      </label>
      {retitled && newPath !== note.path && (
        <p id="note-rename-hint" className="muted small-text">Saving renames the file to <code>{newPath}</code> and updates [[links]] to it.</p>
      )}
      <div className="row">
        <div className="segmented" role="tablist">
          <button type="button" role="tab" aria-selected={tab === "write"} className={tab === "write" ? "on" : ""} onClick={() => setTab("write")}>Edit</button>
          <button type="button" role="tab" aria-selected={tab === "preview"} className={tab === "preview" ? "on" : ""} onClick={() => setTab("preview")}>Preview</button>
        </div>
      </div>
      {tab === "write" ? (
        <MarkdownEditor className="note-source" value={text} wikiScope={note.source} autoFocus
          label={`Markdown of ${note.title}`} onValue={setText} />
      ) : (
        <div className="card note-preview">
          {props && <pre className="note-props-raw">{props}</pre>}
          <Markdown text={body} onLink={() => {}} />
        </div>
      )}
      {error && (
        <p className="error">{error}
          {conflict && <> <button type="button" className="ghost small" onClick={onCancel}>Discard mine and reload</button></>}
        </p>
      )}
      <div className="row note-actions">
        <span className="muted small-text">{dirty ? "Unsaved changes · ⌘S / Ctrl+S saves" : "No changes yet"}</span>
        <span className="row">
          <button type="button" className="ghost small" onClick={cancel}>Cancel</button>
          <button type="button" className="small" onClick={save} disabled={!dirty || saving}>{saving ? <Busy>Saving…</Busy> : "Save"}</button>
        </span>
      </div>
    </div>
  );
}
