// "Send feedback": links that open a GitHub form with the Noggin version and the plugins that are on
// already filled in. Nothing is sent from here; the person reads the form and submits it on GitHub.
// FEEDBACK_URL (in /health) is the repository; empty hides the links.

/* global __KMS_VERSION__ */
function kmsVersion(health) {
  if (health?.version) return health.version;
  return typeof __KMS_VERSION__ === "string" ? __KMS_VERSION__ : "";
}

export function feedbackLinks(health, plugins) {
  const base = (health?.feedback_url || "").replace(/\/+$/, "");
  if (!/^https:\/\//.test(base)) return [];
  const version = kmsVersion(health);
  const ids = (plugins || []).map((p) => p.id).sort().join(", ");
  const url = (path, params) => {
    const u = new URL(`${base}/${path}`);
    Object.entries(params).forEach(([k, v]) => v && u.searchParams.set(k, v));
    return u.toString();
  };
  return [
    { label: "Report a problem", href: url("issues/new", { template: "bug_report.yml", version, plugins: ids }) },
    { label: "Suggest an idea", href: url("issues/new", { template: "feature_request.yml", version }) },
    { label: "Ask a question", href: url("discussions/new", { category: "q-a", version }) },
  ];
}

export default function Feedback({ health, plugins }) {
  const links = feedbackLinks(health, plugins);
  if (!links.length) return null;
  return (
    <div className="feedback">
      <h4>Send feedback</h4>
      <p className="muted small-text">Opens a form on GitHub with your version filled in. It's public, so leave out anything personal.</p>
      <div className="feedback-links">
        {links.map((l) => (
          <a key={l.label} href={l.href} target="_blank" rel="noopener noreferrer">{l.label}</a>
        ))}
      </div>
    </div>
  );
}
