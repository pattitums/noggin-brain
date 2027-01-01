import { useEffect, useRef, useState } from "react";
import { api, money as peso, prefs } from "../../core/api.js";
import { cachedGet, sendOrQueue } from "../../core/cache.js";
import Markdown from "../../core/Markdown.jsx";
import EditSheet from "../../core/EditSheet.jsx";
import OfflineNote from "../../core/OfflineNote.jsx";
import { LEAVE_MS } from "../../core/motion.js";
import { Busy, Loading } from "../../core/Spinner.jsx";
import useMedia from "../../core/useMedia.js";

const SHORT_JOURNAL = 8; // rows shown on a phone before "Show all"
const thisMonth = () => new Date().toISOString().slice(0, 7);

export default function MoneyPanel({ version, onChange }) {
  const [month, setMonth] = useState(thisMonth());
  const [data, setData] = useState(null);
  const [options, setOptions] = useState({ categories: [], payments: [], windfalls: [], income_categories: [] });
  const [error, setError] = useState("");
  const [cmp, setCmp] = useState(null);
  const [util, setUtil] = useState(null);
  const [review, setReview] = useState(null);
  const [writing, setWriting] = useState(false);
  const blank = () => ({ item: "", amount: "", category: "", payment: "", date: dayIso(0), notes: "", windfall: "" });
  const [form, setForm] = useState(blank);
  // "out" logs spending, "in" logs money you received (salary, freelance pay, a gift, a refund).
  const [kind, setKind] = useState("out");
  const blankIn = () => ({ source: "", amount: "", category: "", account: "", date: dayIso(0), notes: "", gross: "" });
  const [inForm, setInForm] = useState(blankIn);
  const [more, setMore] = useState(false); // the date in the expense form (today unless you change it)
  // Expenses you just logged, shown at once: a Notion tracker can take a few seconds to list a new row.
  const [added, setAdded] = useState([]);
  // The expense open in the edit pop-up, and edits shown at once (the tracker may list them a bit later).
  const [editing, setEditing] = useState(null);
  const [edited, setEdited] = useState({});
  const [msg, setMsg] = useState("");
  const [savedAt, setSavedAt] = useState(null); // set while showing an offline copy

  // Every view here is kept in this browser per month, so it can be read offline.
  // Another month starts from "Loading…"; a refresh after a change keeps the page on screen.
  const shownMonth = useRef(null);
  useEffect(() => {
    const fresh = shownMonth.current !== month;
    shownMonth.current = month;
    if (fresh) setData(null);
    cachedGet("/api/money/summary", { month })
      .then((d) => { setData(d.data); setSavedAt(d.offline ? d.savedAt : null); setError(""); })
      .catch((e) => { setSavedAt(null); setError(`${e.message}. No offline copy of ${month} yet: open it once while online.`); });
  }, [month, version]);

  const reviewMonth = useRef(null);
  useEffect(() => {
    if (reviewMonth.current !== month) { setCmp(null); setReview(null); reviewMonth.current = month; }
    cachedGet("/api/money/compare", { month }).then((r) => setCmp(r.data)).catch(() => {});
    cachedGet("/api/money/review", { month }).then((r) => setReview(r.data)).catch(() => {});
  }, [month, version]);

  useEffect(() => {
    cachedGet("/api/money/utilities").then((r) => setUtil(r.data)).catch((e) => setUtil({ error: e.message }));
  }, [version]);

  async function writeReview() {
    setWriting(true);
    try { setReview(await api("/api/money/review", { method: "POST", params: { month } })); }
    catch (err) { setError(err.message); }
    finally { setWriting(false); }
  }

  useEffect(() => {
    // Category and payment options: your list (MONEY_CATEGORIES) and ones used, or the Notion tracker's options.
    cachedGet("/api/money/options").then((r) => setOptions(r.data)).catch(() => {});
  }, [version]);

  const local = data?.store === "local";

  function saved(id, row, note) {
    setEdited((m) => ({ ...m, [rowKey(row)]: row }));
    setEditing(null);
    setMsg(note);
    onChange();
  }

  async function stopBill(b) {
    try { await api(`/api/money/bills/${b.id}`, { method: "DELETE" }); onChange(); }
    catch (err) { setError(err.message); }
  }

  async function addExpense(e) {
    e.preventDefault();
    try {
      const body = {
        item: form.item, amount: Number(form.amount),
        category: form.category ? [form.category] : null, payment: form.payment ? [form.payment] : null,
        date: form.date || dayIso(0), notes: form.notes.trim() || null, windfall: form.windfall.trim() || null,
      };
      const { data: row, queued } = await sendOrQueue("/api/money/expenses", { method: "POST", body },
        `Expense: ${form.item} ${peso(Number(form.amount))}`);
      if (!queued) setAdded((a) => [{ ...body, kind: "out", id: row?.id || `new-${Date.now()}`, url: row?.url || null }, ...a]);
      setForm({ ...blank(), payment: form.payment }); // keep "Paid with": the next one is often paid the same way
      setMsg(queued ? "You're offline. The expense will be logged when you're back online." : "Logged.");
      onChange();
    } catch (err) { setError(err.message); }
  }

  async function addIncome(e) {
    e.preventDefault();
    try {
      const body = {
        source: inForm.source.trim(), amount: Number(inForm.amount), category: inForm.category || null,
        account: inForm.account || null, date: inForm.date || dayIso(0), notes: inForm.notes.trim() || null,
        gross: inForm.gross === "" ? null : Number(inForm.gross),
      };
      const { data: row, queued } = await sendOrQueue("/api/money/income", { method: "POST", body },
        `Money in: ${body.source} ${peso(body.amount)}`);
      if (!queued) setAdded((a) => [{ ...body, kind: "in", item: body.source, category: body.category ? [body.category] : [],
        payment: body.account ? [body.account] : [], id: row?.id || `new-${Date.now()}`, url: row?.url || null }, ...a]);
      setInForm({ ...blankIn(), account: inForm.account });
      setMsg(queued ? "You're offline. It will be logged when you're back online." : "Logged as money in.");
      onChange();
    } catch (err) { setError(err.message); }
  }

  // Moves a bill between the unpaid and paid lists.
  function moveBill(bill, paid) {
    setData((d) => {
      const { unpaid, paid: done } = d.bills;
      const rest = (l) => l.filter((b) => b.id !== bill.id);
      return { ...d, bills: { ...d.bills, unpaid: paid ? rest(unpaid) : [...rest(unpaid), bill], paid: paid ? [...rest(done), bill] : rest(done) } };
    });
  }

  // The tick shows at once; the bill moves to its new place a moment later, so the list
  // doesn't shift under the pointer.
  const [ticking, setTicking] = useState({});
  async function togglePaid(bill, paid) {
    setTicking((t) => ({ ...t, [bill.id]: paid }));
    const settle = () => setTicking(({ [bill.id]: _, ...t }) => t);
    const pause = new Promise((r) => setTimeout(r, LEAVE_MS));
    try {
      const [{ queued }] = await Promise.all([sendOrQueue(`/api/money/bills/${bill.id}/paid`, { method: "POST", body: { month, paid } },
        `${paid ? "Mark paid" : "Mark unpaid"}: ${bill.name} (${month})`), pause]);
      moveBill(bill, paid); settle();
      if (queued) setMsg(`You're offline. ${bill.name} will be marked ${paid ? "paid" : "unpaid"} when you're back online.`);
      else onChange();
    } catch (err) { settle(); setError(err.message); }
  }

  // On a phone a long journal shows its latest rows, so accounts, bills and utilities are within reach.
  const phone = useMedia("(max-width: 760px)");
  const [allRows, setAllRows] = useState(false);
  const rows = data ? shownRows(data.journal || data.recent, added, edited, month) : [];
  const short = phone && !allRows && rows.length > SHORT_JOURNAL + 2;

  const maxCat = Math.max(1, ...(data?.by_category || []).map((c) => c.amount));

  return (
    <div>
      <div className="row">
        <h2 className="tab-title">Money</h2>
        <input type="month" value={month} onChange={(e) => setMonth(e.target.value)} style={{ width: "auto" }} />
      </div>
      {error && <p className="error">{error}</p>}
      <OfflineNote savedAt={savedAt} what={new Date(`${month}-01T00:00`).toLocaleDateString(undefined, { month: "long", year: "numeric" })} />

      {data && (
        <div className="stats">
          <Stat label="Money in" value={data.income?.error ? (data.salary?.error ? "—" : peso(data.salary?.net)) : peso(data.income?.total)} />
          <Stat label="Spent" value={peso(data.spent)}
            note={cmp && <Change value={cmp.change} suffix={` vs ${monthName(cmp.previous)}`} />} />
          {data.left != null && <Stat label="Left" value={<span className={data.left < 0 ? "up" : ""}>{data.left < 0 ? "−" : ""}{peso(Math.abs(data.left))}</span>}
            note={<span className="muted">money in minus spent</span>} />}
          <Stat label="Paid from windfalls" value={peso(data.windfall)} />
          <Stat label="Bills unpaid" value={data.bills?.error ? "—" : `${data.bills?.unpaid.length ?? 0}`} />
        </div>
      )}

      <h3>Log money</h3>
      <div className="segmented money-kind" role="tablist" aria-label="Money in or out">
        <button type="button" role="tab" aria-selected={kind === "out"} className={kind === "out" ? "on" : ""} onClick={() => setKind("out")}>Money out <span className="seg-note">spent</span></button>
        <button type="button" role="tab" aria-selected={kind === "in"} className={kind === "in" ? "on" : ""} onClick={() => setKind("in")}>Money in <span className="seg-note">received</span></button>
      </div>
      {kind === "out" ? (
        <form className="inline expense-add" onSubmit={addExpense}>
          <ExpenseFields form={form} setForm={setForm} options={options} more={more} listId="money-windfalls-add">
            <span className="form-actions">
              <button type="button" className="ghost" aria-expanded={more} onClick={() => setMore(!more)}>{more ? "Less" : "More"}</button>
              <button disabled={!form.item.trim() || !form.amount}>Add</button>
            </span>
          </ExpenseFields>
        </form>
      ) : (
        <form className="inline expense-add" onSubmit={addIncome}>
          <IncomeFields form={inForm} setForm={setInForm} options={options} more={more}>
            <span className="form-actions">
              <button type="button" className="ghost" aria-expanded={more} onClick={() => setMore(!more)}>{more ? "Less" : "More"}</button>
              <button disabled={!inForm.source.trim() || !(Number(inForm.amount) > 0)}>Add</button>
            </span>
          </IncomeFields>
        </form>
      )}
      {msg && <p className="ok-text">{msg}</p>}

      {!data && !error && <Loading />}
      {data && (
        <>
          <h3>Journal</h3>
          <ul className="list expenses">
            {(short ? rows.slice(0, SHORT_JOURNAL) : rows).map((r) => (
              <li key={rowKey(r)} className={r.kind === "in" ? "money-in" : ""}>
                <button type="button" className="exp-row" onClick={() => setEditing(r)} aria-label={`Edit ${r.item || (r.kind === "in" ? "money in" : "expense")}`}
                  disabled={String(r.id).startsWith("new-")} title="Tap to edit">
                  <span className="exp-date">{shortDate(r.date)}</span>
                  <span className="exp-item">{r.item || "(untitled)"}
                    {[...(r.category || []), ...(r.payment || []), r.windfall, r.notes].some(Boolean) && (
                      <span className="exp-meta">{[(r.category || []).join(", "), (r.payment || []).join(", "),
                        r.windfall && `from ${r.windfall}`, r.notes].filter(Boolean).join(" · ")}</span>
                    )}</span>
                  <span className="exp-amount">{r.kind === "in" ? <span className="in-amount" aria-label={`plus ${peso(r.amount)}`}>+{peso(r.amount)}</span> : peso(r.amount)}</span>
                </button>
              </li>
            ))}
            {rows.length === 0 && <li className="muted">Nothing logged this month.</li>}
          </ul>
          {phone && rows.length > SHORT_JOURNAL + 2 && (
            <button type="button" className="ghost small show-all" aria-expanded={!short} onClick={() => setAllRows(short)}>
              {short ? `Show all ${rows.length}` : "Show fewer"}</button>
          )}
          {data.income?.error && <p className="error">Money in: {data.income.error}</p>}

          {data.accounts?.length > 0 && (
            <>
              <h3>By account</h3>
              <div className="table-wrap"><table className="table accounts">
                <thead><tr><th>Account</th><th className="acc-col">In</th><th className="acc-col">Out</th><th>Net</th></tr></thead>
                <tbody>
                  {data.accounts.map((a) => (
                    <tr key={a.account}><td>{a.account}<span className="acc-flow muted">in {a.in ? peso(a.in) : "—"} · out {a.out ? peso(a.out) : "—"}</span></td><td className="acc-col">{a.in ? peso(a.in) : "—"}</td><td className="acc-col">{a.out ? peso(a.out) : "—"}</td>
                      <td className={a.net < 0 ? "up" : a.net > 0 ? "down" : "muted"}>{a.net < 0 ? "−" : a.net > 0 ? "+" : ""}{peso(Math.abs(a.net))}</td></tr>
                  ))}
                </tbody>
              </table></div>
              <p className="muted small-text">Where this month's money came in and went out: the way you paid, or the account money in went to.</p>
            </>
          )}

          {editing?.kind === "in" && (
            <EditIncome row={editing} options={options} store={data.store} onClose={() => setEditing(null)} onSaved={saved}
              onDeleted={(r, note) => { setEdited((m) => ({ ...m, [rowKey(r)]: { ...r, deleted: true } })); setEditing(null); setMsg(note); onChange(); }} />
          )}
          {editing && editing.kind !== "in" && (
            <EditExpense row={editing} options={options} store={data.store} onClose={() => setEditing(null)} onSaved={saved}
              onDeleted={(r, note) => { setEdited((m) => ({ ...m, [rowKey(r)]: { ...r, deleted: true } })); setEditing(null); setMsg(note); onChange(); }} />
          )}

          <h3>Spending by category</h3>
          <ul className="bars">
            {data.by_category.slice(0, 10).map((c) => (
              <li key={c.category}>
                <span className="bar-label">{c.category}</span>
                <span className="bar"><span style={{ width: `${(c.amount / maxCat) * 100}%` }} /></span>
                <span className="bar-value">{peso(c.amount)}</span>
              </li>
            ))}
            {data.by_category.length === 0 && <li className="muted">No expenses this month.</li>}
          </ul>

          {cmp && cmp.by_category.length > 0 && (
            <>
              <h3>Biggest changes vs {monthName(cmp.previous)}</h3>
              <div className="table-wrap"><table className="table">
                <thead><tr><th>Category</th><th>This month</th><th>Last month</th><th>Change</th></tr></thead>
                <tbody>
                  {cmp.by_category.slice(0, 6).map((r) => (
                    <tr key={r.category}><td>{r.category}</td><td>{peso(r.this)}</td><td>{peso(r.last)}</td><td><Change value={r.change} /></td></tr>
                  ))}
                </tbody>
              </table></div>
            </>
          )}

          <h3>Bills and loans ({local ? monthName(month) : data.bills?.month_column})</h3>
          {data.bills?.note && <p className="muted small-text">{data.bills.note}</p>}
          {data.bills?.error ? <p className="error">{data.bills.error}</p> : (
            <Bills bills={data.bills} month={month} ticking={ticking} onToggle={togglePaid} onStop={local ? stopBill : null} />
          )}

          <h3>Utilities over time</h3>
          {!util ? <Loading /> : util.error ? <p className="error">{util.error}</p> : (
            <div className="util-grid">
              {Object.entries(util).map(([type, rows]) => <UtilityTrend key={type} type={type} rows={rows.slice(-6)} />)}
              {Object.keys(util).length === 0 && <p className="muted">No utility bills yet. Add one under "Add a bill or a utility reading".</p>}
            </div>
          )}

          <MoreForms onDone={(m) => { setMsg(m); onChange(); }} onError={setError} />
          <Where store={data.store} onDone={(m) => { setMsg(m); onChange(); }} onError={setError} />

          <div className="row">
            <h3>Month-end review</h3>
            <button className="small" onClick={writeReview} disabled={writing || !!savedAt}>{writing ? <Busy>Writing…</Busy> : review ? "Rewrite" : "Write review"}</button>
          </div>
          {review ? (
            <div className="card">
              <Markdown text={review.markdown} />
              <p className="muted small-text">Written by {review.written_by === "brain" ? "the brain" : "template"} · saved to {review.saved_to.join(", ")}</p>
            </div>
          ) : <p className="muted">No review for {month} yet. One is written automatically on the 1st at 8:00 for the month before.</p>}

        </>
      )}
    </div>
  );
}

