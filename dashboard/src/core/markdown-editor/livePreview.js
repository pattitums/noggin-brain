import { syntaxTree } from "@codemirror/language";
import { RangeSetBuilder } from "@codemirror/state";
import { Decoration, ViewPlugin, WidgetType } from "@codemirror/view";
import { HighlightStyle } from "@codemirror/language";
import { tags as t } from "@lezer/highlight";

// Live preview, the way Obsidian does it: the text stays plain Markdown, but outside the line
// you are on the marks (#, **, `, [](…)) are hidden and the text is drawn as it will read:
// headings big, bold bold, links as links, "- [ ]" as a checkbox you can tick. Put the cursor
// on a line and its marks come back so you can edit them.

// Inline styles come from the syntax tree, so they also show on the line you are editing.
export const markdownStyle = HighlightStyle.define([
  { tag: t.strong, fontWeight: "700" },
  { tag: t.emphasis, fontStyle: "italic" },
  { tag: t.strikethrough, textDecoration: "line-through" },
  { tag: t.link, class: "cm-md-link" },
  { tag: t.url, class: "cm-md-url" },
  { tag: t.monospace, class: "cm-md-code" },
  { tag: t.processingInstruction, class: "cm-md-mark" }, // the marks themselves: # ** ` > -
  { tag: t.contentSeparator, class: "cm-md-mark" },
  { tag: t.quote, class: "cm-md-quote-text" },
]);

class Bullet extends WidgetType {
  eq() { return true; }
  toDOM() {
    const s = document.createElement("span");
    s.className = "cm-md-bullet";
    s.textContent = "•";
    return s;
  }
}

class Checkbox extends WidgetType {
  constructor(checked, from) { super(); this.checked = checked; this.from = from; }
  eq(o) { return o.checked === this.checked && o.from === this.from; }
  toDOM(view) {
    const box = document.createElement("input");
    box.type = "checkbox";
    box.className = "cm-md-check";
    box.checked = this.checked;
    box.setAttribute("aria-label", this.checked ? "Done. Click to untick." : "To do. Click to tick.");
    box.addEventListener("mousedown", (e) => {
      e.preventDefault();
      const at = this.from + 1; // the space or x between [ and ]
      view.dispatch({ changes: { from: at, to: at + 1, insert: this.checked ? " " : "x" } });
    });
    return box;
  }
  ignoreEvent() { return false; }
}

class Rule extends WidgetType {
  eq() { return true; }
  toDOM() { const s = document.createElement("span"); s.className = "cm-md-hr"; return s; }
}

const hide = Decoration.replace({});
const HIDDEN_MARKS = new Set(["EmphasisMark", "CodeMark", "StrikethroughMark", "LinkMark"]);
const WIKI = /\[\[([^[\]\n]+?)\]\]/g;

// The line numbers the selection touches: those show their raw Markdown.
function activeLines(state) {
  const lines = new Set();
  for (const r of state.selection.ranges) {
    const a = state.doc.lineAt(r.from).number;
    const b = state.doc.lineAt(r.to).number;
    for (let n = a; n <= b; n++) lines.add(n);
  }
  return lines;
}

// Where the YAML frontmatter at the top ends (a position), or -1.
function frontmatterEnd(doc) {
  if (doc.lines < 2 || doc.line(1).text !== "---") return -1;
  for (let n = 2; n <= Math.min(doc.lines, 200); n++) {
    if (/^(---|\.\.\.)\s*$/.test(doc.line(n).text)) return doc.line(n).to;
  }
  return -1;
}

