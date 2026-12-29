import { lazy, Suspense } from "react";

// The live-preview Markdown editor (core/markdown-editor/Editor.jsx). It loads the first time
// it is shown, so the rest of the dashboard stays small; until then a plain box holds the text.
const Editor = lazy(() => import("./markdown-editor/Editor.jsx"));

export default function MarkdownEditor(props) {
  return (
    <Suspense fallback={
      <div className={`md-editor loading ${props.className || ""}`}>
        <div className="md-toolbar" aria-hidden="true" />
        <textarea className="md-fallback" value={props.value} readOnly aria-label={props.label} placeholder={props.placeholder} />
      </div>
    }>
      <Editor {...props} />
    </Suspense>
  );
}