// "2026-12-08" -> "Dec 8"; anything else is shown as it is.
// A day as YYYY-MM-DD in this browser's time: 0 is today, -1 yesterday.
function dayIso(n) {
  const d = new Date(); d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

// Money in and money out can share an id (each has its own list), so rows are told apart by kind too.
function rowKey(r) { return `${r.kind === "in" ? "in" : "out"}:${r.id}`; }

// The month's journal (money in and out) plus entries just logged that the tracker doesn't list yet,
// newest first, with your edits and deletes from the pop-up shown at once.
function shownRows(recent, added, edited, month) {
  const have = new Set(recent.map(rowKey));
  const extra = added.filter((r) => !have.has(rowKey(r)) && (r.date || "").startsWith(month));
  const rows = [...extra, ...recent].map((r) => edited[rowKey(r)] ? { ...r, ...edited[rowKey(r)] } : r)
    .filter((r) => !r.deleted && (r.date || "").startsWith(month));
  return rows.sort((a, b) => (b.date || "").localeCompare(a.date || "")).slice(0, Math.max(10, recent.length));
}

// What, amount, category, paid with; then (with "More", or always in the pop-up) the date with
// Today/Yesterday, notes and where a windfall came from. The add form and the edit pop-up share these.
function ExpenseFields({ form, setForm, options, more, listId, children }) {
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const withCurrent = (list, v) => (v && !list.includes(v) ? [...list, v] : list); // a value the options don't list
  return (
    <>
      <input placeholder="What" aria-label="What" value={form.item} onChange={set("item")} required />
      <input type="number" step="0.01" placeholder={`Amount (${prefs.currency_symbol})`} aria-label="Amount" value={form.amount} onChange={set("amount")} required />
      <select value={form.category} onChange={set("category")} aria-label="Category">
        <option value="">Category</option>{withCurrent(options.categories, form.category).map((o) => <option key={o}>{o}</option>)}
      </select>
      <select value={form.payment} onChange={set("payment")} aria-label="Paid with">
        <option value="">Paid with</option>{withCurrent(options.payments, form.payment).map((o) => <option key={o}>{o}</option>)}
      </select>
      {children}
      {more && (
        <span className="date-pick">
          <input type="date" aria-label="Date" title="Date" value={form.date} onChange={set("date")} />
          {[["Today", 0], ["Yesterday", -1]].map(([label, n]) => (
            <button key={label} type="button" className={`quick-chip${form.date === dayIso(n) ? " on" : ""}`}
              aria-pressed={form.date === dayIso(n)} onClick={() => setForm({ ...form, date: dayIso(n) })}>{label}</button>
          ))}
        </span>
      )}
      {more && (
        <span className="expense-extra">
          <input placeholder="Notes" aria-label="Notes" value={form.notes} onChange={set("notes")} />
          <input placeholder="Windfall (bonus, gift…)" aria-label="Windfall source" list={listId}
            title="Fill this in when extra money paid for this, like a bonus, a gift or a loan. It still counts as spending."
            value={form.windfall} onChange={set("windfall")} />
          <datalist id={listId}>{(options.windfalls || []).map((o) => <option key={o} value={o} />)}</datalist>
        </span>
      )}
    </>
  );
}

// Who paid you or what it was, amount, kind of money in, and where it went; then (with "More", or
// always in the pop-up) the date, notes and, for salary, the amount before deductions.
function IncomeFields({ form, setForm, options, more, children }) {
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const withCurrent = (list, v) => (v && !list.includes(v) ? [...list, v] : list);
  const salary = /^(salary|pay)$/i.test(form.category || "");
  return (
    <>
      <input placeholder="From" aria-label="From" title="Who paid you, or what it was" value={form.source} onChange={set("source")} required />
      <input type="number" step="0.01" min="0" placeholder={`Amount (${prefs.currency_symbol})`} aria-label="Amount" value={form.amount} onChange={set("amount")} required />
      <select value={form.category} onChange={set("category")} aria-label="Kind of money in">
        <option value="">Kind</option>{withCurrent(options.income_categories || [], form.category).map((o) => <option key={o}>{o}</option>)}
      </select>
      <select value={form.account} onChange={set("account")} aria-label="Went to">
        <option value="">Went to</option>{withCurrent(options.payments || [], form.account).map((o) => <option key={o}>{o}</option>)}
      </select>
      {children}
      {more && (
        <span className="date-pick">
          <input type="date" aria-label="Date" title="Date" value={form.date} onChange={set("date")} />
          {[["Today", 0], ["Yesterday", -1]].map(([label, n]) => (
            <button key={label} type="button" className={`quick-chip${form.date === dayIso(n) ? " on" : ""}`}
              aria-pressed={form.date === dayIso(n)} onClick={() => setForm({ ...form, date: dayIso(n) })}>{label}</button>
          ))}
        </span>
      )}
      {more && (
        <span className="expense-extra">
          <input placeholder="Notes" aria-label="Notes" value={form.notes} onChange={set("notes")} />
          {salary && <label className="gross-field"><span className="muted">Gross</span>
            <input type="number" step="0.01" placeholder="Before deductions" aria-label="Gross, before deductions" value={form.gross} onChange={set("gross")} /></label>}
        </span>
      )}
    </>
  );
}

// The pop-up for money in. Salary kept in the Notion Salary Tracker can change only its date and amounts.
function EditIncome({ row, options, store, onClose, onSaved, onDeleted }) {
  const start = {
    source: row.item || row.source || "", amount: String(row.amount ?? ""), category: (row.category || [])[0] || "",
    account: (row.payment || [])[0] || "", date: (row.date || "").slice(0, 10), notes: row.notes || "",
    gross: row.gross == null ? "" : String(row.gross),
  };
  const [form, setForm] = useState(start);
  const inNotion = store === "notion" && !/^\d+$/.test(String(row.id));
  const diff = {};
  if (form.source.trim() !== start.source) diff.source = form.source.trim();
  if (Number(form.amount) !== Number(start.amount)) diff.amount = Number(form.amount);
  if (form.date !== start.date) diff.date = form.date;
  if (form.category !== start.category) diff.category = form.category;
  if (form.account !== start.account) diff.account = form.account;
  if (form.notes.trim() !== start.notes) diff.notes = form.notes.trim();
  if (form.gross !== start.gross) diff.gross = form.gross === "" ? null : Number(form.gross);
  const dirty = Object.keys(diff).length > 0;

  async function save() {
    const { queued } = await sendOrQueue(`/api/money/income/${row.id}`, { method: "PATCH", body: diff }, `Edit money in: ${form.source}`);
    const shown = { ...row, item: form.source.trim(), source: form.source.trim(), amount: Number(form.amount), date: form.date,
      category: form.category ? [form.category] : [], payment: form.account ? [form.account] : [], notes: form.notes.trim() || null,
      gross: form.gross === "" ? null : Number(form.gross) };
    onSaved(row.id, shown, queued ? "You're offline. The change will be saved when you're back online."
      : inNotion ? "Saved to your Notion Salary Tracker." : "Saved.");
  }

  async function remove() {
    const { queued } = await sendOrQueue(`/api/money/income/${row.id}`, { method: "DELETE" }, `Delete money in: ${start.source}`);
    onDeleted(row, queued ? "You're offline. It will be deleted when you're back online."
      : inNotion ? "Deleted. It's in Notion's trash for 30 days if you want it back." : "Deleted.");
  }

  return (
    <EditSheet title="Edit money in" className="expense-edit" onClose={onClose} onSave={save} onDelete={remove}
      canSave={!!form.source.trim() && Number(form.amount) > 0 && dirty}
      note={<>{inNotion ? "Kept in your Notion Salary Tracker, which has a place for the date and amounts only." : "Kept in Noggin."}
        {row.url && <> <a href={row.url} target="_blank" rel="noreferrer">Open in Notion</a></>}</>}>
      <IncomeFields form={form} setForm={setForm} options={options} more />
    </EditSheet>
  );
}

// The pop-up for one expense: change any field, or delete it. Only what you changed is sent. With money
// in Notion the change goes to the tracker row; offline, it waits and is sent when you're back online.
function EditExpense({ row, options, store, onClose, onSaved, onDeleted }) {
  const start = {
    item: row.item || "", amount: String(row.amount ?? ""), category: (row.category || []).filter((c) => c !== "Uncategorised")[0] || "",
    payment: (row.payment || [])[0] || "", date: (row.date || "").slice(0, 10), notes: row.notes || "", windfall: row.windfall || "",
  };
  const [form, setForm] = useState(start);
  const notion = store === "notion";

  function changes() {
    const out = {};
    if (form.item.trim() !== start.item) out.item = form.item.trim();
    if (Number(form.amount) !== Number(start.amount)) out.amount = Number(form.amount);
    if (form.date !== start.date) out.date = form.date;
    // Only the first category and payment are shown; any others on the row are kept.
    const keep = (list, old) => (list || []).filter((x) => x !== old && x !== "Uncategorised");
    if (form.category !== start.category) out.category = [form.category, ...keep(row.category, start.category)].filter(Boolean);
    if (form.payment !== start.payment) out.payment = [form.payment, ...keep(row.payment, start.payment)].filter(Boolean);
    if (form.notes.trim() !== start.notes) out.notes = form.notes.trim();
    if (form.windfall.trim() !== start.windfall) out.windfall = form.windfall.trim();
    return out;
  }
  const diff = changes();
  const dirty = Object.keys(diff).length > 0;

  async function save() {
    const { data: r, queued } = await sendOrQueue(`/api/money/expenses/${row.id}`, { method: "PATCH", body: diff },
      `Edit expense: ${form.item}`);
    const shown = { ...row, ...diff, windfall: diff.windfall === "" ? null : (diff.windfall ?? row.windfall), notes: diff.notes === "" ? null : (diff.notes ?? row.notes) };
    const note = queued ? "You're offline. The change will be saved when you're back online."
      : r?.notion === "synced" ? (notion ? "Saved to Notion." : "Saved, and changed in Notion too.")
      : r?.notion ? `Saved in Noggin. Notion didn't take it (${r.notion.replace(/^not synced: /, "")}).`
      : "Saved.";
    onSaved(row.id, shown, note);
  }

  async function remove() {
    const { queued } = await sendOrQueue(`/api/money/expenses/${row.id}`, { method: "DELETE" }, `Delete expense: ${row.item}`);
    onDeleted(row, queued ? "You're offline. The expense will be deleted when you're back online."
      : notion ? "Deleted. It's in Notion's trash for 30 days if you want it back." : "Deleted.");
  }

  return (
    <EditSheet title="Edit expense" className="expense-edit" onClose={onClose} onSave={save} onDelete={remove}
      canSave={!!form.item.trim() && form.amount !== "" && dirty}
      note={<>{notion ? "Changes are saved to your Notion Expense Tracker." : "Changes are saved in Noggin."}
        {row.url && <> <a href={row.url} target="_blank" rel="noreferrer">Open in Notion</a></>}</>}>
      <ExpenseFields form={form} setForm={setForm} options={options} more listId="money-windfalls-edit" />
    </EditSheet>
  );
}

function shortDate(d) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(d || "")) return d || "";
  return new Date(`${d}T00:00`).toLocaleDateString(prefs.locale || undefined, { month: "short", day: "numeric" });
}

