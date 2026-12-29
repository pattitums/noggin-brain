import { useEffect, useState } from "react";
import { api } from "./api.js";
import EditSheet from "./EditSheet.jsx";
import Sheet from "./Sheet.jsx";
import { Loading } from "./Spinner.jsx";

function when(iso) {
  const d = new Date(iso);
  const today = new Date();
  if (d.toDateString() === today.toDateString()) return d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: d.getFullYear() === today.getFullYear() ? undefined : "numeric" });
}

// Past brain chats: search and open them; Edit renames or deletes one in the edit pop-up. A bottom sheet on a phone.
export default function ChatHistory({ currentId, onOpen, onDeleted, onClose }) {
  const [chats, setChats] = useState(null);
  const [q, setQ] = useState("");
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(null); // { id, title }

  useEffect(() => {
    let live = true;
    const t = setTimeout(() => {
      api("/api/brain/chats", { params: { q: q.trim() || null, limit: 100 } })
        .then((r) => live && (setChats(r), setError("")))
        .catch((e) => live && setError(e.message));
    }, q ? 250 : 0);
    return () => { live = false; clearTimeout(t); };
  }, [q]);

  async function rename() {
    const title = editing.title.trim();
    await api(`/api/brain/chats/${editing.id}`, { method: "PATCH", body: { title } });
    setChats((cs) => cs.map((c) => (c.id === editing.id ? { ...c, title } : c)));
    setEditing(null);
  }

  async function remove() {
    const id = editing.id;
    await api(`/api/brain/chats/${id}`, { method: "DELETE" });
    setChats((cs) => cs.filter((c) => c.id !== id));
    setEditing(null);
    onDeleted(id);
  }

  return (
    <Sheet title="Past chats" onClose={onClose}>
      <input type="search" className="chat-search" placeholder="Search your chats" value={q} onChange={(e) => setQ(e.target.value)} />
      {error && <p className="error small-text">{error}</p>}
      {chats === null && !error && <Loading />}
      {chats?.length === 0 && <p className="muted">{q ? "No chats match." : "No chats yet. What you ask the brain shows up here."}</p>}
      <ul className="list chat-list">
        {chats?.map((c) => (
          <li key={c.id} className={c.id === currentId ? "current" : ""}>
            <button type="button" className="chat-open" onClick={() => onOpen(c.id)}>
              <span className="chat-title">{c.title}</span>
              <span className="muted small-text">{when(c.updated_at)} · {c.preview}</span>
            </button>
            <div className="chat-actions">
              <button type="button" className="ghost small" onClick={() => setEditing({ id: c.id, title: c.title, was: c.title })}>Edit</button>
            </div>
          </li>
        ))}
      </ul>
      {editing && (
        <EditSheet title="Edit chat" onClose={() => setEditing(null)} onSave={rename} onDelete={remove}
          canSave={!!editing.title.trim() && editing.title.trim() !== editing.was}>
          <label>Title<input autoFocus value={editing.title} onChange={(e) => setEditing({ ...editing, title: e.target.value })} /></label>
        </EditSheet>
      )}
    </Sheet>
  );
}
