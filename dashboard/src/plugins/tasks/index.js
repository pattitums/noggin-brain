import Panel from "./Panel.jsx";

// Matches the backend plugin with id "tasks" (backend/app/plugins/tasks).
export default {
  id: "tasks", label: "Tasks", order: 3.5, group: "Daily", Panel,
  icon: "M9 11l3 3 8-8M20 12v7a1 1 0 01-1 1H5a1 1 0 01-1-1V5a1 1 0 011-1h11",
  examples: ["What's on my list today?", "Remind me to call the dentist tomorrow at 10am",
    "Add milk, eggs and coffee to my to-buy list", "Who am I waiting to hear from?",
    "Which p1 tasks have a deadline this week?"],
};
