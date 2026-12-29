import { useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import ActionLink from "./ActionLink.jsx";

// How things stand, in one line. Only something broken (a sign-in that ran out, an error) is a
// warning: apps you haven't connected are optional, so they're counted without the warning dot.
// The full list opens on click.
export function summary(health, plugins, offline, needsToken = false) {
  if (offline) return { level: "warn", text: "Offline" };
  if (!health) return { level: "error", text: "Backend not reachable" };
  if (needsToken) return { level: "warn", text: "Sign in" };
  const unset = plugins.filter((p) => p.status === "needs_setup").length;
  const broken = plugins.filter((p) => p.status !== "ready" && p.status !== "needs_setup").length;
  if (broken) return { level: "warn", text: `${broken} need${broken > 1 ? "" : "s"} attention` };
  return { level: "ok", text: unset ? `${unset} not connected` : "All connected" };
}

// "builtin:intfloat/multilingual-e5-small" -> "Built in"; another model shows its short name.
const embedName = (m) => (String(m).startsWith("builtin:") ? "Built in" : String(m).split("/").pop());
// A plugin's setup detail in plain words: "Set CAPACITIES_TOKEN" means nothing to most people, so
// details that name settings say "Set up" (the full text is on hover) and open the setup guide.
const namesSetting = (d) => /\b[A-Z][A-Z0-9]+_[A-Z0-9_]+\b/.test(String(d || ""));
const openGuide = (id) => window.dispatchEvent(new CustomEvent("kms:setup", { detail: `plugin:${id}` }));
const jobName = (t) => { const n = String(t).replace(/_/g, " "); return n[0].toUpperCase() + n.slice(1); };
const when = (iso) => {
  const d = new Date(iso);
  return d.toDateString() === new Date().toDateString()
    ? d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
    : d.toLocaleDateString([], { month: "short", day: "numeric" });
};

// Every model the brain uses (GET /api/brain/models): the ladder, the model each job tries first and
// which one last answered it, and the embedding model for search by meaning.
function BrainModels({ fallback }) {
  const [m, setM] = useState(null);
  useEffect(() => { api("/api/brain/models").then(setM).catch(() => setM(null)); }, []);
  if (!m) return <li><i className="dot ok" /><b>Brain</b><span className="muted">{fallback}</span></li>;
  const last = m.last_answer;
  return (
    <>
      <li><i className="dot ok" /><b>Brain</b><span className="muted">{m.ladder.map((r) => r.label).join(" → ")}</span></li>
      <li className="status-models">
        <dl>
          {m.tasks.map((t) => (
            <div key={t.task}>
              <dt>{jobName(t.task)}</dt>
              <dd title="The model this job tries first, and the one that answered it last time">{t.models[0]}
                {t.last && t.last.label !== t.models[0] && <span className="muted"> · last answered by {t.last.label}</span>}</dd>
            </div>
          ))}
          <div><dt>Search by meaning</dt><dd title={m.embed?.model}>{m.embed ? embedName(m.embed.model) : <span className="muted">off (matches words)</span>}</dd></div>
          {last && <div><dt>Last answer</dt><dd>{last.label} <span className="muted">({jobName(last.task)}, {when(last.at)})</span></dd></div>}
        </dl>
      </li>
    </>
  );
}

// Every plugin's status, problems first, with the action that fixes it (for example "Connect").
export function StatusList({ health, plugins }) {
  if (!health) return <p className="muted small-text">The backend can't be reached. Check that it's running.</p>;
  const sorted = [...plugins].sort((a, b) => (a.status === "ready") - (b.status === "ready"));
  return (
    <ul className="status-list">
      <BrainModels fallback={health.brain.model} />
      {sorted.map((p) => (
        <li key={p.id}>
          <i className={`dot ${p.status === "ready" ? "ok" : "warn"}`} />
          <b>{p.name}</b>
          <span className={p.status === "ready" ? "muted" : "warn-text"}>
            {p.action ? <ActionLink action={p.action} /> : p.status === "ready" ? "ready"
              : namesSetting(p.detail) || !p.detail
                ? <button type="button" className="link warn-text" title={p.detail || undefined} onClick={() => openGuide(p.id)}>Set up</button>
                : p.detail}
          </span>
        </li>
      ))}
    </ul>
  );
}

// The sidebar's status line: "Sign in" when the API token is missing or refused. `extra` (the API
// token box) and `links` (Send feedback) show inside the popover.
export default function StatusButton({ health, plugins, offline, needsToken, extra, links, footer }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    const close = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    document.addEventListener("click", close);
    return () => document.removeEventListener("click", close);
  }, []);
  const s = summary(health, plugins, offline, needsToken);
  return (
    <div className="status-btn" ref={ref}>
      <button type="button" className={`side-item status-${s.level}`} onClick={() => setOpen(!open)} aria-expanded={open} title={s.text}>
        <span className="side-icon"><i className={`dot ${s.level}`} /></span><span className="side-label">{s.text}</span>
      </button>
      {open && (
        <div className="status-pop" role="dialog" aria-label="Status">
          <StatusList health={health} plugins={plugins} />
          {extra}
          {links}
          {footer && <p className="muted small-text build">{footer}</p>}
        </div>
      )}
    </div>
  );
}