function build(view) {
  const { state } = view;
  const { doc } = state;
  const focused = view.hasFocus;
  const active = focused ? activeLines(state) : new Set();
  const lineOf = (pos) => doc.lineAt(pos).number;
  const raw = (pos) => active.has(lineOf(pos));
  const lineDecos = [];  // [from, deco]
  const marks = [];      // [from, to, deco]
  const fmEnd = frontmatterEnd(doc);

  if (fmEnd >= 0) {
    for (let p = 0; p <= fmEnd;) {
      const line = doc.lineAt(p);
      lineDecos.push([line.from, Decoration.line({ class: "cm-md-front" })]);
      p = line.to + 1;
    }
  }

  for (const { from, to } of view.visibleRanges) {
    // [[Wiki links]] first: the grammar reads their inner [ ] as a link, which they are not.
    const wikis = [...doc.sliceString(from, to).matchAll(WIKI)].map((m) => [from + m.index, from + m.index + m[0].length, m]);
    const inWiki = (a, b) => wikis.some(([wa, wb]) => a < wb && b > wa);
    syntaxTree(state).iterate({
      from, to,
      enter: (node) => {
        const name = node.name;
        if (node.from <= fmEnd) return name === "Document" ? undefined : false;
        if ((name === "Link" || name === "LinkMark" || name === "LinkLabel") && inWiki(node.from, node.to)) return false;
        const h = /^(ATX|Setext)Heading(\d)$/.exec(name);
        if (h) {
          lineDecos.push([doc.lineAt(node.from).from, Decoration.line({ class: `cm-md-h cm-md-h${h[2]}` })]);
          return undefined;
        }
        if (name === "HeaderMark" && !raw(node.from)) {
          const line = doc.lineAt(node.from);
          // "# " at the start of the line: hide the hashes and the space after them.
          if (node.from === line.from || /^\s*$/.test(doc.sliceString(line.from, node.from))) {
            const end = Math.min(line.to, node.to + (doc.sliceString(node.to, node.to + 1) === " " ? 1 : 0));
            marks.push([node.from, end, hide]);
          } else marks.push([node.from, node.to, hide]); // closing ###
          return undefined;
        }
        if (name === "FencedCode" || name === "CodeBlock") {
          for (let p = node.from; p <= node.to;) {
            const line = doc.lineAt(p);
            lineDecos.push([line.from, Decoration.line({ class: "cm-md-codeblock" })]);
            p = line.to + 1;
          }
          return false;
        }
        if (name === "Blockquote") {
          for (let p = node.from; p <= node.to;) {
            const line = doc.lineAt(p);
            lineDecos.push([line.from, Decoration.line({ class: "cm-md-quote" })]);
            p = line.to + 1;
          }
          return undefined;
        }
        if (name === "QuoteMark" && !raw(node.from)) {
          const end = doc.sliceString(node.to, node.to + 1) === " " ? node.to + 1 : node.to;
          marks.push([node.from, end, hide]);
          return undefined;
        }
        if (name === "HorizontalRule" && !raw(node.from)) {
          marks.push([node.from, node.to, Decoration.replace({ widget: new Rule() })]);
          return undefined;
        }
        if (name === "ListMark" && !raw(node.from)) {
          const text = doc.sliceString(node.from, node.to);
          const after = doc.sliceString(node.to, node.to + 5);
          const task = /^ \[([ xX])\]/.exec(after);
          if (task) {
            // "- [ ] " becomes one checkbox; the text after it stays editable.
            const boxFrom = node.to + 1;
            marks.push([node.from, boxFrom + 3, Decoration.replace({ widget: new Checkbox(task[1] !== " ", boxFrom) })]);
            if (task[1] !== " ") {
              const line = doc.lineAt(node.from);
              if (boxFrom + 4 < line.to) marks.push([boxFrom + 4, line.to, Decoration.mark({ class: "cm-md-done" })]);
            }
          } else if (/^[-*+]$/.test(text)) {
            marks.push([node.from, node.to, Decoration.replace({ widget: new Bullet() })]);
          }
          return undefined;
        }
        if (name === "TaskMarker") return undefined;
        if (HIDDEN_MARKS.has(name) && !raw(node.from)) {
          marks.push([node.from, node.to, hide]);
          return undefined;
        }
        if (name === "URL" && !raw(node.from)) {
          const parent = node.node.parent;
          // [text](url): hide the url; <url> and bare urls stay visible.
          if (parent && (parent.name === "Link" || parent.name === "Image") && doc.sliceString(node.from - 1, node.from) === "(") {
            marks.push([node.from, node.to, hide]);
          }
          return undefined;
        }
        if (name === "LinkTitle" && !raw(node.from)) { marks.push([node.from, node.to, hide]); return undefined; }
        return undefined;
      },
    });

    // [[Wiki links]] aren't in the Markdown grammar: show them as links, brackets hidden.
    for (const [a, b, m] of wikis) {
      if (a <= fmEnd) continue;
      const pipe = m[1].indexOf("|");
      if (raw(a)) { marks.push([a, b, Decoration.mark({ class: "cm-md-wiki" })]); continue; }
      marks.push([a, a + 2 + (pipe >= 0 ? pipe + 1 : 0), hide]);
      marks.push([a + 2 + (pipe >= 0 ? pipe + 1 : 0), b - 2, Decoration.mark({ class: "cm-md-wiki" })]);
      marks.push([b - 2, b, hide]);
    }
  }

  // Line decorations go first at each position; ranges must be added in order.
  const all = [
    ...lineDecos.map(([f, d]) => ({ from: f, to: f, deco: d, line: 0 })),
    ...marks.filter(([f, tt]) => tt > f).map(([f, tt, d]) => ({ from: f, to: tt, deco: d, line: 1 })),
  ].sort((x, y) => x.from - y.from || x.line - y.line || (x.deco.startSide - y.deco.startSide) || x.to - y.to);
  const builder = new RangeSetBuilder();
  const seenLine = new Set();
  let lastReplaceEnd = -1;
  for (const r of all) {
    if (r.line === 0) {
      if (seenLine.has(`${r.from}:${r.deco.spec.class}`)) continue;
      seenLine.add(`${r.from}:${r.deco.spec.class}`);
    } else if (r.deco.spec.widget !== undefined || r.deco === hide) {
      if (r.from < lastReplaceEnd) continue; // never overlap two hidden ranges
      lastReplaceEnd = r.to;
    }
    builder.add(r.from, r.to, r.deco);
  }
  return builder.finish();
}

export const livePreview = ViewPlugin.fromClass(class {
  constructor(view) { this.decorations = build(view); }
  update(u) {
    if (u.docChanged || u.viewportChanged || u.selectionSet || u.focusChanged || syntaxTree(u.startState) !== syntaxTree(u.state)) {
      this.decorations = build(u.view);
    }
  }
}, { decorations: (v) => v.decorations });

