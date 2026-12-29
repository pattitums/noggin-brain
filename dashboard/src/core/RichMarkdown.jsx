import DOMPurify from "dompurify";
import { marked } from "marked";
import { useMemo } from "react";

// Full Markdown (GitHub style: tables, task lists, code) for notes from Capacities and
// elsewhere. The HTML is sanitised, so a note can't run scripts in the dashboard.
marked.setOptions({ gfm: true, breaks: true });

// Pictures from the web load by themselves, so a planted image link could send what's on the page
// to someone else's server. They show only where `images` is set (notes you keep, such as Capacities);
// elsewhere (text the brain wrote, event invites) an image becomes a link you can choose to open.
DOMPurify.addHook("afterSanitizeAttributes", (node) => {
  if (node.tagName === "A" && node.getAttribute("href")) {
    node.setAttribute("target", "_blank");
    node.setAttribute("rel", "noopener noreferrer");
  }
});

function sanitize(html, images) {
  const clean = DOMPurify.sanitize(html, PURIFY);
  if (images) return clean;
  const t = document.createElement("template");  // inert: nothing in it loads
  t.innerHTML = clean;
  t.content.querySelectorAll("img").forEach((img) => {
    const src = img.getAttribute("src") || "";
    const web = /^https?:/i.test(src);
    const link = document.createElement(web ? "a" : "span");
    const alt = img.getAttribute("alt");
    link.textContent = alt ? `[image: ${alt}]` : "[image]";
    if (web) {
      link.setAttribute("href", src);
      link.setAttribute("target", "_blank");
      link.setAttribute("rel", "noopener noreferrer");
    }
    img.replaceWith(link);
  });
  return t.innerHTML;
}

// YAML frontmatter at the top becomes a small list of properties instead of raw text.
function splitFrontmatter(text) {
  const m = /^---\r?\n([\s\S]*?)\r?\n---\r?\n?/.exec(text || "");
  if (!m) return [[], text || ""];
  const props = m[1].split(/\r?\n/).map((l) => l.match(/^([\w .-]+):\s*(.*)$/)).filter(Boolean)
    .map(([, k, v]) => [k.trim(), v.replace(/^["']|["']$/g, "")]).filter(([, v]) => v !== "");
  return [props, text.slice(m[0].length)];
}

// Links may use app schemes (obsidian://, and others like it) as well as https; script and data URLs are still removed.
const PURIFY = { ALLOWED_URI_REGEXP: /^(?!(?:javascript|vbscript|data):)(?:[a-z][a-z0-9+.-]*:|[^a-z]|[a-z+.-]+(?:[^a-z+.\-:]|$))/i };

export default function RichMarkdown({ text, images = false }) {
  const [props, body] = useMemo(() => splitFrontmatter(text), [text]);
  const html = useMemo(() => sanitize(marked.parse(body), images), [body, images]);
  return (
    <div className="rich-md">
      {props.length > 0 && (
        <dl className="md-props">{props.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      )}
      <div dangerouslySetInnerHTML={{ __html: html }} />
    </div>
  );
}
