import Panel from "./Panel.jsx";

// Matches the backend plugin with id "brief" (backend/app/plugins/brief).
export default {
  id: "brief", label: "Today", order: 1, group: "Daily", Panel,
  icon: "M12 3v2M12 19v2M4.2 4.2l1.4 1.4M18.4 18.4l1.4 1.4M3 12h2M19 12h2M4.2 19.8l1.4-1.4M18.4 5.6l1.4-1.4M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z",
  examples: ["What's on today?"],
};
