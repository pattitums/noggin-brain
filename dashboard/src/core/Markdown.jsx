// Minimal Markdown for briefs and notes: headings, bullets, **bold**, [links](https://…)
// and Obsidian [[wikilinks]] when onLink is given. No HTML injection.
const SAFE_URL = /^(?!\s*(?:javascript|vbscript|data):)[a-z][a-z0-9+.-]*:/i;

function inline(text, onLink) {
  return text.split(/(\*\*[^*]+\*\*|!?\[\[[^\]]+\]\]|\[(?:\\.|[^\]\\])+\]\([^)\s]+\))/g).map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**")) return <strong key={i}>{part.slice(2, -2)}</strong>;
    const md = part.match(/^\[((?:\\.|[^\]\\])+)\]\(([^)\s]+)\)$/);
    if (md) {
      const label = md[1].replace(/\\(.)/g, "$1");
      return SAFE_URL.test(md[2])
        ? <a key={i} href={md[2]} className="ext-link" target="_blank" rel="noopener noreferrer">{label}</a>
        : <span key={i}>{label}</span>;
    }
    const wl = part.match(/^!?\[\[([^\]|#^]+)(?:[#^][^\]|]*)?(?:\|([^\]]*))?\]\]$/);
    if (wl) {
      const label = wl[2] || wl[1];
      return onLink ? <a key={i} href="#" className="wikilink" onClick={(e) => { e.preventDefault(); onLink(wl[1].trim()); }}>{label}</a>
        : <span key={i} className="wikilink">{label}</span>;
    }
    return part;
  });
}

export default function Markdown({ text, onLink }) {
  const blocks = [];
  let list = null;
  (text || "").split("\n").forEach((line, i) => {
    const bullet = line.match(/^\s*[-*]\s+(.*)/);
    if (bullet) {
      list = list || [];
      list.push(<li key={i}>{inline(bullet[1], onLink)}</li>);
      return;
    }
    if (list) { blocks.push(<ul key={`ul${i}`}>{list}</ul>); list = null; }
    const h = line.match(/^(#{1,3})\s+(.*)/);
    if (h) blocks.push(<h4 key={i}>{inline(h[2], onLink)}</h4>);
    else if (line.trim()) blocks.push(<p key={i}>{inline(line, onLink)}</p>);
  });
  if (list) blocks.push(<ul key="ul-end">{list}</ul>);
  return <div className="md">{blocks}</div>;
}
