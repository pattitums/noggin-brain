import { useState } from "react";

// How long a ticked row stays before it goes: the tick shows, then the row fades and folds
// away (styles.css, li.leaving). Keep it a little longer than that animation.
export const LEAVE_MS = 600;

// Rows on their way out. leave(id, work) marks the row and runs work() at the same time; it
// resolves once both the work and the animation are done, so the caller can then drop the row
// and refresh without the list jumping mid-way. If work() fails, the row comes back.
// forget(id) unmarks a row, e.g. after Undo; call it in the same step that drops the row.
export function useLeaving() {
  const [leaving, setLeaving] = useState([]);
  const forget = (id) => setLeaving((l) => l.filter((x) => x !== id));
  async function leave(id, work) {
    setLeaving((l) => [...l, id]);
    try {
      const [res] = await Promise.all([work(), new Promise((r) => setTimeout(r, LEAVE_MS))]);
      return res;
    } catch (e) { forget(id); throw e; }
  }
  return { leaving, leave, forget };
}
