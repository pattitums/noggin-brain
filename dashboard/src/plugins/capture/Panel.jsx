import { useEffect, useState } from "react";
import { api } from "../../core/api.js";
import KeptImage from "../../core/KeptImage.jsx";
import ReplyBox from "../../core/ReplyBox.jsx";
import { when as whenAt } from "../../core/format.js";

export default function CapturedPanel({ version, onChange }) {
  const [items, setItems] = useState([]);
  const [open, setOpen] = useState(null); // the capture you're replying to
  useEffect(() => { api("/api/capture/recent").then(setItems).catch(() => {}); }, [version]);
  return (
    <div>
      <h2>Recently captured</h2>
      <p className="muted small-text">Filed something wrong? Reply to it, like “actually it was 500” or “move this to Work”, and the brain fixes it. Photos are kept for a while, so the brain can look at them again when you reply.</p>
      <ul className="list">
        {items.map((c) => (
          <li key={c.id}>
            <div className="memory-row">
              {c.images?.length > 0 && (
                <span className="kept-images">{c.images.map((r) => <KeptImage key={r} refId={r} />)}</span>
              )}
              <span className="memory-text"><span className="tag">{c.source}</span> {c.summary}
                <div className="muted small-text">{whenAt(c.created_at)}</div></span>
              <span className="memory-actions">
                <button className="ghost small" onClick={() => setOpen(open === c.id ? null : c.id)}>Reply</button>
              </span>
            </div>
            {open === c.id && (
              <ReplyBox kind="activity" id={c.id} placeholder="What should change? “it was 500”, “move to Work”…"
                onChange={onChange} onClose={() => setOpen(null)} />
            )}
          </li>
        ))}
        {items.length === 0 && <li className="muted">Nothing captured yet. Use the box at the top.</li>}
      </ul>
    </div>
  );
}
