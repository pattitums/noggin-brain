import Panel from "./Panel.jsx";

// Matches the backend plugin with id "skills" (backend/app/plugins/skills).
export default {
  id: "skills", label: "Skills", order: 9, group: "Brain", Panel,
  icon: "M4 5a2 2 0 012-2h12v16H6a2 2 0 00-2 2V5zm0 16a2 2 0 012-2h12v2H6M9 8h6M9 12h4",
  examples: ["Do my weekly review", "Save what we just did as my month-end check"],
};
