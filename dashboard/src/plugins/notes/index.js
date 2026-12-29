import Panel from "./Panel.jsx";

// Matches the backend plugin with id "notes" (backend/app/plugins/notes).
export default {
  id: "notes", label: "Notes", order: 6.5, group: "Daily", Panel,
  icon: "M6 3h9l4 4v14H6zM9 12h7M9 16h7M9 8h3",
  examples: ["Search my notes for meeting ideas"],
  // Notes folders are one of two kinds (backend: vault.KINDS), shown as badges on every note.
  kinds: {
    noggin: { label: "Noggin", color: "var(--accent)",
      icon: "M9 21v-3.3C6.3 16.5 4.6 13.9 4.6 10.8 4.6 6.5 8.1 3 12.5 3c4 0 7.1 2.9 7.4 6.6l1.4 2.7c.2.4-.1.9-.5.9h-.9v2.4c0 1-.8 1.8-1.8 1.8H16V21" },
    obsidian: { label: "Obsidian", color: "#8b5cf6", icon: "M12 2.5l6 4.5 1 7-7 7.5-7-7.5 1-7zM12 2.5v19M6 7l6 3.5L18 7" },
  },
};
