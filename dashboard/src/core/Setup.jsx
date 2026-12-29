import { useEffect, useMemo, useState } from "react";
import { MAIN_SPACE, api, setToken } from "./api.js";
import Markdown from "./Markdown.jsx";
import { Field } from "./Settings.jsx";
import { ThemeToggle, Wordmark } from "./Brand.jsx";
import ActionLink from "./ActionLink.jsx";
import { Busy } from "./Spinner.jsx";

// The setup guide: a step at a time through what a new install needs. It opens by itself on a
// new install and can be reopened from Settings. Every step can be skipped and come back to.
// Settings are read and saved through the Settings tab's routes; the guide only adds its own
// state, the setup code and the plugins' "how to connect" (core/setup.py).

const STATUS = { ready: "Ready", needs_setup: "Not set up", needs_signin: "Needs sign-in", error: "Error" };

export default function Setup({ health, start, onClose, onSignedIn }) {
  const needsPassword = !!health?.setup?.needs_password;
  const [guide, setGuide] = useState(null);
  const [page, setPage] = useState(null);
  const [err, setErr] = useState(null); // { text, signIn }
  const [at, setAt] = useState(null); // current step id
  const [readyAtStart, setReadyAtStart] = useState(null);
  const [restarting, setRestarting] = useState(false);
  const [needRestart, setNeedRestart] = useState(false); // saved settings that are read at start

  async function load() {
    try {
      const [g, p] = await Promise.all([api("/api/setup"), api("/api/settings", { space: MAIN_SPACE, params: { space: MAIN_SPACE } })]);
      setGuide(g); setPage(p); setErr(null);
      // Which plugins already worked when the guide opened. Kept fixed, so a step you just
      // finished doesn't vanish from the list under you.
      setReadyAtStart((r) => r || new Set(g.plugins.filter((x) => x.status === "ready").map((x) => x.id)));
      return g;
    } catch (e) {
      setErr({ text: e.message, signIn: e.status === 401 });
      return null;
    }
  }
  useEffect(() => { if (!needsPassword) load(); }, [needsPassword]);

  const steps = useMemo(() => buildSteps(guide, page, readyAtStart), [guide, page, readyAtStart]);
  useEffect(() => {
    if (!guide || at) return;
    // Start at the step asked for ("plugin:notion", from a tab that isn't connected yet; a plugin
    // without its own step is in Extras), else at the first step that isn't done or skipped yet.
    const asked = start && steps.find((s) => s.id === start || (s.plugins || []).some((p) => `plugin:${p.id}` === start));
    setAt((asked || steps.find((s) => !guide.steps[s.id]) || steps[0]).id);
  }, [guide, steps]);
  // A new step starts at its top, not wherever the last (often long) step was scrolled to.
  useEffect(() => { if (at) window.scrollTo({ top: 0 }); }, [at]);

  if (needsPassword) {
    return (
      <Frame>
        <PasswordStep locked={!!health?.setup?.locked} onDone={(pw) => { setToken(pw); onSignedIn?.(pw); }} onSkip={onClose} />
      </Frame>
    );
  }
  if (err?.signIn) {
    return <Frame><SignIn onDone={(pw) => { setToken(pw); onSignedIn?.(pw); load(); }} onClose={onClose} /></Frame>;
  }
  if (!guide || !page || !at) {
    return <Frame><p className={err ? "error" : "muted"}>{err ? err.text : "Loading…"}</p></Frame>;
  }

  const idx = Math.max(0, steps.findIndex((s) => s.id === at));
  const step = steps[idx];
  const fields = new Map(page.groups.flatMap((g) => g.fields.map((f) => [f.key, f])));

  async function mark(id, state) {
    try { const s = await api("/api/setup/step", { method: "PUT", body: { id, state } }); setGuide((g) => ({ ...g, steps: s.steps })); } catch { /* the step still moves on */ }
  }
  const next = () => setAt(steps[Math.min(idx + 1, steps.length - 1)].id);
  const back = () => setAt(steps[Math.max(idx - 1, 0)].id);

  // Stop the backend so Docker starts it again, then wait for it and reload the guide.
  async function restart() {
    setRestarting(true);
    try { await api("/api/settings/restart", { method: "POST" }); } catch { /* it may already be going */ }
    await new Promise((r) => setTimeout(r, 2000));
    for (let i = 0; i < 40; i++) {
      try { await api("/health"); break; } catch { await new Promise((r) => setTimeout(r, 2000)); }
    }
    await load();
    setRestarting(false);
    setNeedRestart(false);
  }

  async function finish() {
    try { await api("/api/setup/finish", { method: "POST", body: { finished: true } }); } catch { /* closes anyway */ }
    onClose();
  }

  const common = {
    step, fields, guide, page, reload: load, restart, restarting, needRestart,
    setPage: (p) => { setPage(p); if (p.restart_needed?.length) setNeedRestart(true); },
    onDone: async () => { await mark(step.id, "done"); next(); },
    onSkip: async () => { await mark(step.id, "skipped"); next(); },
    onBack: idx > 0 ? back : null,
  };
  const Body = step.Body;

  return (
    <Frame onClose={finish} closeLabel="Close the guide">
      <div className="setup-layout">
        <ol className="setup-steps" aria-label="Steps">
          {steps.map((s, i) => {
            const state = guide.steps[s.id];
            return (
              <li key={s.id}>
                <button type="button" className={`setup-step ${s.id === at ? "active" : ""} ${state || ""}`}
                  aria-current={s.id === at ? "step" : undefined} onClick={() => setAt(s.id)}>
                  <span className="setup-step-mark" aria-hidden="true">{state === "done" ? "✓" : state === "skipped" ? "–" : i + 1}</span>
                  <span>{s.title}{s.optional && <span className="muted small-text"> · optional</span>}</span>
                </button>
              </li>
            );
          })}
        </ol>
        <div className="setup-body">
          <p className="muted small-text">Step {idx + 1} of {steps.length}{steps.some((x) => x.optional) && ` · ${steps.filter((x) => x.optional).length} optional`}</p>
          <Body key={step.id} {...common} onFinish={finish} steps={steps} />
        </div>
      </div>
    </Frame>
  );
}

