import { useState } from "react";

const ROWS = [
  ["# Heading", "Heading (## smaller)"],
  ["**bold**  *italic*", "Bold, italic"],
  ["~~strike~~", "Crossed out"],
  ["- item", "Bullet list"],
  ["1. item", "Numbered list"],
  ["- [ ] task", "Checkbox"],
  ["[text](https://…)", "Link"],
  ["[[Note name]]", "Link to a note"],
  ["> quote", "Quote"],
  ["`code`", "Inline code"],
];

// A small "Markdown?" button that shows a cheat-sheet.
export default function MarkdownHelp({ shortcuts }) {
  const [open, setOpen] = useState(false);
  return (
    <span className="md-help">
      <button type="button" className="ghost small" aria-expanded={open} onClick={() => setOpen(!open)}
        title="Markdown cheat-sheet">Markdown?</button>
      {open && (
        <div className="md-help-pop" role="dialog" aria-label="Markdown cheat-sheet">
          <table><tbody>{ROWS.map(([code, what]) => <tr key={code}><td><code>{code}</code></td><td>{what}</td></tr>)}</tbody></table>
          <p className="muted small-text">A blank line starts a new paragraph.{shortcuts && <> {shortcuts}</>}</p>
        </div>
      )}
    </span>
  );
}
