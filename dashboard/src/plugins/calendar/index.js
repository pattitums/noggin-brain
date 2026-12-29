import Panel from "./Panel.jsx";

// Matches the backend plugin with id "calendar" (backend/app/plugins/calendar).
export default {
  id: "calendar", label: "Calendar", order: 2, group: "Daily", Panel,
  // The tab has its own + for new events, so the phone's round capture button stays off here.
  icon: "M7 3v3M17 3v3M4 8h16M5 5h14a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z",
  examples: ["What's on my calendar this week, and is anything clashing?"],
};
