import { useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import Icon from "./Icon.jsx";
import { kindOf } from "./Kind.jsx";
import { PLUGINS } from "../plugins/index.js";
import { Loading } from "./Spinner.jsx";

// A textarea (or input) where typing [[ opens a picker that searches everything a note can
// link to: notes, pages, objects and tasks from every plugin that offers links
// (GET /api/links). Picking one writes a Markdown link at the cursor:
//   [[Note name]]       for a note in the same notes folder (wikiScope), as Obsidian does
//   [Title](https://…)  for anything else, so the link opens the item where it lives.
// Use it like the plain element, with onValue(text) in place of onChange.

const TRIGGER = /\[\[([^[\]\n]{0,80})$/;

export function linkMarkdown(item, wikiScope) {
  if (item.wikilink && wikiScope && (wikiScope === "*" || item.scope === wikiScope)) {
    const alias = item.title !== item.wikilink ? `|${item.title.replace(/[[\]|]/g, "")}` : "";
    return `[[${item.wikilink}${alias}]]`;
  }
  const label = item.title.replace(/([[\]\\])/g, "\\$1");
  const url = (item.url || "").replace(/ /g, "%20").replace(/\(/g, "%28").replace(/\)/g, "%29");
  return `[${label}](${url})`;
}

// Where the caret is, in pixels inside the field, measured on a hidden copy of its text.
function caretPoint(el) {
  const cs = window.getComputedStyle(el);
  const div = document.createElement("div");
  for (const p of ["boxSizing", "width", "fontFamily", "fontSize", "fontWeight", "lineHeight", "letterSpacing",
    "paddingTop", "paddingRight", "paddingBottom", "paddingLeft", "borderTopWidth", "borderLeftWidth", "tabSize"]) {
    div.style[p] = cs[p];
  }
  Object.assign(div.style, { position: "absolute", visibility: "hidden", top: "0", left: "-9999px", overflow: "hidden",
    whiteSpace: el.tagName === "INPUT" ? "pre" : "pre-wrap", overflowWrap: "break-word" });
  div.textContent = el.value.slice(0, el.selectionStart);
  const mark = document.createElement("span");
  mark.textContent = "​";
  div.appendChild(mark);
  document.body.appendChild(div);
  const lineHeight = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.4;
  const width = el.offsetWidth;
  const picker = Math.min(380, width);
  const left = Math.max(0, Math.min(mark.offsetLeft - el.scrollLeft, width - picker)); // keep the picker inside the field's width
  const point = { top: mark.offsetTop - el.scrollTop + lineHeight, left, width: picker };
  document.body.removeChild(div);
  return point;
}

export const NOTHING = { results: [], errors: [], loading: false };

// Searches /api/links for the open picker's query (debounced). Shared with the Markdown editor.
export function useLinkSearch(open, setFound, setActive) {
  useEffect(() => {
    if (!open) return undefined;
    setFound((f) => ({ ...f, loading: true }));
    const t = setTimeout(() => {
      api("/api/links", { params: { q: open.query, limit: 12 } })
        .then((d) => { setFound({ results: d.results, errors: d.errors, loading: false }); setActive(0); })
        .catch((e) => setFound({ results: [], errors: [e.message], loading: false }));
    }, 200);
    return () => clearTimeout(t);
  }, [open?.query, open?.start]); // eslint-disable-line react-hooks/exhaustive-deps
}

const pluginIcon = (id) => PLUGINS.find((p) => p.id === id)?.icon;

// The list of things to link, placed at `at` ({top, left, width}) inside a positioned parent.
export function LinkPicker({ at, query, found, active, setActive, pick }) {
  return (
    <div className="link-picker" id="link-picker" role="listbox" style={{ top: at.top + 4, left: at.left, width: at.width }}
      onMouseDown={(e) => e.preventDefault()}>
      {found.results.map((r, i) => (
        <button type="button" key={`${r.source}:${r.url || r.wikilink}:${i}`} role="option" aria-selected={i === active}
          className={i === active ? "on" : ""} onMouseEnter={() => setActive(i)} onClick={() => pick(r)}>
          <span className="link-icon" style={kindOf(r.kind)?.color ? { color: kindOf(r.kind).color } : undefined}>
            <Icon name={r.source} path={kindOf(r.kind)?.icon || pluginIcon(r.source)} size={16} /></span>
          <span className="link-text"><b>{r.title}</b>
            <span className="muted">{r.source_name}{r.subtitle ? ` · ${r.subtitle}` : ""}</span></span>
        </button>
      ))}
      {!found.loading && !found.results.length && (
        <p className="muted small-text">{query ? `Nothing called “${query}” yet.` : "Type to search your notes, pages and tasks."}</p>
      )}
      {found.loading && !found.results.length && <Loading text="Searching…" small />}
      {found.errors.length > 0 && <p className="muted small-text link-errors">Not searched: {found.errors.join("; ")}</p>}
    </div>
  );
}

export default function LinkField({ as = "textarea", value, onValue, wikiScope, ref, hint = true, onKeyDown, ...rest }) {
  const own = useRef(null);
  const [open, setOpen] = useState(null); // { query, start, at: {top, left} }
  const [found, setFound] = useState(NOTHING);
  const [active, setActive] = useState(0);
  const Tag = as;

  function setRefs(el) {
    own.current = el;
    if (typeof ref === "function") ref(el);
    else if (ref) ref.current = el;
  }

  // Look back from the cursor for an unfinished [[ … on this line.
  function check() {
    const el = own.current;
    if (!el || el.selectionStart !== el.selectionEnd) { setOpen(null); return; }
    const m = TRIGGER.exec(el.value.slice(0, el.selectionStart));
    if (!m) { setOpen(null); return; }
    const start = el.selectionStart - m[0].length;
    setOpen((o) => (o && o.start === start && o.query === m[1] ? o : { query: m[1], start, at: caretPoint(el) }));
  }

  useLinkSearch(open, setFound, setActive);

  function pick(item) {
    const el = own.current;
    const caret = el.selectionStart;
    let after = value.slice(caret);
    if (after.startsWith("]]")) after = after.slice(2);
    const md = linkMarkdown(item, wikiScope);
    const next = value.slice(0, open.start) + md + after;
    onValue(next);
    setOpen(null);
    const pos = open.start + md.length;
    requestAnimationFrame(() => { el.focus(); el.setSelectionRange(pos, pos); });
  }

  function keys(e) {
    if (open && found.results.length) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        const n = found.results.length;
        setActive((a) => (a + (e.key === "ArrowDown" ? 1 : n - 1)) % n);
        return;
      }
      if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); pick(found.results[active]); return; }
    }
    if (open && e.key === "Escape") { e.preventDefault(); e.stopPropagation(); setOpen(null); return; }
    onKeyDown?.(e);
  }

  function startLink() {
    const el = own.current;
    const s = el.selectionStart ?? value.length;
    const next = `${value.slice(0, s)}[[${value.slice(el.selectionEnd ?? s)}`;
    onValue(next);
    requestAnimationFrame(() => { el.focus(); el.setSelectionRange(s + 2, s + 2); check(); });
  }

  return (
    <div className={`link-field ${as}`}>
      <Tag {...rest} ref={setRefs} value={value} onKeyDown={keys}
        onChange={(e) => { onValue(e.target.value); requestAnimationFrame(check); }}
        onClick={check} onKeyUp={(e) => { if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) check(); }}
        onBlur={() => setTimeout(() => setOpen(null), 150)}
        role="combobox" aria-expanded={!!open} aria-autocomplete="list" aria-controls={open ? "link-picker" : undefined} />
      {open && <LinkPicker at={open.at} query={open.query} found={found} active={active} setActive={setActive} pick={pick} />}
      {hint && (
        <p className="muted small-text link-hint">
          Type <code>[[</code> or <button type="button" className="link" onMouseDown={(e) => e.preventDefault()} onClick={startLink}>add a link</button> to
          link a note, page or task.
        </p>
      )}
    </div>
  );
}
