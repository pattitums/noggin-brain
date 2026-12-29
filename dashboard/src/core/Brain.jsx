import Markdown from "./Markdown.jsx";
import { useEffect, useRef, useState } from "react";
import { MAIN_SPACE, api, stream } from "./api.js";
import { ReplyChanges } from "./Changes.jsx";
import ChatHistory from "./ChatHistory.jsx";
import Icon from "./Icon.jsx";
import KeptImage from "./KeptImage.jsx";
import PhotoButton from "./PhotoButton.jsx";
import QuickChips from "./QuickChips.jsx";
import SpacePicker from "./SpacePicker.jsx";
import Spinner, { Busy } from "./Spinner.jsx";
import { plainError } from "./format.js";
import { shrink } from "./image.js";
import useVoice from "./useVoice.js";

const MAX_PHOTOS = 4;

// "calendar_add_event" -> "calendar add event"
const toolLabel = (name) => String(name || "tool").replace(/_/g, " ");

// Tool calls that raised an error, from a finished reply or a reopened chat.
const failedOf = (m) => (m.tools || []).filter((t) => t.ok === false);

// Applies one streamed event to the reply being written (see /api/brain/chat/stream).
function applyEvent(m, ev) {
  switch (ev.type) {
    case "text": return { ...m, text: m.text + ev.text };
    // Text before a tool call is a preamble ("Let me check…"); the answer comes after the tools.
    case "tool": return { ...m, text: "", steps: [...m.steps, { name: ev.name, state: "running" }] };
    case "tool_done": {
      const steps = [...m.steps];
      const i = steps.findLastIndex((t) => t.name === ev.name && t.state === "running");
      // held: a delete or a big batch waits for your OK instead of running (see Changes.jsx).
      if (i >= 0) steps[i] = { ...steps[i], state: !ev.ok ? "failed" : ev.held ? "held" : "done", error: ev.error };
      return { ...m, steps };
    }
    // Which model is writing now; a smaller model handing over starts the reply again on a bigger one.
    case "model": return { ...m, model: ev.label };
    case "restart": return { ...m, text: "", steps: [], handoffs: [...(m.handoffs || []), ev] };
    default: return m;
  }
}

// "Haiku 5.5 tries first, then Sonnet 5.5, then Opus 5.5" from GET /api/brain/route.
function planText(models) {
  if (!models?.length) return "";
  const names = models.map((x) => x.label);
  if (names.length === 1) return `${names[0]} answers.`;
  return `${names[0]} tries first, then ${names.slice(1).join(", then ")} if it needs help.`;
}

// "Answered by Sonnet 5.5. Haiku 5.5 handed over: not sure which card."
function ModelLine({ m }) {
  if (!m.model) return null;
  return (
    <p className="model-line muted small-text">
      {m.live ? `${m.model} is answering.` : `Answered by ${m.model}.`}
      {(m.handoffs || []).map((h, i) => <span key={i}> {h.label} handed over: {h.reason}.</span>)}
    </p>
  );
}

// `examples` come from the enabled plugins' index.js (see src/plugins/index.js).
// `onClose`, when given, adds a button that hides the brain (the desktop side panel).
// `spaces`, `space` and `onSpace` show a dropdown for the space the brain works in (Personal, Work...);
// each space has its own chats, and the brain looks in its space first.
// Icons for the header buttons; their words hide when the panel is too narrow (styles.css, .brain-head).
const HISTORY = "M3 12a9 9 0 1 0 2.6-6.4L3 8M3 3v5h5M12 7v5l3 2";
const NEW_CHAT = "M12 5v14M5 12h14";

