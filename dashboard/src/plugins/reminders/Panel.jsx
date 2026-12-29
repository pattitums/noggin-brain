import { useEffect, useState } from "react";
import { api } from "../../core/api.js";

const fmt = (iso) => new Date(iso + "T00:00").toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });

export default function RemindersPanel({ version, onChange }) {
  const [items, setItems] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api("/api/reminders/upcoming").then((d) => { setItems(d); setError(""); }).catch((e) => setError(e.message));
  }, [version]);

  async function paid(bill, item) {
    try {
      await api(`/api/money/bills/${bill.id}/paid`, { method: "POST", body: { month: item.due.slice(0, 7), paid: true } });
      onChange();
    } catch (e) { setError(e.message); }
  }

  const when = (d) => (d > 0 ? `in ${d} day${d > 1 ? "s" : ""}` : d === 0 ? "today" : `${-d} day${d < -1 ? "s" : ""} late`);

  return (
    <div>
      <div className="row">
        <h2 className="tab-title">Bills due</h2>
        <button className="ghost" onClick={() => api("/api/reminders/check", { method: "POST" }).then(onChange)}>Check now</button>
      </div>
      {error && <p className="error">{error}</p>}
      {items && items.length === 0 && <p className="muted">No 15th or 30th due date in the next few days.</p>}
      {items?.map((item) => (
        <div key={item.due + item.cycle}>
          <h3>{item.cycle} · {fmt(item.due)} · {when(item.days_left)}</h3>
          <ul className="list">
            {item.unpaid.map((b) => (
              <li key={b.id}><a href={b.url} target="_blank" rel="noreferrer">{b.name}</a>
                <button className="small" onClick={() => paid(b, item)}>Mark paid</button></li>
            ))}
            {item.unpaid.length === 0 && <li className="ok-text">All paid ✓</li>}
          </ul>
        </div>
      ))}
    </div>
  );
}
