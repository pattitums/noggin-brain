import Panel from "./Panel.jsx";

// Matches the backend plugin with id "routines" (backend/app/plugins/routines).
export default {
  id: "routines", label: "Routines", order: 8, group: "Brain", Panel,
  icon: "M12 8v4l3 2M21 12a9 9 0 11-3-6.7M21 4v5h-5",
  examples: ["Every Friday at 5pm, sum up my spending this month", "Each weekday at 8am, list my overdue tasks"],
};
