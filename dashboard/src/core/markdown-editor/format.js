import { EditorSelection } from "@codemirror/state";

// Toolbar and shortcut actions. Each one edits the Markdown text, so files stay plain Markdown.

// **bold**, *italic*, `code`, ~~strike~~: wrap the selection, or unwrap it if it already is.
export function wrap(view, mark, placeholder = "text") {
  const { state } = view;
  const tr = state.changeByRange((r) => {
    const n = mark.length;
    const before = state.sliceDoc(r.from - n, r.from);
    const after = state.sliceDoc(r.to, r.to + n);
    if (before === mark && after === mark) {
      return {
        changes: [{ from: r.from - n, to: r.from }, { from: r.to, to: r.to + n }],
        range: EditorSelection.range(r.from - n, r.to - n),
      };
    }
    const text = r.empty ? placeholder : state.sliceDoc(r.from, r.to);
    return {
      changes: { from: r.from, to: r.to, insert: mark + text + mark },
      range: EditorSelection.range(r.from + n, r.from + n + text.length),
    };
  });
  view.dispatch(state.update(tr, { scrollIntoView: true, userEvent: "input.format" }));
  view.focus();
  return true;
}

const PREFIX = /^(\s*)(#{1,6} |> |[-*+] \[[ xX]\] |[-*+] |\d+[.)] )?/;

// Put a prefix ("# ", "- ", "1. ", "- [ ] ", "> ") on each selected line, or take it off if
// every line already has it. Headings cycle # → ## → ### → plain.
export function linePrefix(view, kind) {
  const { state } = view;
  const lines = [];
  for (const r of state.selection.ranges) {
    for (let p = r.from; p <= r.to;) {
      const line = state.doc.lineAt(p);
      if (!lines.some((l) => l.from === line.from)) lines.push(line);
      p = line.to + 1;
    }
  }
  const current = lines.map((l) => PREFIX.exec(l.text)[2] || "");
  const has = (pre) => {
    if (kind === "heading") return /^#{1,6} $/.test(pre);
    if (kind === "bullet") return /^[-*+] $/.test(pre);
    if (kind === "number") return /^\d+[.)] $/.test(pre);
    if (kind === "task") return /^[-*+] \[[ xX]\] $/.test(pre);
    return pre === "> ";
  };
  const all = current.every(has);
  const changes = lines.map((line, i) => {
    const [, indent, pre = ""] = PREFIX.exec(line.text);
    const at = line.from + indent.length;
    let next;
    if (kind === "heading") {
      const level = /^(#+) $/.exec(pre)?.[1].length || 0;
      next = level >= 3 ? "" : `${"#".repeat(level + 1)} `;
    } else if (all) next = "";
    else next = { bullet: "- ", number: `${i + 1}. `, task: "- [ ] ", quote: "> " }[kind];
    return { from: at, to: at + pre.length, insert: next };
  });
  // The cursor moves past a new prefix, so you type after "- [ ] ", not before it.
  const set = state.changes(changes);
  view.dispatch({ changes: set, selection: state.selection.map(set, 1), scrollIntoView: true, userEvent: "input.format" });
  view.focus();
  return true;
}

// [text](https://) with the url selected, so you can paste it straight in.
export function insertLink(view) {
  const { state } = view;
  const r = state.selection.main;
  const text = r.empty ? "text" : state.sliceDoc(r.from, r.to);
  const url = "https://";
  const insert = `[${text}](${url})`;
  const urlFrom = r.from + text.length + 3;
  view.dispatch({
    changes: { from: r.from, to: r.to, insert },
    selection: r.empty ? EditorSelection.range(r.from + 1, r.from + 1 + text.length) : EditorSelection.range(urlFrom, urlFrom + url.length),
    scrollIntoView: true, userEvent: "input.format",
  });
  view.focus();
  return true;
}

// Types [[ at the cursor, which opens the link picker.
export function startWikiLink(view) {
  const r = view.state.selection.main;
  view.dispatch({ changes: { from: r.from, to: r.to, insert: "[[" }, selection: { anchor: r.from + 2 }, userEvent: "input.type" });
  view.focus();
  return true;
}
