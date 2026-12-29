import Icon from "./Icon.jsx";
import { PLUGINS } from "../plugins/index.js";

// Where an item comes from, as a small coloured badge: "Noggin", "Obsidian", "Capacities".
// Plugins describe their kinds in index.js as `kinds: { <kind>: { label, icon, color } }`, so a
// plugin that shows another plugin's items (the Notes tab shows Capacities objects) finds its
// look here. A kind no loaded plugin describes falls back to a plain badge with `label`.
export function kindOf(kind) {
  for (const p of PLUGINS) if (p.kinds?.[kind]) return p.kinds[kind];
  return null;
}

export default function Kind({ kind, label, iconOnly = false }) {
  const k = kindOf(kind);
  const text = k?.label || label || kind;
  if (!text) return null;
  return (
    <span className={`kind${iconOnly ? " icon-only" : ""}`} style={k?.color ? { "--kind": k.color } : undefined}
      title={iconOnly ? text : undefined}>
      {k?.icon && <Icon name={kind} path={k.icon} size={12} />}
      {!iconOnly && text}
      {iconOnly && <span className="sr-only">{text}</span>}
    </span>
  );
}
