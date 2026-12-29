import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { api } from "./api.js";

// Quick prefixes above the brain chat input ("todo:", "note:"...). The enabled plugins
// declare them, and the backend puts the ones the brain is used for most first
// (GET /api/brain/chips). Tapping one starts the message with its prefix, tapping it
// again takes it off; the brain then goes straight to the matching tool.
const PREFIX = /^\s*([A-Za-z][\w-]*)\s*:\s*/;

export default function QuickChips({ input, setInput, inputRef, refresh }) {
  const [chips, setChips] = useState([]);
  const moved = useRef(false); // a chip changed the text: put the cursor at its end once it renders

  useLayoutEffect(() => {
    const el = inputRef.current;
    if (!moved.current || !el) return;
    moved.current = false;
    el.focus();
    el.setSelectionRange(el.value.length, el.value.length);
  }, [input, inputRef]);

  useEffect(() => {
    api("/api/brain/chips").then(setChips).catch(() => { /* offline or older backend: no chips */ });
  }, [refresh]);

  if (!chips.length) return null;
  const known = new Set(chips.map((c) => c.prefix));
  const m = input.match(PREFIX);
  const current = m && known.has(m[1].toLowerCase()) ? m[1].toLowerCase() : null;
  const rest = current ? input.slice(m[0].length) : input;

  function pick(prefix) {
    const next = current === prefix ? rest : `${prefix}: ${rest}`;
    moved.current = true;
    setInput(next);
  }

  return (
    <div className="quick-chips" role="group" aria-label="Quick prefixes">
      {chips.map((c) => (
        <button key={c.prefix} type="button" className={`quick-chip${current === c.prefix ? " on" : ""}`}
          aria-pressed={current === c.prefix} onClick={() => pick(c.prefix)}
          onMouseDown={(e) => e.preventDefault() /* keep the input focused, so a phone keyboard stays up */}
          title={c.uses ? `Starts the message with "${c.prefix}:". Used ${c.uses} time${c.uses > 1 ? "s" : ""} lately.` : `Starts the message with "${c.prefix}:"`}>
          {c.label}
        </button>
      ))}
    </div>
  );
}
