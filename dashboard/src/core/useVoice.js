import { useEffect, useRef, useState } from "react";
import { prefs, upload } from "./api.js";

const Speech = typeof window !== "undefined" && (window.SpeechRecognition || window.webkitSpeechRecognition);
const canRecord = typeof window !== "undefined" && !!(navigator.mediaDevices?.getUserMedia && window.MediaRecorder);

// Whether this browser can turn speech into text on the device (Chrome and Edge, where the
// language pack is there or can be downloaded). Older browsers don't say, so: unknown.
async function onDevice(lang) {
  if (!Speech?.available) return "unknown";
  try { return await Speech.available({ langs: [lang], processLocally: true }); } catch { return "unknown"; }
}

// Voice input for a text box. `onText(words)` gets what was said. How it listens follows the
// backend's VOICE settings (prefs.voice, core/voice.py):
//   "browser": the browser's speech-to-text, on the device when it can, else its maker's servers;
//   "device":  the browser's, but only on the device (no mic where that isn't possible);
//   "server":  records a clip and sends it to the owner's own speech-to-text server via the backend.
// Returns { supported, state: "idle" | "listening" | "working", error, toggle, local }.
export default function useVoice(onText) {
  const mode = prefs.voice || "browser";
  const [state, setState] = useState("idle");
  const [error, setError] = useState("");
  const [local, setLocal] = useState("unknown"); // available | downloadable | downloading | unavailable | unknown
  const rec = useRef(null);
  const textRef = useRef(onText);
  textRef.current = onText;

  useEffect(() => { if (mode !== "server" && Speech) onDevice(prefs.locale).then(setLocal); }, [mode]);

  const supported = mode === "server" ? canRecord
    : mode === "device" ? !!Speech && (local === "available" || local === "downloadable" || local === "downloading")
    : !!Speech;

  // Stop listening when the box goes away.
  useEffect(() => () => { try { rec.current?.stop(); } catch { /* already stopped */ } }, []);

  async function listenInBrowser() {
    const r = new Speech();
    r.lang = prefs.locale;
    r.interimResults = false;
    if (local === "downloadable" && Speech.install) {
      // The on-device language pack downloads once (needs this tap); until then a "device" mic waits.
      try { await Speech.install({ langs: [prefs.locale], processLocally: true }); setLocal("available"); } catch { /* use the default */ }
    }
    if ("processLocally" in r && (local === "available" || mode === "device")) r.processLocally = true;
    r.onresult = (e) => textRef.current(e.results[0][0].transcript);
    r.onend = () => setState("idle");
    r.onerror = (e) => {
      setState("idle");
      if (e.error === "not-allowed") setError("Allow the microphone for this site to speak to Noggin.");
      else if (e.error === "language-not-supported") setError("This browser can't listen in your language on the device yet.");
      else if (e.error !== "no-speech" && e.error !== "aborted") setError("Couldn't hear that. Try again.");
    };
    rec.current = r;
    setState("listening");
    r.start();
  }

  async function recordForServer() {
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      setError("Allow the microphone for this site to speak to Noggin.");
      return;
    }
    const r = new MediaRecorder(stream);
    const parts = [];
    r.ondataavailable = (e) => e.data.size && parts.push(e.data);
    r.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());
      const clip = new Blob(parts, { type: (r.mimeType || "audio/webm").split(";")[0] });
      if (!clip.size) { setState("idle"); return; }
      setState("working");
      try {
        const { text } = await upload("/api/brain/transcribe", clip, { lang: prefs.locale });
        if (text) textRef.current(text);
        else setError("Couldn't hear that. Try again.");
      } catch (e) {
        setError(e.message);
      } finally {
        setState("idle");
      }
    };
    rec.current = r;
    setState("listening");
    r.start();
  }

  function toggle() {
    setError("");
    if (state === "listening") { rec.current?.stop(); return; }
    if (state !== "idle") return;
    (mode === "server" ? recordForServer : listenInBrowser)();
  }

  return { supported, state, error, toggle, local: mode === "server" || local === "available" || mode === "device", mode };
}
