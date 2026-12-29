import { ago } from "./cache.js";

// One line under a panel's heading when it shows a saved copy instead of fresh data.
export default function OfflineNote({ savedAt, what = "this", error }) {
  if (!savedAt) return null;
  return (
    <p className="offline-note" title={error || undefined}>
      Offline copy of {what} from {ago(savedAt)}. It may be out of date.
    </p>
  );
}
