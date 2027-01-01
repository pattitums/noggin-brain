import { useEffect, useState } from "react";
import { api } from "../../core/api.js";
import { Loading } from "../../core/Spinner.jsx";

const fmt = (iso) => new Date(iso + "T00:00").toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });

export default function RemindersPanel({ version, onChange }) {
  const [items, setItems] = useState(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState([]);

  useEffect(() => {
    api("/api/reminders/upcoming").then((d) => { setItems(d); setError(""); }).catch((e) => setError(e.message));
  }, [version]);

  async function paid(bill, item) {
    const key = bill.id + item.due;
    setSaving((s) => [...s, key]);
    try {
      await api(`/api/money/bills/${bill.id}/paid`, { method: "POST", body: { month: item.due.slice(0, 7), paid: true } });
      setItems((all) => all.map((i) => (i.due === item.due ? { ...i, unpaid: i.unpaid.filter((b) => b.id !== bill.id) } : i)));
      onChange();
    } catch (e) { setError(e.message); }
    setSaving((s) => s.filter((k) => k !== key));
  }

  const when = (d) => (d > 0 ? `In ${d} day${d > 1 ? "s" : ""}` : d === 0 ? "Today" : `${-d} day${d < -1 ? "s" : ""} late`);

  // Oldest due date first, so what's late is on top.
  const rows = items?.flatMap((item) => item.unpaid.map((bill) => ({ bill, item }))) ?? [];
  const late = rows.filter((r) => r.item.days_left < 0).length;
  const counts = [late && `${late} late`, rows.length - late && `${rows.length - late} due soon`].filter(Boolean).join(" · ");

  return (
    <div>
      <div className="row">
        <h2 className="tab-title">Bills due</h2>
        <button className="ghost" onClick={() => api("/api/reminders/check", { method: "POST" }).then(onChange)}>Check now</button>
      </div>
      {error && <p className="error">{error}</p>}
      {!items && !error && <Loading />}
      {items && rows.length === 0 && <p className="ok-text">Nothing unpaid from the last 15th and 30th, or due in the next few days. ✓</p>}
      {rows.length > 0 && (
        <>
          <p className="muted small-text">{counts}</p>
          <table className="table bills-due">
            <thead><tr><th>Bill</th><th className="due-col">Due</th><th>Status</th><th><span className="sr-only">Mark paid</span></th></tr></thead>
            <tbody>
              {rows.map(({ bill, item }) => (
                <tr key={bill.id + item.due}>
                  <td>
                    {bill.url ? <a href={bill.url} target="_blank" rel="noreferrer">{bill.name}</a> : bill.name}
                    <span className="due-line muted">{fmt(item.due)}</span>
                  </td>
                  <td className="due-col">{fmt(item.due)}</td>
                  <td className={item.days_left < 0 ? "late" : ""}>{when(item.days_left)}</td>
                  <td><button className="small" disabled={saving.includes(bill.id + item.due)} aria-label={`Mark ${bill.name} paid`}
                    onClick={() => paid(bill, item)}>Mark paid</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </div>
  );
}
