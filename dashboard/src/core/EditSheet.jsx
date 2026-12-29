import { useId, useState } from "react";
import Sheet from "./Sheet.jsx";
import { Busy } from "./Spinner.jsx";

// The one pop-up for changing an entry anywhere in Noggin: a bottom sheet on a phone, a card in the
// middle on a wider screen. The fields go in `children`; the buttons are always the same:
// Delete (tap twice) on the left, Cancel and Save on the right, kept in view at the bottom.
//
// onSave and onDelete may be async. While they run the buttons are off; if one throws, its message
// shows above the buttons and the pop-up stays open. Closing after a save is up to the caller
// (usually through onSaved/onClose), so a save that changed nothing can simply close.
//
// - `after`: things that sit below the form but aren't part of it, such as a task's subtasks.
// - `note`: one quiet line above the buttons, e.g. where the change is saved.
// - Leave out onDelete for something new or that can't be deleted.
export default function EditSheet({
  title, onClose, onSave, onDelete, children, after, note, accent, className = "",
  saveLabel = "Save", savingLabel = "Saving…", deleteLabel = "Delete", canSave = true, busy: outerBusy = false,
}) {
  const id = useId();
  const [busy, setBusy] = useState(null); // null | "save" | "delete"
  const [armed, setArmed] = useState(false);
  const [error, setError] = useState("");
  const off = !!busy || outerBusy;

  async function run(kind, fn) {
    setBusy(kind); setError("");
    try { await fn(); }
    catch (e) { setError(e.message || String(e)); setArmed(false); }
    setBusy(null);
  }

  function save(e) {
    e.preventDefault();
    if (!off && canSave) run("save", onSave);
  }

  function remove() {
    if (!armed) { setArmed(true); return; } // a second tap deletes
    run("delete", onDelete);
  }

  return (
    <Sheet title={title} onClose={onClose} accent={accent}>
      <form id={id} className={`edit-form ${className}`.trim()} onSubmit={save}>{children}</form>
      {after}
      {error && <p className="error" role="alert">{error}</p>}
      {note && <p className="muted small-text edit-note">{note}</p>}
      <div className="edit-actions">
        {onDelete && (
          <button type="button" className={`ghost danger${armed ? " armed" : ""}`} onClick={remove} disabled={off}
            onBlur={() => setArmed(false)}>
            {busy === "delete" ? <Busy>Deleting…</Busy> : armed ? "Tap again to delete" : deleteLabel}
          </button>
        )}
        <span className="grow" />
        <button type="button" className="ghost" onClick={onClose} disabled={!!busy}>Cancel</button>
        <button type="submit" form={id} disabled={off || !canSave}>{busy === "save" ? <Busy>{savingLabel}</Busy> : saveLabel}</button>
      </div>
    </Sheet>
  );
}