function Frame({ children, onClose, closeLabel }) {
  return (
    <div className="setup">
      <header className="setup-head">
        <div><Wordmark /><span className="muted">Setup</span></div>
        <div className="setup-head-actions">
          <ThemeToggle />
          {onClose && <button type="button" className="ghost small" onClick={onClose}>{closeLabel}</button>}
        </div>
      </header>
      <main className="setup-main">{children}</main>
    </div>
  );
}

// --- which steps there are ---

function buildSteps(guide, page, readyAtStart) {
  if (!guide || !page) return [];
  const groups = new Map(page.groups.map((g) => [g.id, g]));
  const withSetup = guide.plugins.filter((p) => p.loaded && (p.guide || groups.get(p.id)?.fields.length));
  // Plugins still to connect get a step each, ones that build on others after them. Plugins with
  // nothing to connect, and ones that already work, share one "Extras" step, so the guide stays short.
  const ready = (p) => !!readyAtStart?.has(p.id);
  const connect = withSetup.filter((p) => !p.guide?.optional && !ready(p))
    .sort((a, b) => a.requires.length - b.requires.length);
  const extras = withSetup.filter((p) => p.guide?.optional || ready(p));
  return [
    { id: "basics", title: "About you", Body: BasicsStep },
    { id: "brain", title: "The brain", Body: BrainStep },
    { id: "plugins", title: "Choose plugins", Body: PluginsStep },
    ...connect.map((p) => ({ id: `plugin:${p.id}`, title: p.name, Body: PluginStep, plugin: p })),
    ...(extras.length ? [{ id: "extras", title: "Extras", optional: true, Body: ExtrasStep, plugins: extras }] : []),
    { id: "spaces", title: "Spaces", optional: true, Body: SpacesStep },
    { id: "remote", title: "Phone and remote access", optional: true, Body: RemoteStep },
    { id: "finish", title: "Done", Body: FinishStep },
  ];
}

// --- shared pieces ---

