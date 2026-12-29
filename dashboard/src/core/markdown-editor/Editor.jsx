import { defaultKeymap, history, historyKeymap, indentLess, indentMore } from "@codemirror/commands";
import { markdown, markdownLanguage } from "@codemirror/lang-markdown";
import { syntaxHighlighting } from "@codemirror/language";
import { EditorState, Prec } from "@codemirror/state";
import { EditorView, keymap, placeholder as placeholderExt } from "@codemirror/view";
import { useEffect, useRef, useState } from "react";
import { LinkPicker, NOTHING, linkMarkdown, useLinkSearch } from "../LinkField.jsx";
import MarkdownHelp from "../MarkdownHelp.jsx";
import { insertLink, linePrefix, startWikiLink, wrap } from "./format.js";
import { livePreview, markdownStyle } from "./livePreview.js";

const TRIGGER = /\[\[([^[\]\n]{0,80})$/;
const mac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);
const MOD = mac ? "⌘" : "Ctrl+";

const TOOLS = [
  { id: "bold", label: "B", title: `Bold (${MOD}B)`, run: (v) => wrap(v, "**") },
  { id: "italic", label: "I", title: `Italic (${MOD}I)`, run: (v) => wrap(v, "*") },
  { id: "strike", label: "S", title: "Strikethrough", run: (v) => wrap(v, "~~") },
  { id: "heading", label: "H", title: "Heading (click again for smaller)", run: (v) => linePrefix(v, "heading") },
  { sep: true },
  { id: "bullet", label: "•", title: "Bullet list", run: (v) => linePrefix(v, "bullet") },
  { id: "number", label: "1.", title: "Numbered list", run: (v) => linePrefix(v, "number") },
  { id: "task", label: "☐", title: "Checkbox", run: (v) => linePrefix(v, "task") },
  { id: "quote", label: "❝", title: "Quote", run: (v) => linePrefix(v, "quote") },
  { sep: true },
  { id: "link", label: "Link", title: `Web link (${MOD}K)`, run: insertLink },
  { id: "wiki", label: "[[ ]]", title: "Link a note, page or task", run: startWikiLink },
  { id: "code", label: "</>", title: `Code (${MOD}E)`, run: (v) => wrap(v, "`", "code") },
];

// A Markdown editor with live preview (see livePreview.js), a formatting toolbar, a cheat-sheet,
// and the same [[ link picker as LinkField. The value is the plain Markdown text.
export default function Editor({ value, onValue, wikiScope, placeholder, label, autoFocus, className = "", ref }) {
  const host = useRef(null);
  const body = useRef(null);
  const view = useRef(null);
  const latest = useRef({ onValue, wikiScope });
  const sent = useRef(value); // the last text this editor reported, so its own echo isn't applied back
  latest.current = { onValue, wikiScope };
  const [open, setOpen] = useState(null);
  const [found, setFound] = useState(NOTHING);
  const [active, setActive] = useState(0);
  const picker = useRef({});
  picker.current = { open, found, active };

  useLinkSearch(open, setFound, setActive);

  function pick(item) {
    const v = view.current;
    const o = picker.current.open;
    if (!v || !o) return;
    const caret = v.state.selection.main.head;
    const to = v.state.sliceDoc(caret, caret + 2) === "]]" ? caret + 2 : caret;
    const md = linkMarkdown(item, latest.current.wikiScope);
    v.dispatch({ changes: { from: o.start, to, insert: md }, selection: { anchor: o.start + md.length }, userEvent: "input.complete" });
    setOpen(null);
    v.focus();
  }
  const pickRef = useRef(pick);
  pickRef.current = pick;

  useEffect(() => {
    // Look back from the cursor for an unfinished [[ … on this line, and place the picker under it.
    function check(v) {
      const r = v.state.selection.main;
      if (!r.empty || !v.hasFocus) { setOpen(null); return; }
      const line = v.state.doc.lineAt(r.head);
      const m = TRIGGER.exec(v.state.sliceDoc(line.from, r.head));
      if (!m) { setOpen(null); return; }
      const start = r.head - m[0].length;
      const c = v.coordsAtPos(start);
      const box = body.current.getBoundingClientRect();
      const width = Math.min(380, box.width);
      const at = c ? { top: c.bottom - box.top, left: Math.max(0, Math.min(c.left - box.left, box.width - width)), width } : { top: 0, left: 0, width };
      setOpen((o) => (o && o.start === start && o.query === m[1] ? o : { query: m[1], start, at }));
    }

    const pickerKeys = Prec.highest(keymap.of([
      ...["ArrowDown", "ArrowUp"].map((key) => ({ key, run: () => {
        const { open: o, found: f } = picker.current;
        if (!o || !f.results.length) return false;
        const n = f.results.length;
        setActive((a) => (a + (key === "ArrowDown" ? 1 : n - 1)) % n);
        return true;
      } })),
      ...["Enter", "Tab"].map((key) => ({ key, run: () => {
        const { open: o, found: f, active: a } = picker.current;
        if (!o || !f.results.length) return false;
        pickRef.current(f.results[a]);
        return true;
      } })),
      { key: "Escape", run: () => { if (!picker.current.open) return false; setOpen(null); return true; } },
    ]));

    const formatKeys = keymap.of([
      { key: "Mod-b", run: (v) => wrap(v, "**") },
      { key: "Mod-i", run: (v) => wrap(v, "*") },
      { key: "Mod-e", run: (v) => wrap(v, "`", "code") },
      { key: "Mod-k", run: insertLink },
      { key: "Tab", run: indentMore, shift: indentLess },
    ]);

    const v = new EditorView({
      parent: host.current,
      state: EditorState.create({
        doc: value,
        extensions: [
          pickerKeys,
          history(),
          markdown({ base: markdownLanguage }),
          syntaxHighlighting(markdownStyle),
          livePreview,
          EditorView.lineWrapping,
          EditorState.tabSize.of(4),
          placeholderExt(placeholder || ""),
          EditorView.contentAttributes.of({ "aria-label": label || "Markdown", spellcheck: "true", autocapitalize: "sentences", "aria-multiline": "true" }),
          formatKeys,
          keymap.of([...defaultKeymap, ...historyKeymap]),
          EditorView.updateListener.of((u) => {
            if (u.docChanged) { sent.current = u.state.doc.toString(); latest.current.onValue(sent.current); }
            if (u.docChanged || u.selectionSet || u.focusChanged) check(u.view);
          }),
        ],
      }),
    });
    view.current = v;
    if (typeof ref === "function") ref(v);
    else if (ref) ref.current = v;
    if (autoFocus) v.focus();
    return () => { v.destroy(); view.current = null; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // A new value from outside (the form was cleared, the note reloaded) replaces the text.
  useEffect(() => {
    const v = view.current;
    if (v && value !== sent.current && value !== v.state.doc.toString()) {
      sent.current = value;
      v.dispatch({ changes: { from: 0, to: v.state.doc.length, insert: value } });
    }
  }, [value]);

  // When the toolbar is too narrow for every button, its right edge fades so you can tell it scrolls.
  const tools = useRef(null);
  const [toolsMore, setToolsMore] = useState(false);
  const checkTools = () => { const t = tools.current; if (t) setToolsMore(t.scrollLeft + t.clientWidth < t.scrollWidth - 2); };
  useEffect(() => {
    checkTools();
    const ro = typeof ResizeObserver === "function" ? new ResizeObserver(checkTools) : null;
    if (ro && tools.current) ro.observe(tools.current);
    return () => ro?.disconnect();
  }, []);

  const run = (tool) => (e) => { e.preventDefault(); if (view.current) tool.run(view.current); };
  return (
    <div className={`md-editor ${className}`}>
      <div className="md-toolbar">
        <div className={`md-tools${toolsMore ? " more-right" : ""}`} role="toolbar" aria-label="Formatting" ref={tools} onScroll={checkTools}>
        {TOOLS.map((tool, i) => tool.sep
          ? <span key={i} className="md-sep" aria-hidden="true" />
          : (
            <button key={tool.id} type="button" className={`md-tool md-${tool.id}`} title={tool.title} aria-label={tool.title}
              onMouseDown={(e) => e.preventDefault()} onClick={run(tool)}>{tool.label}</button>
          ))}
        </div>
        <span className="md-toolbar-end"><MarkdownHelp shortcuts={`Shortcuts: ${MOD}B bold, ${MOD}I italic, ${MOD}K link, ${MOD}E code.`} /></span>
      </div>
      <div className="md-body" ref={body}>
        <div className="md-host" ref={host} />
        {open && <LinkPicker at={open.at} query={open.query} found={found} active={active} setActive={setActive} pick={pick} />}
      </div>
    </div>
  );
}
