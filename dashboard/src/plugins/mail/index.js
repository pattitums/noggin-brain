import Panel from "./Panel.jsx";

// Matches the backend plugin with id "mail" (backend/app/plugins/mail).
export default {
  id: "mail", label: "Bank emails", order: 4.5, group: "Money", Panel,
  icon: "M3 6h18v12H3zM3 7l9 6 9-6",
  examples: ["Which payments came in from my bank emails this week?"],
};