// One tab per pay period (15th, 30th). This month opens on the period that's due next.
function Bills({ bills, month, ticking = {}, onToggle, onStop }) {
  const all = [...bills.unpaid.map((b) => ({ ...b, paid: false })), ...bills.paid.map((b) => ({ ...b, paid: true }))];
  const cycles = [...new Set(all.map((b) => b.cycle || "Other"))].sort();
  const guess = month === thisMonth() && new Date().getDate() > 15 ? cycles.find((c) => c.startsWith("30")) : cycles.find((c) => c.startsWith("15"));
  const [picked, setPicked] = useState(null);
  const cycle = cycles.includes(picked) ? picked : guess || cycles[0];
  if (!all.length) return <p className="muted">No bills or loans yet. Add one under "Add a bill or a utility reading".</p>;
  const shown = all.filter((b) => (b.cycle || "Other") === cycle).sort((a, b) => a.paid - b.paid || (a.name || "").localeCompare(b.name || ""));
  const left = (c) => all.filter((b) => (b.cycle || "Other") === c && !b.paid).length;
  return (
    <>
      {cycles.length > 1 && (
        <div className="segmented" role="tablist">
          {cycles.map((c) => (
            <button key={c} role="tab" aria-selected={c === cycle} className={c === cycle ? "on" : ""} onClick={() => setPicked(c)}>
              {c} <span className="seg-note">{left(c) ? `${left(c)} to pay` : "all paid"}</span>
            </button>
          ))}
        </div>
      )}
      <ul className="list bills">
        {shown.map((b) => (
          <li key={b.id} className={(b.id in ticking ? ticking[b.id] : b.paid) ? "paid" : ""}>
            <label className="check">
              <input type="checkbox" checked={b.id in ticking ? ticking[b.id] : b.paid} onChange={(e) => onToggle(b, e.target.checked)} aria-label={`${b.name} paid`} />
              <span className="bill-name">{b.name}</span>
            </label>
            {b.url && <a href={b.url} target="_blank" rel="noreferrer" className="small-text">Open</a>}
            {onStop && <button className="ghost small" title="Stop tracking this bill (paid months are kept)" onClick={() => onStop(b)}>Stop tracking</button>}
          </li>
        ))}
      </ul>
    </>
  );
}