export default function Brain({ onChange, examples = [], onClose, spaces = [], space = MAIN_SPACE, onSpace }) {
  // The chat that was open last, per space.
  const OPEN_KEY = space === MAIN_SPACE ? "kms.brainChat" : `kms.brainChat@${space}`;
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [plan, setPlan] = useState(null);
  const [turns, setTurns] = useState(0); // counts finished replies, so the quick chips re-rank
  const [photos, setPhotos] = useState([]); // data: URLs of the photos going with the next message
  const [photoError, setPhotoError] = useState("");
  // Spoken words go at the end of whatever is typed.
  const voice = useVoice((words) => { setInput((t) => (t.trim() ? `${t.trimEnd()} ` : "") + words); inputEl.current?.focus(); });
  const inputEl = useRef(null);
  const conv = useRef(null);
  const chatEl = useRef(null);
  // Follow new text only while the chat is scrolled to the bottom, so reading back isn't interrupted.
  const stick = useRef(true);

  function setConv(id) {
    conv.current = id;
    try { id ? localStorage.setItem(OPEN_KEY, id) : localStorage.removeItem(OPEN_KEY); } catch { /* ignore */ }
  }

  function newChat() {
    setMessages([]);
    setConv(null);
  }

  async function openChat(id) {
    setShowHistory(false);
    try {
      const c = await api(`/api/brain/chats/${id}`);
      setConv(c.id);
      setMessages(c.messages);
    } catch (e) {
      setMessages([{ role: "error", text: `Couldn't open that chat: ${e.message}` }]);
    }
  }

  // Reopen the chat that was open last time, so a reload doesn't lose it.
  useEffect(() => {
    let id = null;
    try { id = localStorage.getItem(OPEN_KEY); } catch { /* ignore */ }
    if (id) api(`/api/brain/chats/${id}`).then((c) => { conv.current = c.id; setMessages(c.messages); }).catch(() => setConv(null));
  }, []);

  // Which models a chat message will try, so you know before you send it.
  useEffect(() => { api("/api/brain/route?task=chat").then((r) => setPlan(r.models)).catch(() => setPlan(null)); }, []);

  useEffect(() => {
    const el = chatEl.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [messages, busy]);

  function onScroll() {
    const el = chatEl.current;
    if (el) stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60;
  }

  async function addPhotos(files) {
    const imgs = [...files].filter((f) => f.type.startsWith("image/"));
    if (!imgs.length) return;
    setPhotoError("");
    try {
      const urls = await Promise.all(imgs.slice(0, MAX_PHOTOS).map((f) => shrink(f)));
      setPhotos((cur) => {
        if (cur.length + urls.length > MAX_PHOTOS) setPhotoError(`You can send up to ${MAX_PHOTOS} photos at a time.`);
        return [...cur, ...urls].slice(0, MAX_PHOTOS);
      });
    } catch {
      setPhotoError("Couldn't open that photo. Try a JPEG or PNG.");
    }
  }

  async function send(text) {
    const msg = (text ?? input).trim();
    const sent = text == null ? photos : [];
    if ((!msg && !sent.length) || busy) return;
    setInput("");
    setPhotos([]);
    setPhotoError("");
    stick.current = true;
    const id = Date.now();
    setMessages((m) => [...m, { role: "user", text: msg, photos: sent }, { id, role: "brain", text: "", steps: [], live: true }]);
    const update = (fn) => setMessages((m) => m.map((x) => (x.id === id ? fn(x) : x)));
    setBusy(true);
    let ended = false;
    try {
      await stream("/api/brain/chat/stream", { message: msg, conversation_id: conv.current, images: sent }, (ev) => {
        if (ev.type === "start") setConv(ev.conversation_id);
        else if (ev.type === "done") {
          ended = true;
          setConv(ev.conversation_id);
          update(() => ({ role: "brain", text: ev.reply, tools: ev.tool_calls, model: ev.model_label, handoffs: ev.handoffs,
            changes: ev.changes }));
          if (ev.tool_calls?.length) onChange();
          setTurns((n) => n + 1);
        } else if (ev.type === "error") {
          ended = true;
          update(() => ({ role: "error", text: plainError(ev.error) }));
        } else update((x) => applyEvent(x, ev));
      });
      if (!ended) {
        update((x) => ({ ...x, live: false, text: x.text ? `${x.text}…` : "…" }));
        if (conv.current) setMessages((m) => [...m, { role: "error",
          text: "The connection dropped before the reply finished. The brain keeps going: open this chat again from Past chats in a minute to see the answer." }]);
      }
    } catch (e) {
      update(() => ({ role: "error", text: e.message }));
      if (sent.length) setPhotos(sent); // not sent: keep the photos for another try
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="brain-panel">
      <div className="brain-head">
        <h2 className="tab-title"><Icon name="brain" size={18} /> Brain</h2>
        {onSpace && <SpacePicker spaces={spaces} space={space} onChange={onSpace} className="brain-space" />}
        <div className="brain-actions">
          <button className="ghost small" onClick={() => setShowHistory(true)} title="Past chats" aria-label="Past chats">
            <Icon path={HISTORY} size={16} /><span className="btn-label">Past chats</span></button>
          <button className="ghost small" onClick={newChat} title="New chat" aria-label="New chat">
            <Icon path={NEW_CHAT} size={16} /><span className="btn-label">New chat</span></button>
          {onClose && <button className="ghost small icon-only" onClick={onClose} title="Hide the brain" aria-label="Hide the brain"><Icon name="close" size={16} /></button>}
        </div>
      </div>
      <div className="chat" ref={chatEl} onScroll={onScroll}>
        {messages.length === 0 && (
          <div className="examples">
            <span className="examples-icon" aria-hidden="true"><Icon name="brain" size={22} /></span>
            <p className="examples-intro"><b>What's on your noggin?</b> Ask about anything connected here, or tell me something to remember.</p>
            {spaces.length > 1 && (
              <p className="muted small-text">You're in {spaces.find((s) => s.id === space)?.name || space}. The brain looks here first, and in your other spaces only when it needs to.</p>
            )}
            {examples.length > 0 && <p className="muted small-text examples-label">Try one (you can edit it first):</p>}
            {examples.slice(0, 4).map((e) => (
              <button key={e} type="button" className="example" onClick={() => { setInput(e); inputEl.current?.focus(); }}>{e}</button>
            ))}
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} className={`msg ${m.role}`}>
            {(m.photos?.length > 0 || m.images?.length > 0) && (
              <div className="msg-photos">
                {(m.photos || []).map((src, j) => <img key={j} src={src} alt="Photo you sent" />)}
                {!m.photos?.length && m.images.map((ref) => <KeptImage key={ref} refId={ref} alt="Photo you sent" />)}
              </div>
            )}
            {m.steps?.length > 0 && (
              <ul className="steps" aria-live="polite">
                {m.steps.map((t, j) => (
                  <li key={j} className={t.state}>
                    {t.state === "running" ? <span className="spinner" aria-hidden="true" /> : <Icon name={{ done: "check", held: "schedule" }[t.state] || "close"} size={14} />}
                    {{ running: "Using ", failed: "Failed: ", held: "Waiting for your OK: " }[t.state] || "Used "}{toolLabel(t.name)}
                    {t.error && <span className="step-error"> ({t.error})</span>}
                  </li>
                ))}
              </ul>
            )}
            {m.live && !m.text
              ? <div className="bubble muted">{m.steps?.some((t) => t.state === "running") ? <Busy>Working on it…</Busy> : <Busy>Thinking it over…</Busy>}</div>
              : (m.text || (!m.steps?.length && !m.photos?.length && !m.images?.length)) && <div className={`bubble${m.live ? " live" : ""}`}>{m.role === "brain" && m.text ? <Markdown text={m.text} /> : m.text}</div>}
            <ModelLine m={m} />
            {failedOf(m).length > 0 && (
              <div className="not-done" role="alert">
                <b>Didn't go through:</b>
                <ul>{failedOf(m).map((t, j) => <li key={j}>{toolLabel(t.name)}: {t.error || "error"}</li>)}</ul>
              </div>
            )}
            {m.changes?.length > 0 && <ReplyChanges changes={m.changes} onChange={onChange} />}
            {m.tools?.length > 0 && (
              <details className="tools"><summary>{m.tools.length} tool call{m.tools.length > 1 ? "s" : ""}</summary>
                {m.tools.map((t, j) => <div key={j} className={t.ok === false ? "error" : undefined}>
                  <code>{t.name}</code> {JSON.stringify(t.input)}{t.ok === false && " (failed)"}</div>)}
              </details>
            )}
          </div>
        ))}
      </div>
      <QuickChips input={input} setInput={setInput} inputRef={inputEl} refresh={turns} />
      {photos.length > 0 && (
        <div className="thumbs composer-thumbs">
          {photos.map((src, i) => (
            <span key={i} className="thumb"><img src={src} alt={`Photo ${i + 1} to send`} />
              <button type="button" className="ghost small" aria-label={`Remove photo ${i + 1}`}
                onClick={() => setPhotos(photos.filter((_, j) => j !== i))}>✕</button></span>
          ))}
        </div>
      )}
      {(photoError || voice.error) && <p className="error composer-note" role="alert">{photoError || voice.error}</p>}
      <div className="composer-box">
      <form className="composer" onSubmit={(e) => { e.preventDefault(); send(); }}
        onPaste={(e) => e.clipboardData.files.length && addPhotos(e.clipboardData.files)}
        onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); addPhotos(e.dataTransfer.files); }}>
        <div className="composer-tools">
          <PhotoButton onFiles={addPhotos} disabled={busy || photos.length >= MAX_PHOTOS} max={MAX_PHOTOS} />
          {voice.supported && (
            <button type="button" className={`ghost icon-only${voice.state === "listening" ? " live" : ""}`}
              disabled={voice.state === "working"} onClick={voice.toggle}
              title={voice.state === "listening" ? "Stop listening" : voice.local ? "Speak (stays on this device)" : "Speak"}
              aria-label={voice.state === "listening" ? "Stop listening" : "Speak"} aria-pressed={voice.state === "listening"}>
              {voice.state === "working" ? <Spinner size={18} /> : <Icon name="mic" size={20} />}
            </button>
          )}
        </div>
        <textarea ref={inputEl} rows={2} value={input} onChange={(e) => setInput(e.target.value)}
          placeholder={voice.state === "listening" ? "Listening… tap the mic again to stop" : photos.length ? "Say what to do with the photo, or just send it" : "Ask or tell Noggin something…"}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
        <button disabled={busy || (!input.trim() && !photos.length)}>Send</button>
      </form>
      </div>
      {plan && <p className="model-plan muted small-text">{planText(plan)}</p>}
      {showHistory && (
        <ChatHistory currentId={conv.current} onOpen={openChat} onClose={() => setShowHistory(false)}
          onDeleted={(id) => id === conv.current && newChat()} />
      )}
    </div>
  );
}