// Edits for the settings of one step, saved through PUT /api/settings.
function useEdits(initial = {}) {
  const [edits, setEdits] = useState(initial);
  return {
    edits, setEdits,
    set: (key, value) => setEdits((e) => ({ ...e, [key]: value })),
    undo: (key) => setEdits((e) => { const n = { ...e }; delete n[key]; return n; }),
  };
}

async function saveEdits(edits, setPage) {
  if (!Object.keys(edits).length) return { restart_needed: [] };
  const p = await api("/api/settings", { method: "PUT", body: { space: MAIN_SPACE, values: edits } });
  setPage(p);
  return p;
}

function Fields({ keys, fields, ed }) {
  const shown = keys.map((k) => fields.get(k)).filter(Boolean);
  return (
    <div className="settings-fields setup-fields">
      {shown.map((f) => (
        <Field key={f.key} f={f} space={MAIN_SPACE} edit={ed.edits[f.key]} edited={f.key in ed.edits} locked={false}
          onSet={(v) => ed.set(f.key, v)} onUndo={() => ed.undo(f.key)} />
      ))}
    </div>
  );
}

function Actions({ onBack, onSkip, onSave, saving, saveLabel = "Save and continue", note, error, skipLabel = "Skip for now" }) {
  return (
    <div className="setup-actions">
      {(error || note) && <p className={`small-text ${error ? "error" : "muted"}`}>{error || note}</p>}
      <div className="setup-buttons">
        {onBack && <button type="button" className="ghost" onClick={onBack}>Back</button>}
        <span className="setup-grow" />
        {onSkip && <button type="button" className="ghost" onClick={onSkip}>{skipLabel}</button>}
        <button type="button" onClick={onSave} disabled={saving}>{saving ? <Busy>Saving…</Busy> : saveLabel}</button>
      </div>
    </div>
  );
}

// Save this step's edits, then mark it done. Settings marked Restart are listed for the last step.
function useSave(ed, { setPage, onDone }) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  async function save(after) {
    setSaving(true); setError("");
    try {
      const p = await saveEdits(ed.edits, setPage);
      ed.setEdits({});
      if (after) await after(p);
      else await onDone();
    } catch (e) { setError(e.message); }
    finally { setSaving(false); }
  }
  return { save, saving, error, setError };
}

// --- steps ---

function PasswordStep({ onDone, onSkip, locked }) {
  const [code, setCode] = useState("");
  const [pw, setPw] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [skipping, setSkipping] = useState(false);

  async function claim(e) {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      await api("/api/setup/claim", { method: "POST", body: { code, password: pw } });
      onDone(pw);
    } catch (err) { setError(err.message); setBusy(false); }
  }
  async function skip() {
    try { await api("/api/setup/dismiss", { method: "POST" }); } catch { /* closes anyway */ }
    onSkip();
  }

  return (
    <form className="setup-card" onSubmit={claim}>
      <h2>Welcome to Noggin. First, choose a password</h2>
      <p>
        Your Noggin has no password yet, so anyone who can open this page could use it. To prove it's you, type the
        setup code the backend printed when it started. On the computer running Noggin, run:
      </p>
      <pre className="setup-code">docker compose logs backend | grep "setup code"</pre>
      <label>Setup code
        <input value={code} onChange={(e) => setCode(e.target.value)} placeholder="ABCDE-FGH23" autoFocus
          autoComplete="one-time-code" spellCheck={false} />
      </label>
      <label>New password
        <span className="setup-password">
          <input type={show ? "text" : "password"} value={pw} onChange={(e) => setPw(e.target.value)}
            autoComplete="new-password" placeholder="At least 12 characters" spellCheck={false} />
          <button type="button" className="ghost" onClick={() => setShow((v) => !v)}>{show ? "Hide" : "Show"}</button>
          <button type="button" className="ghost" onClick={() => { setPw(randomPassword()); setShow(true); }}>Make one</button>
        </span>
      </label>
      <p className="muted small-text">
        Keep it in your password manager. Each new browser or phone asks for it once. It's saved as API_TOKEN in the
        backend's data folder, and the setup code stops working.
      </p>
      {error && <p className="error small-text">{error}</p>}
      <div className="setup-buttons">
        {!locked && <button type="button" className="link small-text" onClick={() => setSkipping(true)}>Skip setup</button>}
        <span className="setup-grow" />
        <button type="submit" disabled={busy || !code.trim() || pw.length < 12}>{busy ? <Busy>Saving…</Busy> : "Set password"}</button>
      </div>
      {locked && (
        <p className="muted small-text">
          Noggin stays locked until it has a password. To run it without one (only on a computer nobody else can reach),
          set ALLOW_NO_PASSWORD=true in .env and restart the backend.
        </p>
      )}
      {skipping && (
        <div className="setup-warn small-text">
          <p>Without a password anyone who can reach this page can read your data, and the Settings tab stays read-only. You can still set everything in .env.</p>
          <button type="button" className="ghost small" onClick={skip}>Skip anyway</button>{" "}
          <button type="button" className="link small-text" onClick={() => setSkipping(false)}>Cancel</button>
        </div>
      )}
    </form>
  );
}

