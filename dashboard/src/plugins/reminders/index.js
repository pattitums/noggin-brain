import Panel from "./Panel.jsx";

// Matches the backend plugin with id "reminders" (backend/app/plugins/reminders).
export default {
  id: "reminders", label: "Bills due", order: 4, group: "Money", Panel,
  icon: "M6 9a6 6 0 1 1 12 0c0 6 2.5 7.5 2.5 7.5h-17S6 15 6 9zM10 20a2 2 0 0 0 4 0",
  examples: ["Which bills are still unpaid this month?"],
};
