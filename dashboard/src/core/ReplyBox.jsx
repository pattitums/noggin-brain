import { useState } from "react";
import { api } from "./api.js";
import { ReplyChanges } from "./Changes.jsx";
import Markdown from "./Markdown.jsx";
import { Busy } from "./Spinner.jsx";

// Reply to something Noggin saved (a memory, or a log entry such as a capture) and the brain acts on it:
// "actually that was 500", "move this to Work". Each reply is a brain chat turn with the item as context
// (POST /api/brain/reply), so deletes wait for your OK and changes can be undone, the same as in the chat.
// Follow-ups ("yes") continue the same chat, which is also listed in Past chats.
export default function ReplyBox({ kind, id, placeholder = "Reply to fix or move it…", onChange, onClose }) {
  const [text, setText] = useState("");
  const [turns, setTurns] = useState([]);
  const [conv, setConv] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function send(e) {
    e.preventDefault();
    const message = text.trim();
    if (!message || busy) return;
    setBusy(true); setError("");
    try {
      const r = await api("/api/brain/reply", { method: "POST", body: { kind, id, message, conversation_id: conv } });
      setConv(r.conversation_id);
      setTurns((t) => [...t, { message, reply: r.reply, changes: r.changes || [], failed: r.failed || [] }]);
      setText("");
      onChange?.();
    } catch (err) {
      setError(err.message);
    }
    setBusy(false);
  }

  return (
    <div className="reply-box">
      {turns.map((t, i) => (
        <div key={i} className="reply-turn">
          <div className="reply-you">{t.message}</div>
          <div className="reply-brain"><Markdown text={t.reply} /></div>
          {t.failed.length > 0 && (
            <p className="error small-text">Didn't go through: {t.failed.map((f) => `${f.name.replace(/_/g, " ")} (${f.error || "error"})`).join("; ")}</p>
          )}
          <ReplyChanges changes={t.changes} onChange={onChange} />
        </div>
      ))}
      <form className="inline" onSubmit={send}>
        <input value={text} autoFocus disabled={busy} placeholder={turns.length ? "Reply again…" : placeholder}
          aria-label="Reply" onChange={(e) => setText(e.target.value)} />
        <button disabled={busy || !text.trim()}>{busy ? <Busy>Working…</Busy> : "Send"}</button>
        {onClose && <button type="button" className="ghost" onClick={onClose}>Close</button>}
      </form>
      {error && <p className="error small-text">{error}</p>}
    </div>
  );
}