function Stat({ label, value, note }) {
  return <div className="stat"><div className="muted">{label}</div><div className="stat-value">{value}</div>{note && <div className="stat-note">{note}</div>}</div>;
}

// Spending going up is shown in red, going down in green.
function Change({ value, suffix = "" }) {
  if (value == null) return null;
  const cls = value > 0 ? "up" : value < 0 ? "down" : "muted";
  return <span className={cls}>{value > 0 ? "+" : value < 0 ? "−" : ""}{peso(Math.abs(value))}{suffix}</span>;
}

function UtilityTrend({ type, rows }) {
  const max = Math.max(1, ...rows.map((r) => Number(r.due) || 0));
  const last = rows[rows.length - 1], prev = rows[rows.length - 2];
  return (
    <div className="card util">
      <div className="row"><strong>{type}</strong>{last && prev && last.due != null && prev.due != null && <Change value={Math.round((last.due - prev.due) * 100) / 100} />}</div>
      <div className="spark">
        {rows.map((r, i) => (
          <a key={i} href={r.url || undefined} target={r.url ? "_blank" : undefined} rel="noreferrer" title={`${r.period}: ${peso(r.due)}${r.used != null ? ` · used ${r.used}` : ""}`}
            style={{ height: `${Math.max(4, ((Number(r.due) || 0) / max) * 100)}%` }} />
        ))}
      </div>
      {last && <div className="muted small-text">Latest {peso(last.due)}{last.used != null ? ` · used ${last.used}` : ""} · {String(last.period || "").split(" → ")[0]}</div>}
    </div>
  );
}

