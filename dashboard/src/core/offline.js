// Notes kept in this browser so they can be read when the backend or the internet is
// down. Stored in localStorage (this browser only), newest first, capped by count and size.
import { MAIN_SPACE, getSpace } from "./api.js";

// One list per space; the main space keeps the key it always had.
const key = () => (getSpace() === MAIN_SPACE ? "kms.offline.notes" : `kms.offline.notes@${getSpace()}`);
const MAX_NOTES = 200;
const MAX_CHARS = 3_000_000;

function load() {
  try { return JSON.parse(localStorage.getItem(key()) || "[]"); } catch { return []; }
}

function store(list) {
  let total = 0;
  const kept = [];
  for (const n of list.slice(0, MAX_NOTES)) {
    total += (n.markdown || "").length;
    if (total > MAX_CHARS) break;
    kept.push(n);
  }
  try { localStorage.setItem(key(), JSON.stringify(kept)); } catch { /* storage full or blocked: skip */ }
}

export function saveNote(source, note) {
  const entry = { ...note, source, key: `${source}:${note.id}`, savedAt: new Date().toISOString() };
  store([entry, ...load().filter((n) => n.key !== entry.key)]);
}

export function getNote(source, id) {
  return load().find((n) => n.key === `${source}:${id}`) || null;
}

export function listNotes(source) {
  return load().filter((n) => n.source === source);
}

export function searchNotes(source, q) {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  return listNotes(source).filter((n) => {
    const hay = `${n.title || ""}\n${n.markdown || ""}`.toLowerCase();
    return words.every((w) => hay.includes(w));
  });
}

export function forget(source) {
  store(load().filter((n) => n.source !== source));
}
