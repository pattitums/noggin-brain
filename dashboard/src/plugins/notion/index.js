import Panel from "./Panel.jsx";

// Matches the backend plugin with id "notion" (backend/app/plugins/notion).
export default {
  id: "notion", label: "Notion", order: 5, group: "Sources", Panel,
  icon: "M5 4h10l4 4v12H5zM14 4v5h5M8 13h8M8 17h5",
  examples: ["What's in my Notion databases?"],
};
