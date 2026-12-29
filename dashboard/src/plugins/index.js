// Every folder in src/plugins with an index.js is a dashboard plugin:
//   export default {
//     id, label, order, Panel,   // required: id matches the backend plugin; lower order = further left
//     Bar,                       // optional: shown above every tab (the capture box)
//     icon,                      // optional: SVG path (24x24 grid) for the sidebar and the phone's bottom bar
//     examples,                  // optional: example questions for the brain's empty chat
//     kinds,                     // optional: { <kind>: { label, icon, color } } for items of several kinds,
//                                //   shown as badges by core/Kind.jsx (notes: noggin, obsidian)
//   }
// Its tab shows only when the backend has it enabled. Nothing outside the folder names
// a plugin, so deleting the folder removes it from the dashboard.
//
// Plugins from other people live in extra-plugins/<id>/ at the repo root, with their tab in
// extra-plugins/<id>/dashboard/index.js. They import the app's helpers as "@kms/core/api.js".
// A built-in plugin wins over an extra one with the same id.
const builtIn = import.meta.glob("./*/index.js", { eager: true });
const extra = import.meta.glob("../../../extra-plugins/*/dashboard/index.js", { eager: true });

const ids = new Set(Object.values(builtIn).map((m) => m.default.id));
const all = [...Object.values(builtIn), ...Object.values(extra).filter((m) => !ids.has(m.default?.id))];

export const PLUGINS = all.map((m) => m.default).sort((a, b) => (a.order ?? 99) - (b.order ?? 99));
