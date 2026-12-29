import { useEffect, useMemo, useRef, useState } from "react";
import { api, getSpace } from "./api.js";
import Sheet from "./Sheet.jsx";
import Spinner, { Busy, Loading } from "./Spinner.jsx";

// Every setting of the core and of each plugin, changed here instead of in .env.
// Saved values win over .env; tokens and keys can be set or cleared but never shown.
export default function Settings({ onChange, onOpen }) {
  const [page, setPage] = useState(null);
  // ?group=<plugin id> (from the Plugins tab) opens that plugin's settings and scrolls to them.
  const [focus] = useState(() => new URLSearchParams(window.location.search).get("group"));
  const [space, setSpace] = useState(getSpace); // opens on the space the dashboard is in
  const [edits, setEdits] = useState({}); // key -> new value, or null to go back to .env
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null); // { text, error }
  const [restart, setRestart] = useState([]); // settings saved that need a restart
  const [restarting, setRestarting] = useState(false);
  const [dialog, setDialog] = useState(null); // "copy" | "export" | { import: data }
  const fileRef = useRef(null);

  const load = (sp = space) => api("/api/settings", { params: { space: sp || undefined } })
    .then((p) => { setPage(p); setSpace(p.space); }).catch((e) => setMsg({ text: e.message, error: true }));
  useEffect(() => { load(); }, []);
  useEffect(() => {
    if (!focus || !page) return;
    document.getElementById(`settings-${focus}`)?.scrollIntoView({ block: "start" });
    const url = new URL(window.location.href);
    url.searchParams.delete("group");
    window.history.replaceState(window.history.state, "", url);
  }, [focus, !!page]);

  const count = Object.keys(edits).length;
  const set = (key, value) => setEdits((e) => ({ ...e, [key]: value }));
  const undo = (key) => setEdits((e) => { const n = { ...e }; delete n[key]; return n; });

  async function save() {
    setBusy(true); setMsg(null);
    try {
      const p = await api("/api/settings", { method: "PUT", body: { space, values: edits } });
      setPage(p); setEdits({});
      const later = [...new Set([...restart, ...(p.restart_needed || [])])];
      setRestart(later);
      setMsg({ text: later.length ? "Saved. Restart the backend so every part picks up the changes marked Restart." : "Saved. The changes are in use now." });
      onChange?.();
    } catch (e) { setMsg({ text: e.message, error: true }); }
    finally { setBusy(false); }
  }

  async function restartBackend() {
    setRestarting(true); setMsg({ text: "Restarting the backend…" });
    try { await api("/api/settings/restart", { method: "POST" }); } catch (e) { setMsg({ text: e.message, error: true }); setRestarting(false); return; }
    await new Promise((r) => setTimeout(r, 2000));
    for (let i = 0; i < 30; i++) {
      try { await api("/health"); break; } catch { await new Promise((r) => setTimeout(r, 2000)); }
    }
    setRestarting(false); setRestart([]);
    setMsg({ text: "The backend restarted with your settings." });
    load(); onChange?.();
  }

  // After copying or importing: show the new values and say what happened.
  function done(p, text, restartKeys = []) {
    if (p) setPage(p); else load();
    const later = [...new Set([...restart, ...restartKeys])];
    setRestart(later);
    setMsg({ text: later.length ? `${text} Restart the backend for the ones marked Restart.` : text });
    setDialog(null); onChange?.();
  }

  function openFile(e) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    file.text().then((t) => {
      const data = JSON.parse(t);
      if (!data || typeof data.values !== "object") throw new Error("This isn't a Noggin settings file.");
      setDialog({ import: data });
    }).catch((err) => setMsg({ text: err instanceof SyntaxError ? "This isn't a Noggin settings file." : err.message, error: true }));
  }

  async function togglePlugin(id, on) {
    const ids = page.plugins.filter((p) => (p.id === id ? on : p.on)).map((p) => p.id);
    try {
      const p = await api("/api/settings/plugins", { method: "PUT", body: { space, on: ids } });
      setPage(p); onChange?.();
    } catch (e) { setMsg({ text: e.message, error: true }); }
  }

  function switchSpace(sp) {
    if (count && !window.confirm("Discard your unsaved changes?")) return; // eslint-disable-line no-alert
    setEdits({}); setSpace(sp); load(sp);
  }

  async function openSetup() {
    try { await api("/api/setup/finish", { method: "POST", body: { finished: false } }); } catch { /* opens anyway */ }
    window.dispatchEvent(new Event("kms:setup"));
  }
  // Searching asks the backend, which matches what a setting is for (its help, plugin, synonyms,
  // and meaning when search by meaning is set up). Until it answers, or if it can't, names and help are matched here.
  const [found, setFound] = useState(null); // { q, keys, meaning }
  useEffect(() => {
    const words = q.trim();
    if (!words) { setFound(null); return undefined; }
    const t = setTimeout(() => {
      api("/api/settings/search", { params: { q: words, space } })
        .then((r) => setFound({ q: words, keys: r.results.map((x) => x.key), meaning: r.meaning }))
        .catch(() => setFound(null));
    }, 250);
    return () => clearTimeout(t);
  }, [q, space]);

  const groups = useMemo(() => {
    if (!page) return [];
    const words = q.trim().toLowerCase();
    if (!words) return page.groups;
    return page.groups.map((g) => ({
      ...g,
      fields: g.name.toLowerCase().includes(words) ? g.fields
        : g.fields.filter((f) => `${f.key} ${f.label || ""} ${f.what || ""} ${f.help} ${f.keywords || ""}`.toLowerCase().includes(words)),
    })).filter((g) => g.fields.length);
  }, [page, q]);

  // Best matches first, each with its group's name.
  const matches = useMemo(() => {
    if (!page || !found || found.q !== q.trim()) return null;
    const all = new Map(page.groups.flatMap((g) => g.fields.map((f) => [f.key, { f, group: g.name }])));
    return found.keys.filter((k) => all.has(k)).map((k) => all.get(k));
  }, [page, found, q]);

  if (!page) return <div><h2 className="tab-title">Settings</h2>{msg ? <p className="error">{msg.text}</p> : <Loading />}</div>;
  const locked = !page.editable;
  const other = page.space !== page.main_space;

  return (
    <div className="settings">
      <h2 className="tab-title">Settings</h2>
      <p className="muted">
        Change how Noggin works without editing .env. What you save here wins over .env and is kept in the
        backend's data folder. Most changes work at once; ones marked <span className="tag">Restart</span> need
        the backend restarted.
      </p>
      {locked && <p className="settings-locked">{page.locked_reason}</p>}
      <p className="small-text">
        <button type="button" className="link" onClick={openSetup}>Open the setup guide</button>
        <span className="muted"> A step at a time through the brain, your plugins and their connections.</span>
      </p>

      <div className="settings-tools">
        <input type="search" placeholder="Find a setting" value={q} onChange={(e) => setQ(e.target.value)} />
        {page.spaces.length > 1 && (
          <select value={space} onChange={(e) => switchSpace(e.target.value)} aria-label="Space">
            {page.spaces.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        )}
      </div>
      <div className="settings-actions">
        {page.spaces.length > 1 && (
          <button type="button" className="ghost small" onClick={() => setDialog("copy")} disabled={locked}>
            Copy from another space
          </button>
        )}
        <button type="button" className="ghost small" onClick={() => setDialog("export")}>Export to a file</button>
        <button type="button" className="ghost small" onClick={() => fileRef.current?.click()} disabled={locked}>Import a file</button>
        <input ref={fileRef} type="file" accept=".json,application/json" hidden onChange={openFile} />
      </div>
      {other && (
        <p className="muted small-text">
          {page.spaces.find((s) => s.id === page.space)?.name} has its own plugin settings, saved as{" "}
          <code>{page.space.toUpperCase()}_…</code>. Empty ones use the plugin's default, never the {page.spaces[0].name} values.
        </p>
      )}

      {page.plugins && (
        <div className="settings-plugins">
          <b>Plugins in {spaceName(page, page.space)}</b>
          <p className="muted small-text">Turn off what you don't use here. A plugin that's off keeps its settings; its tab and brain tools are hidden in this space only.
            {onOpen && <> <button type="button" className="link" onClick={() => onOpen("plugins")}>More on each plugin</button></>}</p>
          <div className="settings-plugin-list">
            {page.plugins.map((p) => (
              <label key={p.id} className={`settings-plugin ${p.on ? "on" : ""}`}>
                <input type="checkbox" checked={p.on} disabled={locked} onChange={(e) => togglePlugin(p.id, e.target.checked)} />
                {p.name}
              </label>
            ))}
          </div>
        </div>
      )}

      {matches && (
        <div className="settings-group settings-matches">
          <div className="settings-matches-head muted small-text">
            {matches.length ? `Best matches for “${q.trim()}”` : `No setting fits “${q.trim()}”. Try other words.`}
            {found.meaning && " · by meaning too"}
          </div>
          <div className="settings-fields">
            {matches.map(({ f, group }) => <Field key={f.key} f={f} group={group} space={space} edit={edits[f.key]} edited={f.key in edits}
              locked={locked} onSet={(v) => set(f.key, v)} onUndo={() => undo(f.key)} />)}
          </div>
        </div>
      )}

      {!matches && groups.map((g) => (
        <details key={g.id} id={`settings-${g.id}`} className="settings-group" open={!!q.trim() || g.id === "core" || g.id === focus}>
          <summary>
            <b>{g.name}</b>
            <span className="muted small-text">{g.fields.length} {g.fields.length === 1 ? "setting" : "settings"}
              {g.fields.some((f) => f.key in edits) ? " · changed" : ""}</span>
          </summary>
          <div className="settings-fields">
            {g.fields.map((f) => <Field key={f.key} f={f} space={space} edit={edits[f.key]} edited={f.key in edits}
              locked={locked} onSet={(v) => set(f.key, v)} onUndo={() => undo(f.key)} />)}
          </div>
        </details>
      ))}
      {!matches && groups.length === 0 && <Loading text="Looking…" />}

      <h3>Only in .env</h3>
      <p className="muted small-text">{page.compose_note}</p>
      <ul className="settings-compose">
        {page.compose_only.map((c) => <li key={c.keys}><code>{c.keys}</code> <span className="muted">{c.help}</span></li>)}
      </ul>

      {dialog === "copy" && <CopySheet page={page} onClose={() => setDialog(null)} onDone={done} />}
      {dialog === "export" && <ExportSheet page={page} onClose={() => setDialog(null)} />}
      {dialog?.import && <ImportSheet page={page} data={dialog.import} onClose={() => setDialog(null)} onDone={done} />}

      {(count > 0 || msg || restart.length > 0) && (
        <div className="settings-bar">
          <span className={msg?.error ? "error" : "muted"}>
            {count > 0 ? `${count} unsaved ${count === 1 ? "change" : "changes"}` : msg?.text}
          </span>
          <span className="settings-bar-actions">
            {count > 0 && <button type="button" className="ghost" onClick={() => setEdits({})} disabled={busy}>Discard</button>}
            {count > 0 && <button type="button" onClick={save} disabled={busy || locked}>{busy ? <Busy>Saving…</Busy> : "Save"}</button>}
            {count === 0 && restart.length > 0 && !locked && (
              <button type="button" onClick={restartBackend} disabled={restarting}>{restarting ? <Busy>Restarting…</Busy> : "Restart backend"}</button>
            )}
          </span>
        </div>
      )}
    </div>
  );
}