function monthName(month) {
  return new Date(`${month}-01T00:00`).toLocaleDateString(prefs.locale || undefined, { month: "long" });
}

// A new bill or loan, and a utility reading: less frequent than money in and out, so folded away.
// (Salary is logged under "Money in".)
function MoreForms({ onDone, onError }) {
  const [bill, setBill] = useState({ name: "", cycle: "15th" });
  const [ut, setUt] = useState({ type: "", start: "", end: "", due: "", used: "" });
  const num = (v) => (v === "" ? null : Number(v));
  const send = (path, body, done, reset) => async (e) => {
    e.preventDefault();
    try { await api(path, { method: "POST", body }); reset(); onDone(done); } catch (err) { onError(err.message); }
  };
  return (
    <details className="card">
      <summary>Add a bill or a utility reading</summary>
      <h4>A bill or loan to track each month</h4>
      <form className="grid" onSubmit={send("/api/money/bills", bill, `Now tracking ${bill.name}.`, () => setBill({ name: "", cycle: "15th" }))}>
        <input placeholder="Bill name" value={bill.name} onChange={(e) => setBill({ ...bill, name: e.target.value })} required />
        <select value={bill.cycle} onChange={(e) => setBill({ ...bill, cycle: e.target.value })} aria-label="Due around">
          <option value="15th">Due around the 15th</option><option value="30th">Due around the 30th</option>
        </select>
        <button>Add bill</button>
      </form>
      <h4>Utility bill</h4>
      <form className="grid" onSubmit={send("/api/money/utilities", { type: ut.type, start: ut.start || null, end: ut.end || null, due: num(ut.due), used: num(ut.used) },
        "Utility bill added.", () => setUt({ type: "", start: "", end: "", due: "", used: "" }))}>
        <input placeholder="Utility" value={ut.type} onChange={(e) => setUt({ ...ut, type: e.target.value })} required />
        <input type="date" value={ut.start} onChange={(e) => setUt({ ...ut, start: e.target.value })} aria-label="Period start" title="Period start" />
        <input type="date" value={ut.end} onChange={(e) => setUt({ ...ut, end: e.target.value })} aria-label="Period end" title="Period end" />
        <input type="number" step="0.01" placeholder={`Due (${prefs.currency_symbol})`} value={ut.due} onChange={(e) => setUt({ ...ut, due: e.target.value })} />
        <input type="number" step="0.01" placeholder="Used (kWh)" value={ut.used} onChange={(e) => setUt({ ...ut, used: e.target.value })} />
        <button>Add reading</button>
      </form>
    </details>
  );
}

