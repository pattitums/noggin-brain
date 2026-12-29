import { useEffect, useMemo, useState } from "react";
import { PLUGINS } from "../plugins/index.js";
import { api, getSpace } from "./api.js";
import Icon from "./Icon.jsx";
import ActionLink from "./ActionLink.jsx";
import { Busy, Loading } from "./Spinner.jsx";

// Every plugin there is, built in or extra: what it does, whether it's on and set up in a space,
// what it needs, and where its settings are (GET /api/plugins/catalog, core/plugin_catalog.py).
const FILTERS = [
  { id: "all", label: "All", test: () => true },
  { id: "on", label: "On", test: (p) => p.on },
  { id: "setup", label: "Needs setup", test: (p) => p.on && p.status && p.status !== "ready" },
  { id: "off", label: "Off", test: (p) => !p.on },
  { id: "extra", label: "Extra", test: (p) => p.source === "extra" },
];

const STATE = {
  ready: { dot: "ok", text: "Ready" },
  needs_setup: { dot: "warn", text: "Needs setup" },
  needs_signin: { dot: "warn", text: "Needs sign-in" },
  error: { dot: "error", text: "Not working" },
};

export default function Plugins({ onChange, onOpen }) {
  const [page, setPage] = useState(null);
  const [space, setSpace] = useState(getSpace);
  const [filter, setFilter] = useState("all");
  const [q, setQ] = useState("");
  const [ask, setAsk] = useState(null); // { id, on, also: [names] } waiting for an OK
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState(null); // { text, error }
  const [restarting, setRestarting] = useState(false);

  const load = (sp = space) => api("/api/plugins/catalog", { params: { space: sp } })
    .then((p) => { setPage(p); setSpace(p.space); }).catch((e) => setMsg({ text: e.message, error: true }));
  useEffect(() => { load(); }, []);

  const byId = useMemo(() => new Map((page?.plugins || []).map((p) => [p.id, p])), [page]);
  const tabs = useMemo(() => new Map(PLUGINS.map((t) => [t.id, t])), []);
  if (!page) return msg ? <p className="warn-text">{msg.text}</p> : <Loading />;

  const name = (id) => byId.get(id)?.name || id;
  const names = (ids) => list(ids.map(name));
  const words = q.trim().toLowerCase();
  const shown = page.plugins.filter(FILTERS.find((f) => f.id === filter).test)
    .filter((p) => !words || `${p.name} ${p.id} ${p.description}`.toLowerCase().includes(words));
  const count = (f) => page.plugins.filter(f.test).length;
  const spaces = page.spaces || [];

  // What else switching this one changes: its requirements (on) or what requires it (off).
  function also(p, on) {
    const out = new Set();
    const walk = (id) => {
      const cur = byId.get(id);
      if (!cur) return;
      const next = on ? cur.requires : page.plugins.filter((x) => x.requires.includes(id)).map((x) => x.id);
      next.forEach((n) => { const x = byId.get(n); if (x && x.on !== on && !out.has(n)) { out.add(n); walk(n); } });
    };
    walk(p.id);
    return [...out];
  }

  function toggle(p, on) {
    const others = also(p, on);
    if (others.length) setAsk({ id: p.id, on, also: others });
    else doSwitch(p.id, on);
  }

  async function doSwitch(id, on) {
    setAsk(null); setBusy(id); setMsg(null);
    try {
      const r = await api("/api/plugins/switch", { method: "PUT", body: { space, id, on } });
      setPage(r);
      const what = `${on ? "Turned on" : "Turned off"} ${list(r.changed.map((x) => r.plugins.find((p) => p.id === x)?.name || x))}`;
      setMsg({ text: r.is_main ? `${what}. Restart the backend to apply it.` : `${what} in ${r.space_name}.` });
      if (!r.is_main) onChange?.();
    } catch (e) { setMsg({ text: e.message, error: true }); }
    finally { setBusy(""); }
  }

  async function restart() {
    setRestarting(true); setMsg({ text: "Restarting the backend…" });
    try { await api("/api/settings/restart", { method: "POST" }); } catch (e) { setMsg({ text: e.message, error: true }); setRestarting(false); return; }
    await new Promise((r) => setTimeout(r, 2000));
    for (let i = 0; i < 30; i++) {
      try { await api("/health"); break; } catch { await new Promise((r) => setTimeout(r, 2000)); }
    }
    setRestarting(false);
    setMsg({ text: "The backend restarted with your plugins." });
    load(); onChange?.();
  }

  function openSettings(id) {
    const url = new URL(window.location.href);
    url.searchParams.set("group", id);
    window.history.replaceState(window.history.state, "", url);
    onOpen?.("settings");
  }

  const pendingOn = page.pending.on.map(name);
  const pendingOff = page.pending.off.map(name);

  return (
    <div className="plugins-page">
      <h2 className="tab-title">Plugins</h2>
      <p className="muted">
        Everything beyond the brain and its memory is a plugin: each source, tab and brain tool. Turn on the ones you use,
        see what each one needs, and open its settings.
      </p>
      {!page.editable && <p className="settings-locked">Set a password to turn plugins on or off here: open the setup guide from Settings, or set API_TOKEN in .env.</p>}

      {page.restart_needed && (
        <div className="plugins-restart">
          <div>
            <b>Restart the backend to apply your changes.</b>
            <span className="muted small-text">
              {pendingOn.length ? ` Turns on ${list(pendingOn)}.` : ""}{pendingOff.length ? ` Turns off ${list(pendingOff)}.` : ""}
            </span>
          </div>
          <button type="button" onClick={restart} disabled={restarting || !page.editable}>{restarting ? <Busy>Restarting…</Busy> : "Restart now"}</button>
        </div>
      )}

      <div className="plugins-tools">
        <input type="search" placeholder="Find a plugin" value={q} onChange={(e) => setQ(e.target.value)} />
        {spaces.length > 1 && (
          <select value={space} onChange={(e) => { setAsk(null); setMsg(null); load(e.target.value); }} aria-label="Space">
            {spaces.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        )}
      </div>
      <div className="plugins-filters" role="tablist" aria-label="Show">
        {FILTERS.map((f) => (
          <button key={f.id} type="button" role="tab" aria-selected={filter === f.id}
            className={`quick-chip ${filter === f.id ? "on" : ""}`} onClick={() => setFilter(f.id)}>
            {f.label} <span className="plugins-count">{count(f)}</span>
          </button>
        ))}
      </div>
      {!page.is_main && (
        <p className="muted small-text">
          Showing {page.space_name}. A plugin turned off here keeps its settings; its tab and brain tools are hidden in this
          space only. Plugins off in {spaces.find((s) => s.id === page.main_space)?.name || "the main space"} don't run anywhere.
        </p>
      )}
      {msg && <p className={msg.error ? "warn-text" : "muted"} role="status">{msg.text}</p>}

      <div className="plugins-list">
        {shown.map((p) => (
          <PluginCard key={p.id} p={p} tab={tabs.get(p.id)} page={page} name={name} names={names} busy={busy === p.id}
            ask={ask?.id === p.id ? ask : null} onToggle={(on) => toggle(p, on)} onConfirm={() => doSwitch(ask.id, ask.on)}
            onCancel={() => setAsk(null)} onSettings={() => openSettings(p.id)} onOpen={onOpen} />
        ))}
        {shown.length === 0 && <p className="muted">No plugin fits.</p>}
      </div>

      {page.broken.length > 0 && (
        <>
          <h3>Couldn't load</h3>
          <ul className="plugins-broken">
            {page.broken.map((b) => <li key={b.id}><b>{b.id}</b> <span className="warn-text small-text">{b.error}</span></li>)}
          </ul>
        </>
      )}

      <AddPlugins api={page.plugin_api} />
    </div>
  );
}

function PluginCard({ p, tab, page, name, names, busy, ask, onToggle, onConfirm, onCancel, onSettings, onOpen }) {
  const st = p.on ? STATE[p.status] || STATE.error : null;
  const willRun = page.is_main && page.pending.on.includes(p.id);
  const willStop = page.is_main && page.pending.off.includes(p.id);
  const mainOff = !page.is_main && !p.loaded;
  const facts = [
    p.requires.length > 0 && <span key="r">Needs {names(p.requires)}</span>,
    p.needed_by.length > 0 && <span key="n">Needed by {names(p.needed_by)}</span>,
    p.uses.length > 0 && <span key="u">Works with {names(p.uses)} when they're set up</span>,
    p.brings.length > 0 && <span key="b">Turns on {names(p.brings)}</span>,
  ].filter(Boolean);
  const parts = [
    tab && "a tab",
    p.tools.length > 0 && `${p.tools.length} brain ${p.tools.length === 1 ? "tool" : "tools"}`,
    p.jobs.length > 0 && `${p.jobs.length} scheduled ${p.jobs.length === 1 ? "job" : "jobs"}`,
  ].filter(Boolean);

  return (
    <article className={`plugin-card ${p.on ? "on" : "off"}`}>
      <div className="plugin-head">
        <span className="plugin-icon"><Icon name={tab?.icon ? p.id : "plugins"} path={tab?.icon} size={20} /></span>
        <div className="plugin-title">
          <b>{p.name}</b>
          <span className="plugin-badges">
            {p.source === "extra" ? <span className="tag extra">Extra{p.version ? ` ${p.version}` : ""}</span> : <span className="tag">Built in</span>}
          </span>
        </div>
        <label className="switch" title={mainOff ? `Off in ${page.spaces?.[0]?.name || "the main space"}` : p.on ? "Turn off" : "Turn on"}>
          <input type="checkbox" role="switch" checked={p.on !== willStop && (p.on || willRun)} aria-label={`${p.name} on`}
            disabled={!page.editable || busy || mainOff} onChange={(e) => onToggle(e.target.checked)} />
          <span aria-hidden="true" />
        </label>
      </div>
      <p className="plugin-desc">{p.description}</p>

      <div className="plugin-state small-text">
        {willRun ? <><i className="dot" /> On after a restart</>
          : willStop ? <><i className="dot" /> Off after a restart</>
          : mainOff ? <><i className="dot" /> <span className="muted">Off in every space. Turn it on in {page.spaces?.[0]?.name || "the main space"} first.</span></>
          : !p.on ? <><i className="dot" /> <span className="muted">Off</span></>
          : <>
              <i className={`dot ${st.dot}`} /> <span className={st.dot === "ok" ? "" : "warn-text"}>{st.text}</span>
              {p.detail && <span className="muted"> · {p.detail}</span>}
              {p.action && <> · <ActionLink action={p.action} /></>}
            </>}
      </div>
      {p.problem && <p className="warn-text small-text">{p.problem}</p>}

      {ask && (
        <div className="plugin-ask small-text" role="alert">
          <span>{ask.on ? `${p.name} needs ${list(ask.also.map(name))}, so ${ask.also.length > 1 ? "they turn" : "it turns"} on too.`
            : `${list(ask.also.map(name))} ${ask.also.length > 1 ? "need" : "needs"} ${p.name}, so ${ask.also.length > 1 ? "they turn" : "it turns"} off too.`}</span>
          <span className="plugin-ask-actions">
            <button type="button" className="small" onClick={onConfirm}>{ask.on ? "Turn on" : "Turn off"} {ask.also.length + 1}</button>
            <button type="button" className="ghost small" onClick={onCancel}>Cancel</button>
          </span>
        </div>
      )}

      {facts.length > 0 && <div className="plugin-facts small-text muted">{facts}</div>}

      <div className="plugin-actions small-text">
        {parts.length > 0 && <span className="muted">Adds {list(parts)}</span>}
        <span className="plugin-links">
          {tab && p.on && p.loaded && <button type="button" className="link" onClick={() => onOpen?.(p.id)}>Open tab</button>}
          {p.settings && p.loaded && <button type="button" className="link" onClick={onSettings}>Settings</button>}
        </span>
      </div>

      {(p.tools.length > 0 || p.jobs.length > 0 || p.source === "extra") && (
        <details className="plugin-more small-text">
          <summary className="muted">Details</summary>
          <dl>
            {p.source === "extra" && (
              <>
                <div><dt>Version</dt><dd>{p.version || <span className="muted">not given (no kms-plugin.json)</span>}</dd></div>
                {p.author && <div><dt>By</dt><dd>{p.author}</dd></div>}
                {p.license && <div><dt>License</dt><dd>{p.license}</dd></div>}
                {p.homepage && <div><dt>Source</dt><dd><a href={p.homepage} target="_blank" rel="noreferrer">{p.homepage.replace(/^https?:\/\//, "")}</a></dd></div>}
                <div><dt>Folder</dt><dd><code>extra-plugins/{p.id}</code></dd></div>
              </>
            )}
            {p.tools.length > 0 && <div><dt>Brain tools</dt><dd>{p.tools.map((t) => <code key={t}>{t}</code>)}</dd></div>}
            {p.jobs.length > 0 && <div><dt>Scheduled</dt><dd>{p.jobs.map((j) => <span key={j.id}>{j.description} <span className="muted">({j.when})</span></span>)}</dd></div>}
            <div><dt>Id</dt><dd><code>{p.id}</code></dd></div>
          </dl>
        </details>
      )}
    </article>
  );
}

// How to add plugins from other people, or write one: the commands, ready to copy.
function AddPlugins({ api: contract }) {
  const [copied, setCopied] = useState("");
  const copy = (k, v) => navigator.clipboard?.writeText(v).then(() => { setCopied(k); setTimeout(() => setCopied(""), 1500); }).catch(() => {});
  const cmds = [
    { k: "install", label: "1. On the computer that runs Noggin, in its folder, install the plugin from its git address:",
      cmd: "python3 scripts/kms_plugins.py install <git URL> --yes",
      note: "It checks the plugin's kms-plugin.json, runs its tests, and puts it in extra-plugins/. Without --yes it only shows what the plugin is." },
    { k: "build", label: "2. Rebuild so the backend and dashboard load it:", cmd: "docker compose up -d --build" },
  ];
  return (
    <div className="plugins-add">
      <h3>Add a plugin from someone else</h3>
      <p className="small-text">
        Plugins from other people live in <code>extra-plugins/</code>, one folder each, and show here under <b>Extra</b>.
        A plugin runs with full access to your Noggin and its data, so install only code you trust.
      </p>
      {cmds.map((c) => (
        <div key={c.k} className="plugins-step small-text">
          <span>{c.label}</span>
          <div className="setup-copy"><code>{c.cmd}</code>
            <button type="button" className="ghost small" onClick={() => copy(c.k, c.cmd)}>{copied === c.k ? "Copied" : "Copy"}</button>
          </div>
          {c.note && <span className="muted">{c.note}</span>}
        </div>
      ))}
      <p className="small-text">3. Turn it on here if it's off, then fill in its settings.</p>
      <p className="muted small-text">
        Write your own with <code>python3 scripts/kms_plugins.py new &lt;id&gt; --extra</code>; remove one
        with <code>python3 scripts/kms_plugins.py remove &lt;id&gt; --yes</code>. The guide is docs/plugins.md, "Extra plugins".
        This Noggin runs plugin contract {contract}.
      </p>
    </div>
  );
}

function list(items) {
  if (items.length <= 1) return items.join("");
  return `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
}
