import { useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import Icon from "./Icon.jsx";
import { plainText, when as whenAt } from "./format.js";

// Header bell: bill reminders, the morning brief, anything a plugin posts.
export default function Notifications({ version, onOpen }) {
  const [items, setItems] = useState([]);
  const [open, setOpen] = useState(false);
  const ref = useRef(null);

  const load = () => api("/api/notifications", { params: { limit: 20 } }).then(setItems).catch(() => {});
  useEffect(() => { load(); const t = setInterval(load, 60000); return () => clearInterval(t); }, [version]);
  useEffect(() => {
    const close = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    document.addEventListener("click", close);
    return () => document.removeEventListener("click", close);
  }, []);

  const unread = items.filter((n) => !n.read_at).length;

  async function openItem(n) {
    if (!n.read_at) await api(`/api/notifications/${n.id}/read`, { method: "POST" });
    const params = new URLSearchParams((n.url || "").split("?")[1] || "");
    const tab = params.get("tab");
    if (tab) {
      // Pass on the rest of the link (?tab=x&item=y) so the tab can open the item.
      const url = new URL(window.location.href);
      params.forEach((v, k) => { if (k !== "tab") url.searchParams.set(k, v); });
      window.history.replaceState(window.history.state, "", url);
      onOpen(tab);
    }
    setOpen(false);
    load();
  }

  return (
    <div className="bell" ref={ref}>
      <button className="ghost" onClick={() => setOpen(!open)} aria-label="Notifications" title="Notifications">
        <Icon name="bell" size={18} />{unread > 0 && <span className="badge">{unread}</span>}
      </button>
      {open && (
        <div className="dropdown">
          <div className="row">
            <b>Notifications</b>
            {unread > 0 && <button className="ghost small" onClick={() => api("/api/notifications/read-all", { method: "POST" }).then(load)}>Mark all read</button>}
          </div>
          {items.length === 0 && <p className="muted">Nothing yet.</p>}
          {items.map((n) => (
            <button key={n.id} className={`note ${n.read_at ? "read" : ""}`} onClick={() => openItem(n)}>
              <span className="note-title">{n.title}</span>
              {n.body && <span className="note-body">{plainText(n.body).slice(0, 160)}</span>}
              <span className="muted small-text">{whenAt(n.created_at)}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
