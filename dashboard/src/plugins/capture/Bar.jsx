import { useRef, useState } from "react";
import { prefs } from "../../core/api.js";
import { sendOrQueue } from "../../core/cache.js";
import Icon from "../../core/Icon.jsx";
import useMedia from "../../core/useMedia.js";
import { shrink } from "./image.js";
import Spinner, { Busy } from "../../core/Spinner.jsx";

const Speech = typeof window !== "undefined" && (window.SpeechRecognition || window.webkitSpeechRecognition);

export default function CaptureBar({ onChange }) {
  const [text, setText] = useState("");
  const [images, setImages] = useState([]);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const [listening, setListening] = useState(false);
  const phone = useMedia("(max-width: 760px)");
  const touch = useMedia("(pointer: coarse)"); // phones and tablets have a camera to open; a computer only picks files
  const fileRef = useRef(null); // opens the camera
  const pickRef = useRef(null); // picks from the photo library (camera roll)
  const recRef = useRef(null);

  async function addFiles(files) {
    const imgs = [...files].filter((f) => f.type.startsWith("image/")).slice(0, 4);
    const urls = await Promise.all(imgs.map((f) => shrink(f)));
    setImages((cur) => [...cur, ...urls].slice(0, 4));
  }

  function toggleMic() {
    if (listening) { recRef.current?.stop(); return; }
    const rec = new Speech();
    rec.lang = prefs.locale;
    rec.interimResults = false;
    rec.onresult = (e) => setText((t) => (t ? t + " " : "") + e.results[0][0].transcript);
    rec.onend = () => setListening(false);
    rec.onerror = () => setListening(false);
    recRef.current = rec;
    setListening(true);
    rec.start();
  }

  async function submit(e) {
    e?.preventDefault();
    if (busy || (!text.trim() && images.length === 0)) return;
    setBusy(true); setResult(null);
    try {
      const label = `Capture: ${text.trim().slice(0, 60) || "photo"}${images.length ? ` (+${images.length} photo${images.length > 1 ? "s" : ""})` : ""}`;
      const { data: r, queued } = await sendOrQueue("/api/capture", { method: "POST", body: { text, images, source: "dashboard" } }, label);
      setResult(queued ? { ok: true, text: "You're offline. It will be filed when you're back online." } : { ok: true, text: r.reply, actions: r.actions });
      setText(""); setImages([]);
      onChange();
    } catch (err) {
      setResult({ ok: false, text: err.message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="capture">
      <form onSubmit={submit} onPaste={(e) => e.clipboardData.files.length && addFiles(e.clipboardData.files)}
        onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); addFiles(e.dataTransfer.files); }}>
        <input className="capture-input" value={text} disabled={busy}
          placeholder={phone ? "Capture anything…" : "Capture anything: 350 lunch · Dentist Fri 3pm" /* the photo buttons say "a photo" */}
          onChange={(e) => setText(e.target.value)} />
        <input ref={fileRef} type="file" accept="image/*" capture="environment" multiple hidden
          onChange={(e) => { addFiles(e.target.files); e.target.value = ""; }} />
        <input ref={pickRef} type="file" accept="image/*" multiple hidden
          onChange={(e) => { addFiles(e.target.files); e.target.value = ""; }} />
        {touch && <button type="button" className="ghost icon-only" title="Take a photo" aria-label="Take a photo" onClick={() => fileRef.current.click()}><Icon name="camera" size={20} /></button>}
        <button type="button" className="ghost icon-only" title="Choose photos" aria-label="Choose photos" onClick={() => pickRef.current.click()}><Icon name="image" size={20} /></button>
        {Speech && <button type="button" className={`ghost icon-only ${listening ? "live" : ""}`} title={listening ? "Stop listening" : "Speak"} aria-label="Speak" onClick={toggleMic}><Icon name="mic" size={20} /></button>}
        <button className="capture-go" aria-label="Capture" disabled={busy || (!text.trim() && !images.length)}>
          <span className="go-text">{busy ? <Busy>Filing…</Busy> : "Capture"}</span><span className="go-icon">{busy ? <Spinner size={18} /> : <Icon name="send" size={20} />}</span>
        </button>
      </form>
      {images.length > 0 && (
        <div className="thumbs">
          {images.map((src, i) => (
            <span key={i} className="thumb"><img src={src} alt="" />
              <button type="button" className="ghost small" onClick={() => setImages(images.filter((_, j) => j !== i))}>✕</button></span>
          ))}
        </div>
      )}
      {result && (
        <p className={result.ok ? "capture-result" : "error"}>
          {result.text}
          {result.actions?.length > 0 && <span className="muted"> · {result.actions.filter((a) => a.ok !== false).map((a) => a.name).join(", ")}</span>}
          {result.actions?.some((a) => a.ok === false) && (
            <span className="error"> · Didn't go through: {result.actions.filter((a) => a.ok === false)
              .map((a) => `${a.name.replace(/_/g, " ")} (${a.error || "error"})`).join("; ")}</span>
          )}
        </p>
      )}
    </div>
  );
}