function SignIn({ onDone, onClose }) {
  const [pw, setPw] = useState("");
  return (
    <form className="setup-card" onSubmit={(e) => { e.preventDefault(); onDone(pw); }}>
      <h2>Sign in to continue setup</h2>
      <p className="muted">Type the password you chose for this Noggin (its API_TOKEN).</p>
      <input type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoFocus autoComplete="current-password" />
      <div className="setup-buttons">
        <button type="button" className="ghost" onClick={onClose}>Not now</button>
        <span className="setup-grow" />
        <button type="submit" disabled={!pw}>Sign in</button>
      </div>
    </form>
  );
}

function randomPassword() {
  const bytes = crypto.getRandomValues(new Uint8Array(18));
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_");
}

function BasicsStep({ fields, setPage, onDone, onSkip, onBack }) {
  // Suggest what this browser knows, where the setting is still at its default.
  const suggest = {};
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const here = window.location.origin;
  if (fields.get("TIMEZONE")?.source === "default" && tz && tz !== fields.get("TIMEZONE").value) suggest.TIMEZONE = tz;
  if (fields.get("LOCALE")?.source === "default" && navigator.language && navigator.language !== fields.get("LOCALE").value) suggest.LOCALE = navigator.language;
  const ed = useEdits(suggest);
  const s = useSave(ed, { setPage, onDone });
  const base = ed.edits.PUBLIC_BASE_URL ?? fields.get("PUBLIC_BASE_URL")?.value;
  const dash = ed.edits.DASHBOARD_URL ?? fields.get("DASHBOARD_URL")?.value;
  return (
    <div className="setup-card">
      <h2>About you</h2>
      <p>The brain uses your name, and your time zone decides what "today" is and when daily jobs run. Currency and locale set how amounts and dates are written.</p>
      {Object.keys(suggest).length > 0 && <p className="muted small-text">Time zone and locale are filled in from this browser. Change them if they're wrong.</p>}
      <Fields keys={["OWNER_NAME", "TIMEZONE", "CURRENCY", "LOCALE"]} fields={fields} ed={ed} />
      <h3>This dashboard's address</h3>
      <p className="small-text">
        Sign-ins such as Google's send you back here, so Noggin needs to know its address. You opened this page at <code>{here}</code>.
      </p>
      {(base !== here || dash !== here) && (
        <button type="button" className="ghost small" onClick={() => { ed.set("PUBLIC_BASE_URL", here); ed.set("DASHBOARD_URL", here); }}>
          Use {here}
        </button>
      )}
      <Fields keys={["PUBLIC_BASE_URL", "DASHBOARD_URL"]} fields={fields} ed={ed} />
      <Actions onBack={onBack} onSkip={onSkip} onSave={() => s.save()} saving={s.saving} error={s.error} />
    </div>
  );
}

function BrainStep({ fields, setPage, onDone, onSkip, onBack }) {
  const ed = useEdits();
  const s = useSave(ed, { setPage, onDone });
  const provider = ed.edits.LLM_PROVIDER ?? fields.get("LLM_PROVIDER")?.value ?? "anthropic";
  const [test, setTest] = useState(null); // { busy } | { ok, reply, error }
  const keys = provider === "anthropic" ? ["ANTHROPIC_API_KEY", "LLM_MODEL"] : ["OPENAI_COMPAT_BASE_URL", "OPENAI_COMPAT_API_KEY", "LLM_MODEL"];

  async function runTest() {
    setTest({ busy: true });
    await s.save(async () => {
      const r = await api("/api/setup/test-brain", { method: "POST" });
      setTest(r);
    });
    setTest((t) => (t?.busy ? null : t));
  }

  return (
    <div className="setup-card">
      <h2>The brain</h2>
      <p>The brain is the language model that answers in chat, files what you capture and writes your briefs. Pick where it runs.</p>
      <div className="setup-choice" role="radiogroup" aria-label="Provider">
        <label className={provider === "anthropic" ? "on" : ""}>
          <input type="radio" name="provider" checked={provider === "anthropic"} onChange={() => ed.set("LLM_PROVIDER", "anthropic")} />
          <b>Claude</b><span className="muted small-text">From Anthropic. Needs an API key.</span>
        </label>
        <label className={provider !== "anthropic" ? "on" : ""}>
          <input type="radio" name="provider" checked={provider !== "anthropic"} onChange={() => ed.set("LLM_PROVIDER", "openai_compat")} />
          <b>Another provider</b><span className="muted small-text">OpenAI, OpenRouter, or a model on your computer (Ollama, LM Studio).</span>
        </label>
      </div>
      {provider === "anthropic" ? (
        <p className="small-text">Get a key at <a href="https://console.anthropic.com/settings/keys" target="_blank" rel="noopener noreferrer">console.anthropic.com</a> &gt; API keys &gt; Create key, and paste it below.</p>
      ) : (
        <p className="small-text">Give the server's /v1 address and the model's name, such as <code>qwen3:8b</code>. Fill in the model: the default is a Claude model, which other providers don't have. For Ollama on this computer the address is <code>http://host.docker.internal:11434/v1</code> and there's no key.</p>
      )}
      <Fields keys={keys} fields={fields} ed={ed} />
      <p className="muted small-text">A cheaper model for easy jobs and models in between can be added later in Settings &gt; Brain.</p>
      <div className="setup-test">
        <button type="button" className="ghost small" onClick={runTest} disabled={test?.busy || s.saving}>{test?.busy ? <Busy>Testing…</Busy> : "Save and test"}</button>
        {test && !test.busy && (test.ok
          ? <span className="ok-text small-text">It works: {test.model} answered "{test.reply}".</span>
          : <span className="error small-text">{test.error}</span>)}
      </div>
      <Actions onBack={onBack} onSkip={onSkip} onSave={() => s.save()} saving={s.saving} error={s.error} />
    </div>
  );
}

function PluginsStep({ guide, setPage, onDone, onSkip, onBack, restart, restarting }) {
  const all = guide.plugins;
  // A plugin that has connecting steps and isn't working yet needs an outside app or account.
  const connects = (p) => !!p.guide && !p.guide.optional && p.status !== "ready";
  // While PLUGINS was never chosen ("all"), start with those unticked, along with anything
  // that needs one of them: Noggin works on its own, and you tick the apps you use.
  const [on, setOn] = useState(() => {
    const n = new Set(all.filter((p) => p.loaded).map((p) => p.id));
    if (guide.plugins_setting !== "all") return n;
    const drop = (x) => { n.delete(x); all.filter((p) => p.requires.includes(x)).forEach((p) => n.has(p.id) && drop(p.id)); };
    all.filter(connects).forEach((p) => drop(p.id));
    return n;
  });
  const [error, setError] = useState("");
  const byId = new Map(all.map((p) => [p.id, p]));
  const wasOn = all.filter((p) => p.loaded).map((p) => p.id).sort().join(",");

  function toggle(id, value) {
    const n = new Set(on);
    const add = (x) => { n.add(x); (byId.get(x)?.requires || []).forEach(add); };
    const drop = (x) => { n.delete(x); all.filter((p) => p.requires.includes(x)).forEach((p) => drop(p.id)); };
    value ? add(id) : drop(id);
    setOn(n);
  }

  async function save() {
    setError("");
    const ids = all.map((p) => p.id).filter((id) => on.has(id));
    if (ids.slice().sort().join(",") === wasOn) { await onDone(); return; }
    // A plugin split from another comes on with it unless the list says "-id" (Plugin.split_from).
    const off = all.filter((p) => p.split_from && on.has(p.split_from) && !on.has(p.id)).map((p) => `-${p.id}`);
    try {
      await saveEdits({ PLUGINS: ids.length === all.length ? "all" : [...ids, ...off].join(",") || "none" }, setPage);
      await restart();
      await onDone();
    } catch (e) { setError(e.message); }
  }

  return (
    <div className="setup-card">
      <h2>Choose plugins</h2>
      <p>Everything besides the brain and its memory is a plugin. Noggin works on its own with the first group. The second group connects apps and accounts you already use: tick the ones you use, and each gets a step next. You can turn any of them on later in the Plugins tab.</p>
      {[["Ready to use, nothing to connect", all.filter((p) => !connects(p))],
        ["Connect an app or account you already use", all.filter(connects)]].map(([title, group]) => group.length > 0 && (
        <div key={title}>
          <h3>{title}</h3>
          <div className="setup-plugins">
            {group.map((p) => {
              const needs = p.requires.map((r) => byId.get(r)?.name || r);
              return (
                <label key={p.id} className={`setup-plugin ${on.has(p.id) ? "on" : ""}`}>
                  <input type="checkbox" checked={on.has(p.id)} onChange={(e) => toggle(p.id, e.target.checked)} />
                  <span>
                    <b>{p.name}</b>
                    <span className="muted small-text">{p.description}{needs.length ? ` Needs ${needs.join(" and ")}.` : ""}</span>
                  </span>
                </label>
              );
            })}
          </div>
        </div>
      ))}
      <Actions onBack={onBack} onSkip={onSkip} onSave={save} saving={restarting}
        saveLabel={restarting ? <Busy>Restarting…</Busy> : "Save and continue"}
        note={restarting ? "Restarting the backend with your plugins. This takes a few seconds." : "Changing plugins restarts the backend."}
        error={error} />
    </div>
  );
}

function PluginStep({ step, fields, page, setPage, reload, onDone, onSkip, onBack }) {
  const [plugin, setPlugin] = useState(step.plugin);
  const g = plugin.guide;
  const group = page.groups.find((x) => x.id === plugin.id);
  const keys = g?.fields?.length ? g.fields : (group?.fields || []).map((f) => f.key);
  const ed = useEdits();
  const s = useSave(ed, { setPage, onDone });
  const [pick, setPick] = useState(null); // { loading } | { options, error }
  const [copied, setCopied] = useState("");
  const more = (group?.fields.length || 0) - keys.filter((k) => fields.has(k)).length;

  async function refresh() {
    const fresh = await reload();
    const p = fresh?.plugins.find((x) => x.id === plugin.id);
    if (p) setPlugin(p);
  }
  async function saveOnly() {
    await s.save(async () => { await refresh(); });
  }
  async function find() {
    setPick({ loading: true });
    await s.save(async () => {
      try { setPick(await api(`/api/setup/pick/${plugin.id}`)); } catch (e) { setPick({ error: e.message }); }
    });
    setPick((x) => (x?.loading ? null : x));
  }
  function copy(label, value) {
    navigator.clipboard?.writeText(value).then(() => { setCopied(label); setTimeout(() => setCopied(""), 1500); }).catch(() => {});
  }

  return (
    <div className="setup-card">
      <div className="setup-plugin-head">
        <h2>{plugin.name}</h2>
        {plugin.status && <span className={`setup-status ${plugin.status}`}>{STATUS[plugin.status] || plugin.status}</span>}
      </div>
      {plugin.detail && <p className="muted small-text">{plugin.detail}</p>}
      {g?.steps?.length > 0 && (
        <ol className="setup-howto">{g.steps.map((line, i) => <li key={i}><Markdown text={line} /></li>)}</ol>
      )}
      {g && Object.entries(g.copy || {}).map(([label, value]) => (
        <div key={label} className="setup-copy">
          <span className="small-text muted">{label}</span>
          <code>{value}</code>
          <button type="button" className="ghost small" onClick={() => copy(label, value)}>{copied === label ? "Copied" : "Copy"}</button>
          {value.includes("://") && !value.startsWith(window.location.origin) && (
            <p className="setup-warn small-text">
              This doesn't start with the address you're on ({window.location.origin}). If that's how you open Noggin,
              fix PUBLIC_BASE_URL in the first step, or the sign-in will fail with a redirect error.
            </p>
          )}
        </div>
      ))}
      <Fields keys={keys.filter((k) => !(g?.pick && k === g.pick.field && pick?.options))} fields={fields} ed={ed} />
      {g?.pick && (
        <div className="setup-pick">
          <button type="button" className="ghost small" onClick={find} disabled={pick?.loading}>
            {pick?.loading ? <Busy>Looking…</Busy> : `Find ${g.pick.label.toLowerCase().startsWith("databases") ? "databases" : "items"}`}
          </button>
          {pick?.error && <p className="error small-text">{pick.error}</p>}
          {pick?.options && <PickList pick={g.pick} options={pick.options} field={fields.get(g.pick.field)} ed={ed} />}
        </div>
      )}
      {plugin.action && (
        <p><ActionLink className="button-link" action={plugin.action} /> <span className="muted small-text">Save first. You come back here afterwards.</span></p>
      )}
      {more > 0 && <p className="muted small-text">{more} more {plugin.name} {more === 1 ? "setting is" : "settings are"} in the Settings tab.</p>}
      <div className="setup-test">
        <button type="button" className="ghost small" onClick={saveOnly} disabled={s.saving}>Save and check</button>
      </div>
      <Actions onBack={onBack} onSkip={onSkip} onSave={() => s.save()} saving={s.saving} error={s.error}
        skipLabel={g?.optional ? "Skip" : "Skip for now"} />
    </div>
  );
}

// Plugins with nothing to connect, on one page: what each does and its few settings.
function ExtrasStep({ step, fields, setPage, onDone, onSkip, onBack }) {
  const ed = useEdits();
  const s = useSave(ed, { setPage, onDone });
  return (
    <div className="setup-card">
      <h2>Extras</h2>
      <p>These already work: there's nothing to connect. Change their settings or leave them as they are.</p>
      {step.plugins.map((p) => (
        <div key={p.id} className="setup-extra">
          <h3>{p.name}</h3>
          {(p.guide?.steps || []).map((line, i) => <Markdown key={i} text={line} />)}
          <Fields keys={p.guide?.fields || []} fields={fields} ed={ed} />
        </div>
      ))}
      <Actions onBack={onBack} onSkip={onSkip} onSave={() => s.save()} saving={s.saving} error={s.error} skipLabel="Skip" />
    </div>
  );
}

// Tick items found in the plugin's service; saved as Name=value pairs in the setting.
function PickList({ pick, options, field, ed }) {
  const current = useMemo(() => {
    const raw = ed.edits[pick.field] ?? field?.value ?? "";
    return new Map(raw.split(",").map((p) => p.split("=")).filter((p) => p.length === 2).map(([n, v]) => [v.trim().replace(/-/g, ""), n.trim()]));
  }, []);
  const [rows, setRows] = useState(() => options.map((o) => ({ ...o, on: current.has(o.value), label: current.get(o.value) || o.name })));
  useEffect(() => {
    const kept = rows.filter((r) => r.on);
    // Ones already in the setting that weren't found (not shared any more?) stay.
    const missing = [...current].filter(([v]) => !options.some((o) => o.value === v)).map(([v, n]) => `${n}=${v}`);
    ed.set(pick.field, [...kept.map((r) => `${r.label.replace(/[=,]/g, " ").trim()}=${r.value}`), ...missing].join(","));
  }, [rows]);
  if (!options.length) return <p className="muted small-text">Nothing found yet. Share it with the integration, then look again.</p>;
  const update = (i, patch) => setRows((rs) => rs.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  return (
    <div className="setup-pick-list">
      <p className="muted small-text">{pick.label}. Tick the ones to use; the name is how you'll refer to it.</p>
      {rows.map((r, i) => (
        <div key={r.value} className={`setup-pick-row ${r.on ? "on" : ""}`}>
          <input type="checkbox" checked={r.on} onChange={(e) => update(i, { on: e.target.checked })} aria-label={`Use ${r.name}`} />
          <input type="text" value={r.label} onChange={(e) => update(i, { label: e.target.value })} disabled={!r.on} aria-label="Name" />
        </div>
      ))}
    </div>
  );
}

function SpacesStep({ fields, setPage, onDone, onSkip, onBack, restart, restarting }) {
  const ed = useEdits();
  const s = useSave(ed, { setPage, onDone });
  return (
    <div className="setup-card">
      <h2>Spaces</h2>
      <p>
        A space is a separate copy of everything (sources, memory, chats) in this one install, such as Work beside
        Personal. The dashboard and the brain chat get a dropdown to switch, and each space has its own plugin
        settings in the Settings tab. Most people start with one and add more later.
      </p>
      <Fields keys={["SPACE_NAME", "SPACES"]} fields={fields} ed={ed} />
      <Actions onBack={onBack} onSkip={onSkip} saving={s.saving || restarting} error={s.error}
        saveLabel={Object.keys(ed.edits).length ? "Save and restart" : "Continue"}
        note={restarting ? <Busy>Restarting the backend…</Busy> : null}
        onSave={() => s.save(async (p) => { if (p.restart_needed?.length) await restart(); await onDone(); })} />
    </div>
  );
}

function RemoteStep({ onDone, onSkip, onBack }) {
  const here = window.location.origin;
  return (
    <div className="setup-card">
      <h2>Phone and remote access</h2>
      <p>On this computer the dashboard is at <code>{here}</code>. To open it from your phone, at home or away, without opening ports to the internet:</p>
      <ul className="setup-list">
        <li><b>Tailscale</b> (recommended): install it on this computer and your phone, then the dashboard is at <code>https://&lt;computer&gt;.&lt;tailnet&gt;.ts.net</code>. Steps in <code>docs/remote-access.md</code>.</li>
        <li><b>Cloudflare Tunnel</b>: for a browser that can't run Tailscale, such as a work computer. Needs a domain on Cloudflare. Steps in <code>docs/cloudflare-tunnel.md</code>.</li>
      </ul>
      <p className="small-text">Both are set up outside the dashboard. On each new device the dashboard asks for your password once. If you then sign in to Google from that address, change PUBLIC_BASE_URL in the first step to match.</p>
      <Actions onBack={onBack} onSkip={onSkip} onSave={onDone} saveLabel="Continue" skipLabel="Skip" />
    </div>
  );
}

function FinishStep({ guide, steps, onBack, onFinish, needRestart, restart, restarting }) {
  const todo = steps.filter((s) => s.id !== "finish" && guide.steps[s.id] !== "done");
  return (
    <div className="setup-card">
      <h2>Your Noggin is ready</h2>
      <p>Ask Noggin something, or drop a thought in the capture box. You can change anything later in Settings, and open this guide again from there.</p>
      <ul className="setup-summary">
        {guide.plugins.filter((p) => p.loaded).map((p) => (
          <li key={p.id}><span className={`setup-status ${p.status}`}>{STATUS[p.status] || p.status}</span> {p.name}</li>
        ))}
      </ul>
      {todo.length > 0 && <p className="muted small-text">Skipped or not done yet: {todo.map((s) => s.title).join(", ")}.</p>}
      {needRestart && (
        <p className="small-text">
          Some settings you saved are read when the backend starts.{" "}
          <button type="button" className="link" onClick={restart} disabled={restarting}>{restarting ? <Busy>Restarting…</Busy> : "Restart it now"}</button>
        </p>
      )}
      <Actions onBack={onBack} onSave={onFinish} saveLabel="Open Noggin" />
    </div>
  );
}