// Where the data is kept, and a one-time copy from the Notion trackers into Noggin.
function Where({ store, onDone, onError }) {
  const [copying, setCopying] = useState(false);
  async function copy() {
    setCopying(true);
    try {
      const r = await api("/api/money/import-notion", { method: "POST" });
      onDone(`Copied ${r.expenses} expenses, ${r.salary} payslips, ${r.bills} bills and ${r.utilities} utility bills into Noggin. `
        + (r.changed || r.removed ? `Brought ${r.changed + r.removed} copied before up to date. ` : "")
        + (r.no_date ? `${r.no_date} ${r.no_date === 1 ? "row has" : "rows have"} no date in Notion, so ${r.no_date === 1 ? "it wasn't" : "they weren't"} copied. ` : "")
        + "To use the copy, set Money's MONEY_STORE to local on the Settings tab.");
    } catch (err) { onError(err.message); } finally { setCopying(false); }
  }
  return (
    <p className="muted small-text">
      {store === "notion" ? <>Kept in your Notion trackers. <button className="ghost small" onClick={copy} disabled={copying}>{copying ? <Busy>Copying…</Busy> : "Copy into Noggin"}</button></>
        : "Kept in Noggin. To keep it in Notion instead, set MONEY_STORE to notion on the Settings tab."}
    </p>
  );
}