const SOURCE = { page: "Set here", env: "From .env", default: "Default" };

export function Field({ f, group, space, edit, edited, locked, onSet, onUndo }) {
  const [info, setInfo] = useState(false);
  const value = edited ? edit : f.value;
  const reset = edited && edit === null;
  const name = f.label || f.env_key; // what a screen reader calls the box
  let input;
  if (f.secret) {
    input = (
      <div className="settings-secret">
        <input type="password" autoComplete="new-password" disabled={locked} aria-label={name}
          placeholder={reset ? "Back to .env" : f.is_set ? "Set. Type to replace it." : "Not set"}
          value={edited && edit !== null ? edit : ""} onChange={(e) => (e.target.value ? onSet(e.target.value) : onUndo())} />
        {f.is_set && !edited && !locked && <button type="button" className="ghost" onClick={() => onSet("")}>Clear</button>}
      </div>
    );
  } else if (f.type === "bool") {
    input = (
      <select disabled={locked} aria-label={name} value={reset ? "" : String(value)} onChange={(e) => onSet(e.target.value)}>
        {reset && <option value="">Back to .env</option>}
        <option value="true">On</option>
        <option value="false">Off</option>
      </select>
    );
  } else if (f.choices || f.live) {
    input = (
      <Combobox choices={f.choices || []} strict={f.strict} live={f.live ? { key: f.key, space } : null} disabled={locked} label={f.env_key}
        placeholder={reset ? "Back to .env" : f.default ? `Default: ${f.default}` : "Type to search"}
        value={reset ? "" : value ?? ""} onChange={onSet} />
    );
  } else {
    input = (
      <input type={f.type === "text" ? "text" : "number"} step={f.type === "float" ? "any" : undefined} disabled={locked} aria-label={name}
        placeholder={reset ? "Back to .env" : f.default ? `Default: ${f.default}` : ""}
        title={!reset && f.default && !value ? `Default: ${f.default}` : undefined /* a long default is cut in the box */}
        value={reset ? "" : value ?? ""} onChange={(e) => onSet(e.target.value)} />
    );
  }
  return (
    <div className={`settings-field ${edited ? "edited" : ""}`}>
      <div className="settings-label">
        {f.label && <b className="settings-name">{f.label}</b>}
        <code className={f.label ? "settings-key" : undefined}>{f.env_key}</code>
        {group && <span className="tag">{group}</span>}
        <button type="button" className={`settings-info ${info ? "open" : ""}`} aria-expanded={info}
          aria-label={`How to use ${f.label || f.env_key}`} title={[f.what || f.help, f.example && `Example: ${f.example}`, f.get && `Where to get it: ${f.get}`, f.how].filter(Boolean).join("\n\n")}
          onClick={() => setInfo((v) => !v)}>?</button>
        {f.restart && <span className="tag">Restart</span>}
        <span className={`tag source-${f.source}`}>{edited ? (reset ? "Back to .env on save" : "Changed") : SOURCE[f.source]}</span>
        {edited && <button type="button" className="link small-text" onClick={onUndo}>Undo</button>}
        {!edited && f.source === "page" && !locked && (
          <button type="button" className="link small-text" onClick={() => onSet(null)}
            title={f.env_value != null && !f.secret ? `.env says: ${f.env_value}` : "Use the .env value or the default"}>Use .env</button>
        )}
      </div>
      {(f.what || f.help) && <div className="muted small-text settings-what">{f.what || f.help}</div>}
      {info && <FieldHelp f={f} />}
      {input}
    </div>
  );
}

