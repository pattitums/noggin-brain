import { useEffect, useState } from "react";
import { api, money } from "../../core/api.js";
import EditSheet from "../../core/EditSheet.jsx";
import { Busy, Loading } from "../../core/Spinner.jsx";

const day = (iso) => (iso ? new Date(iso + "T00:00").toLocaleDateString(undefined, { month: "short", day: "numeric" }) : "");

// The Bank emails tab: who Noggin always records money to, categories by subject, and the bank's
// recent emails with what each one gave, so a rule can start from a real email instead of typing
// the payee the way the bank writes it.
export default function MailPanel({ version, onChange }) {
  const [rules, setRules] = useState(null);
  const [recent, setRecent] = useState([]);
  const [emails, setEmails] = useState(null); // preview of the last 30 days, loaded on request
  const [looking, setLooking] = useState(false);
  const [checking, setChecking] = useState(false);
  const [categories, setCategories] = useState([]);
  const [editing, setEditing] = useState(null); // {kind: "payee"|"subject", index, rule}
  const [error, setError] = useState("");
  const [note, setNote] = useState("");

  const load = () => {
    api("/api/mail/rules").then((d) => { setRules(d); setError(""); }).catch((e) => setError(e.message));
    api("/api/mail/recent").then(setRecent).catch(() => setRecent([]));
  };
  useEffect(load, [version]);
  useEffect(() => { api("/api/money/options").then((o) => setCategories(o.categories || [])).catch(() => setCategories([])); }, []);

  async function look() {
    setLooking(true); setError("");
    try { setEmails(await api("/api/mail/preview", { params: { days: 30 } })); }
    catch (e) { setError(e.message); }
    setLooking(false);
  }

  async function check() {
    setChecking(true); setError(""); setNote("");
    try { const r = await api("/api/mail/check", { method: "POST" }); setNote(r.result); load(); onChange(); }
    catch (e) { setError(e.message); }
    setChecking(false);
  }

  async function save(kind, list) {
    const body = kind === "payee" ? { payees: list } : { categories: list };
    setRules(await api("/api/mail/rules", { method: "PUT", body }));
    setEditing(null);
    if (emails) look(); // show what the emails give now
  }

  const listOf = (kind) => (kind === "payee" ? rules.payees : rules.categories);
  const put = (kind, index, rule) => {
    const list = [...listOf(kind)];
    if (index == null) list.push(rule); else list[index] = rule;
    return save(kind, list);
  };
  const drop = (kind, index) => save(kind, listOf(kind).filter((_, i) => i !== index));

  return (
    <div>
      <div className="row">
        <h2 className="tab-title">Bank emails</h2>
        <button className="ghost" disabled={checking} onClick={check}>{checking ? <Busy>Checking…</Busy> : "Check now"}</button>
      </div>
      <p className="muted small-text explainer">
        Payment emails from your bank become expenses in Money. Transfers are skipped unless they go to someone you add below.
      </p>
      {error && <p className="error">{error}</p>}
      {note && <p className="ok-text small-text">{note}</p>}
      {!rules && !error && <Loading />}

      {rules && (
        <>
          <h3>Always record money sent to</h3>
          <ul className="list">
            {rules.payees.map((r, i) => (
              <li key={i} className="row">
                <span><b>{r.name || r.payee}</b>{r.category && <> <span className="tag">{r.category}</span></>}
                  <br /><span className="muted small-text">When the email says it went to {r.payee}</span></span>
                <button className="small ghost" onClick={() => setEditing({ kind: "payee", index: i, rule: r })}>Edit</button>
              </li>
            ))}
            {rules.payees.length === 0 && <li className="muted">No one yet. Add someone you send money to, like an allowance, and each transfer to them is recorded.</li>}
          </ul>
          <button className="small" onClick={() => setEditing({ kind: "payee", rule: { payee: "", name: "", category: "" } })}>Add someone</button>

          <h3>Category by subject</h3>
          <ul className="list">
            {rules.categories.map((r, i) => (
              <li key={i} className="row">
                <span>Emails like <b>{r.subject}</b> go under <span className="tag">{r.category}</span></span>
                <button className="small ghost" onClick={() => setEditing({ kind: "subject", index: i, rule: r })}>Edit</button>
              </li>
            ))}
            {rules.categories.length === 0 && <li className="muted">None. Payments get the category from Settings, or none.</li>}
          </ul>
          <button className="small" onClick={() => setEditing({ kind: "subject", rule: { subject: "", category: "" } })}>Add a category rule</button>
        </>
      )}

      <h3>Recent emails from your bank</h3>
      {!emails && (
        <p className="muted small-text">See what the last 30 days of your bank's emails would give, without recording anything.{" "}
          <button className="small" disabled={looking} onClick={look}>{looking ? <Busy>Reading your email…</Busy> : "Show them"}</button></p>
      )}
      {emails && emails.length === 0 && <p className="muted">No emails from your bank in the last 30 days.</p>}
      {emails && emails.length > 0 && (
        <ul className="list">
          {[...emails].reverse().map((e, i) => (
            <li key={i} className="row">
              <span>
                <span className="muted small-text">{day(e.date)}</span> {e.subject}
                {e.amount != null && <> · <b>{money(e.amount)}</b></>}
                {e.payee && <><br /><span className="muted small-text">To {e.payee}</span></>}
                <br />
                {e.action === "record" ? <span className="small-text ok-text">Recorded as <b>{e.item}</b>{e.category && <> · {e.category}</>}</span>
                  : e.action === "unreadable" ? <span className="small-text warn-text">Looks like a payment, but no amount was found</span>
                  : <span className="small-text muted">Skipped</span>}
              </span>
              {e.action === "skip" && e.payee && (
                <button className="small ghost" onClick={() => setEditing({ kind: "payee", rule: { payee: e.payee, name: "", category: "" } })}>Always record</button>
              )}
            </li>
          ))}
        </ul>
      )}

      {recent.length > 0 && (
        <>
          <h3>Recorded lately</h3>
          <ul className="list compact">
            {recent.slice(0, 10).map((r, i) => (
              <li key={i}>{r.action === "recorded"
                ? <>{day(r.date)} · <b>{r.item}</b> {money(r.amount)}</>
                : <span className="warn-text">Couldn't read "{r.subject}"</span>}</li>
            ))}
          </ul>
        </>
      )}

      {editing && (
        <RuleSheet editing={editing} categories={categories} onClose={() => setEditing(null)}
          onSave={(rule) => put(editing.kind, editing.index, rule)}
          onDelete={editing.index == null ? null : () => drop(editing.kind, editing.index)} />
      )}
    </div>
  );
}

function RuleSheet({ editing, categories, onClose, onSave, onDelete }) {
  const [rule, setRule] = useState(editing.rule);
  const set = (k) => (e) => setRule({ ...rule, [k]: e.target.value });
  const isPayee = editing.kind === "payee";
  const ok = isPayee ? !!rule.payee.trim() : !!rule.subject.trim() && !!rule.category.trim();
  return (
    <EditSheet title={isPayee ? (editing.index == null ? "Always record money sent to…" : "Edit payee") : "Category by subject"}
      onClose={onClose} onSave={() => onSave(rule)} onDelete={onDelete} canSave={ok}
      saveLabel={editing.index == null ? "Add" : "Save"}
      note="Takes effect for emails that arrive from now on.">
      {isPayee ? (
        <>
          <label>Sent to, as the email shows it
            <input value={rule.payee} onChange={set("payee")} placeholder="09XXXXX1234" autoFocus={!rule.payee} />
            <span className="muted small-text">The "Transfer To" or "Pay To" line. Spaces and dashes don't matter.</span>
          </label>
          <label>Expense name
            <input value={rule.name} onChange={set("name")} placeholder="Allowance" autoFocus={!!rule.payee} />
          </label>
          <label>Category
            <input value={rule.category} onChange={set("category")} list="mail-categories" placeholder="Pick or type one" />
          </label>
        </>
      ) : (
        <>
          <label>Email subject
            <input value={rule.subject} onChange={set("subject")} placeholder="*to My Card" autoFocus />
            <span className="muted small-text">Use * for the part that changes, such as the shop's name.</span>
          </label>
          <label>Category
            <input value={rule.category} onChange={set("category")} list="mail-categories" placeholder="Pick or type one" />
          </label>
        </>
      )}
      <datalist id="mail-categories">{categories.map((c) => <option key={c} value={c} />)}</datalist>
    </EditSheet>
  );
}
