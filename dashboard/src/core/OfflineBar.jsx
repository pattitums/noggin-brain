import { useState } from "react";
import { ago, dropOutboxItem, failedOutbox, pending } from "./cache.js";

// A strip under the header: offline (showing saved copies) and/or changes waiting to be sent.
// signIn: the Cloudflare Access sign-in expired (docs/cloudflare-tunnel.md); reloading signs in again.
export default function OfflineBar({ offline, signIn, savedAt, waiting, onRetry }) {
  const [open, setOpen] = useState(false);
  const failed = failedOutbox();
  if (!offline && !waiting && !failed.length) return null;
  const items = [...pending(), ...failed];
  return (
    <div className={`offline-bar ${offline ? "is-offline" : ""}`} role="status">
      <div className="offline-row">
        <span>
          {signIn ? <><b>Signed out.</b> Your sign-in has expired. Showing what was saved in this browser{savedAt ? ` (${ago(savedAt)})` : ""}.</>
            : offline ? <><b>Offline.</b> Showing what was saved in this browser{savedAt ? ` (${ago(savedAt)})` : ""}.</> : <b>Back online.</b>}
          {waiting > 0 && <> {waiting} change{waiting > 1 ? "s" : ""} will be sent when you're back online.</>}
          {failed.length > 0 && <> {failed.length} couldn't be sent.</>}
        </span>
        <span className="offline-actions">
          {items.length > 0 && <button type="button" className="ghost small" onClick={() => setOpen(!open)}>{open ? "Hide" : "Show"}</button>}
          {signIn
            ? <button type="button" className="ghost small" onClick={() => window.location.reload()}>Sign in again</button>
            : <button type="button" className="ghost small" onClick={onRetry}>Retry</button>}
        </span>
      </div>
      {open && (
        <ul className="list compact outbox">
          {items.map((i) => (
            <li key={i.id}>
              <span>{i.label}</span>
              <span className="muted small-text"> · {i.error ? `not sent: ${i.error}` : `waiting since ${ago(i.queuedAt)}`}</span>
              <button type="button" className="ghost small" onClick={() => { dropOutboxItem(i.id); onRetry(); }}>Discard</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