// The "?" beside a setting: an example, where to get it, how to fill it in, its default and the .env line.
function FieldHelp({ f }) {
  const example = f.secret ? "…" : f.value ?? f.default ?? "";
  return (
    <div className="settings-help small-text" role="note">
      {f.example && <p><b>Example.</b> {f.example}</p>}
      {f.get && <p><b>Where to get it.</b> {f.get}</p>}
      <p><b>How to set it.</b> {f.how}</p>
      {f.what && f.help && f.help !== f.what && <p><b>Technical note.</b> {f.help}</p>}
      {!f.secret && <p><b>Default.</b> {f.default ? <code>{f.default}</code> : "empty"}</p>}
      {f.restart && <p><b>When it takes effect.</b> After you save and press Restart backend.</p>}
      <p><b>In .env.</b> <code>{f.env_key}={example}</code></p>
    </div>
  );
}

const spaceName = (page, id) => page.spaces.find((s) => s.id === id)?.name || id;

// A list of settings to tick, grouped like the page. Nothing is ticked at first: you pick
// each setting to bring over, so a space only gets what it uses.
function Picker({ items, picked, setPicked }) {
  const byGroup = useMemo(() => {
    const out = new Map();
    items.forEach((i) => { if (!out.has(i.group)) out.set(i.group, []); out.get(i.group).push(i); });
    return [...out];
  }, [items]);
  const toggle = (keys, on) => setPicked((p) => {
    const n = new Set(p);
    keys.forEach((k) => (on ? n.add(k) : n.delete(k)));
    return n;
  });
  return (
    <div className="settings-picker">
      <div className="settings-picker-tools small-text">
        <button type="button" className="link" onClick={() => toggle(items.map((i) => i.key), true)}>Tick all</button>
        <button type="button" className="link" onClick={() => toggle(items.filter((i) => !i.secret).map((i) => i.key), true)}>Tick all but secrets</button>
        <button type="button" className="link" onClick={() => setPicked(new Set())}>Untick all</button>
      </div>
      {byGroup.map(([group, rows]) => {
        const all = rows.every((r) => picked.has(r.key));
        return (
          <fieldset key={group} className="settings-picker-group">
            <legend>
              <label><input type="checkbox" checked={all} onChange={(e) => toggle(rows.map((r) => r.key), e.target.checked)} /> <b>{group}</b></label>
            </legend>
            {rows.map((r) => (
              <label key={r.key} className="settings-picker-row">
                <input type="checkbox" checked={picked.has(r.key)} onChange={(e) => toggle([r.key], e.target.checked)} />
                <span>
                  {r.label && <b>{r.label} </b>}<code>{r.key}</code>{r.secret && <span className="tag">Secret</span>}
                  <span className="muted small-text settings-picker-value">{r.secret ? "Copied without being shown" : r.value}</span>
                  {r.note && <span className={`small-text ${r.warn ? "settings-picker-warn" : "muted"}`}>{r.note}</span>}
                </span>
              </label>
            ))}
          </fieldset>
        );
      })}
    </div>
  );
}

