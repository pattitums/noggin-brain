import Panel from "./Panel.jsx";

// Matches the backend plugin with id "money" (backend/app/plugins/money).
export default {
  id: "money", label: "Money", order: 3, group: "Money", Panel,
  icon: "M3 7h15a3 3 0 0 1 3 3v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7zm0 0 2-3h11v3M16 13.5h2",
  examples: ["How much did I spend on food this month vs last month?", "Log 350 for lunch, paid by card"],
};
