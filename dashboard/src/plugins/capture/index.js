import Bar from "./Bar.jsx";
import Panel from "./Panel.jsx";

// Matches the backend plugin with id "capture" (backend/app/plugins/capture).
// Bar is shown above the dashboard on every tab; Panel is the history tab.
export default {
  id: "capture", label: "Captures", order: 7, group: "Sources", Panel, Bar,
  icon: "M4 13h4l2 3h4l2-3h4M4 13l2-8h12l2 8v6H4z",
};