function CopySheet({ page, onClose, onDone }) {
  const others = page.spaces.filter((s) => s.id !== page.space);
  const [source, setSource] = useState(others[0]?.id);
  const [items, setItems] = useState(null);
  const [picked, setPicked] = useState(new Set());
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const here = spaceName(page, page.space);

  useEffect(() => {
    setItems(null); setPicked(new Set()); setErr("");
    api("/api/settings/copy", { params: { source, target: page.space } })
      .then((r) => setItems(r.items.map((i) => ({
        ...i,
        note: i.target === "same" ? `Same in ${here}` : i.target === "different"
          ? (i.secret ? `Replaces ${here}'s own` : `Replaces ${i.target_value}`) : `Not set in ${here}`,
        warn: i.target === "different",
      })))).catch((e) => setErr(e.message));
  }, [source]);

  async function copy() {
    setBusy(true); setErr("");
    try {
      const r = await api("/api/settings/copy", { method: "POST", body: { source, target: page.space, keys: [...picked] } });
      onDone(null, `Copied ${r.copied.length} ${r.copied.length === 1 ? "setting" : "settings"} from ${spaceName(page, source)}.`, r.restart_needed);
    } catch (e) { setErr(e.message); setBusy(false); }
  }

  return (
    <Sheet title={`Copy settings into ${here}`} onClose={onClose}>
      <p className="muted small-text">
        Tick each setting {here} should get from {spaceName(page, source)}. Nothing else is copied, and what you copy is saved as {here}'s own value, so you can change it later.
        Tokens and keys are copied on the server and never shown. Core settings (brain, owner, time zone) are already shared.
      </p>
      {others.length > 1 && (
        <label className="settings-copy-from">From{" "}
          <select value={source} onChange={(e) => setSource(e.target.value)}>
            {others.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </label>
      )}
      {err && <p className="error">{err}</p>}
      {!items && !err && <Loading />}
      {items && items.length === 0 && <p className="muted">{spaceName(page, source)} has no plugin settings set that {here} uses.</p>}
      {items && items.length > 0 && <Picker items={items} picked={picked} setPicked={setPicked} />}
      <div className="settings-sheet-actions">
        <button type="button" className="ghost" onClick={onClose}>Cancel</button>
        <button type="button" onClick={copy} disabled={busy || !picked.size}>
          {busy ? <Busy>Copying…</Busy> : `Copy ${picked.size || ""} from ${spaceName(page, source)}`}
        </button>
      </div>
    </Sheet>
  );
}

function ExportSheet({ page, onClose }) {
  const [secrets, setSecrets] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const name = spaceName(page, page.space);

  async function download() {
    setBusy(true); setErr("");
    try {
      const data = await api("/api/settings/export", { params: { space: page.space, secrets: secrets || undefined } });
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `kms-settings-${page.space}-${data.exported_at.slice(0, 10)}.json`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      onClose();
    } catch (e) { setErr(e.message); setBusy(false); }
  }

  return (
    <Sheet title={`Export ${name}'s settings`} onClose={onClose}>
      <p className="muted small-text">
        Saves every {name} setting that's set (here or in .env) to a file. Use <b>Import a file</b> in another space or
        on another Noggin, such as a server, and tick what to bring in.
      </p>
      <label className="settings-check">
        <input type="checkbox" checked={secrets} onChange={(e) => setSecrets(e.target.checked)} disabled={!page.editable} />
        Include tokens, keys and private links (calendar subscriptions)
      </label>
      {secrets && <p className="settings-picker-warn small-text">The file will hold your tokens as plain text. Keep it private and delete it once imported.</p>}
      {err && <p className="error">{err}</p>}
      <div className="settings-sheet-actions">
        <button type="button" className="ghost" onClick={onClose}>Cancel</button>
        <button type="button" onClick={download} disabled={busy}>{busy ? <Busy>Exporting…</Busy> : "Download"}</button>
      </div>
    </Sheet>
  );
}

function ImportSheet({ page, data, onClose, onDone }) {
  const name = spaceName(page, page.space);
  const fields = useMemo(() => new Map(page.groups.flatMap((g) => g.fields.map((f) => [f.key, { f, group: g.name }]))), [page]);
  const entries = Object.entries(data.values || {}).map(([k, v]) => [k.toUpperCase(), String(v)]);
  const items = entries.filter(([k]) => fields.has(k)).map(([k, v]) => {
    const { f, group } = fields.get(k);
    const same = !f.secret && f.value === v;
    return {
      key: k, group, secret: f.secret, value: v,
      note: same ? "Same here" : f.secret ? (f.is_set ? `Replaces ${name}'s own` : "Not set here")
        : f.source === "default" ? "Not set here" : `Replaces ${f.value}`,
      warn: !same && (f.secret ? f.is_set : f.source !== "default"),
    };
  });
  const skipped = entries.filter(([k]) => !fields.has(k)).map(([k]) => k);
  const [picked, setPicked] = useState(new Set());
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  async function save() {
    setBusy(true); setErr("");
    const values = Object.fromEntries(items.filter((i) => picked.has(i.key)).map((i) => [i.key, i.value]));
    try {
      const p = await api("/api/settings", { method: "PUT", body: { space: page.space, values } });
      onDone(p, `Imported ${picked.size} ${picked.size === 1 ? "setting" : "settings"} into ${name}.`, p.restart_needed);
    } catch (e) { setErr(e.message); setBusy(false); }
  }

  return (
    <Sheet title={`Import into ${name}`} onClose={onClose}>
      <p className="muted small-text">
        From {data.space_name || data.space || "a file"}{data.exported_at ? `, exported ${data.exported_at.slice(0, 10)}` : ""}.
        Tick what {name} should use. {data.secrets ? "" : "The file has no tokens or keys."}
      </p>
      {err && <p className="error">{err}</p>}
      {items.length ? <Picker items={items} picked={picked} setPicked={setPicked} />
        : <p className="muted">Nothing in this file is a setting {name} has.</p>}
      {skipped.length > 0 && (
        <p className="muted small-text">Not in {name}, so left out: {skipped.map((k) => <code key={k}>{k} </code>)}</p>
      )}
      <div className="settings-sheet-actions">
        <button type="button" className="ghost" onClick={onClose}>Cancel</button>
        <button type="button" onClick={save} disabled={busy || !picked.size}>{busy ? <Busy>Importing…</Busy> : `Import ${picked.size || ""}`}</button>
      </div>
    </Sheet>
  );
}

// A text box with a list under it that narrows as you type: type "manila" or "berlin" instead of
// scrolling 600 time zones. Arrow keys and Enter pick; a strict list only takes what's in it.
// `live` fetches the list when it opens (Todoist projects, Ollama models), added to the fixed choices.
function Combobox({ choices: fixed, strict, live, value, onChange, disabled, placeholder, label }) {
  const [text, setText] = useState(null); // what's typed, while the list is open
  const [fetched, setFetched] = useState(null); // { choices, error } once loaded
  const choices = useMemo(() => [...new Set([...(fetched?.choices || []), ...fixed])], [fetched, fixed]);
  function load() {
    if (!live || fetched) return;
    setFetched({ choices: [], loading: true });
    api("/api/settings/choices", { params: { key: live.key, space: live.space } })
      .then((r) => setFetched({ choices: r.choices, error: r.error }))
      .catch((e) => setFetched({ choices: [], error: e.message }));
  }
  const [active, setActive] = useState(0);
  const listId = useMemo(() => `combo-${label}`, [label]);
  const open = text !== null;
  const shown = useMemo(() => {
    if (!open) return [];
    const words = text.toLowerCase().replace(/[_/]/g, " ").split(/\s+/).filter(Boolean);
    const norm = (c) => c.toLowerCase().replace(/[_/]/g, " ");
    const hits = choices.filter((c) => words.every((w) => norm(c).includes(w)));
    // Starts-with first ("man" → America/Manaus after Asia/Manila? no: a word starting with it first).
    const starts = (c) => words.length && norm(c).split(" ").some((p) => p.startsWith(words[0]));
    return [...hits.filter(starts), ...hits.filter((c) => !starts(c))].slice(0, 50);
  }, [choices, text, open]);

  function pick(c) { onChange(c); setText(null); }
  function key(e) {
    if (!open && (e.key === "ArrowDown" || e.key === "Enter")) { setText(""); setActive(0); e.preventDefault(); return; }
    if (e.key === "ArrowDown") { setActive((a) => Math.min(a + 1, shown.length - 1)); e.preventDefault(); }
    else if (e.key === "ArrowUp") { setActive((a) => Math.max(a - 1, 0)); e.preventDefault(); }
    else if (e.key === "Enter") { e.preventDefault(); if (shown[active]) pick(shown[active]); else if (!strict && text) pick(text); }
    else if (e.key === "Escape") setText(null);
  }
  // Leaving the box keeps what was typed straight away, so a Save button clicked next already has it.
  function leave() {
    if (text !== null && !strict && text.trim()) onChange(text.trim());
    setText(null);
  }

  return (
    <div className={`combo ${disabled ? "" : "combo-arrow"}`}>
      <input type="text" role="combobox" aria-expanded={open} aria-controls={listId} aria-autocomplete="list"
        aria-activedescendant={open && shown[active] ? `${listId}-${active}` : undefined}
        disabled={disabled} placeholder={open ? (choices.length ? `Type to search ${choices.length} choices` : "Type a value") : placeholder}
        value={open ? text : value} onFocus={() => { setText(""); setActive(0); load(); }} onBlur={leave}
        onChange={(e) => { setText(e.target.value); setActive(0); }} onKeyDown={key} />
      {open && (
        <ul className="combo-list" id={listId} role="listbox">
          {shown.map((c, i) => (
            <li key={c} id={`${listId}-${i}`} role="option" aria-selected={i === active} className={`${i === active ? "active" : ""} ${c === value ? "current" : ""}`}
              onMouseDown={(e) => { e.preventDefault(); pick(c); }} onMouseEnter={() => setActive(i)}>{c}</li>
          ))}
          {fetched?.loading && <li className="muted combo-none loading"><Spinner />Loading the list…</li>}
          {fetched?.error && <li className="muted combo-none">{fetched.error}. You can still type a value.</li>}
          {!shown.length && !fetched?.loading && (
            <li className="muted combo-none">{strict ? "Nothing matches. Try another word." : text ? `Press Enter to use “${text}”` : "Type a value"}</li>
          )}
        </ul>
      )}
    </div>
  );
}
