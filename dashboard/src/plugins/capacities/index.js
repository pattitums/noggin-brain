import Panel from "./Panel.jsx";

// Matches the backend plugin with id "capacities" (backend/app/plugins/capacities).
export default {
  id: "capacities", label: "Capacities", order: 6, group: "Sources", Panel,
  icon: "M4 6l8-3 8 3-8 3-8-3zM4 12l8 3 8-3M4 18l8 3 8-3",
  examples: ["Find my Capacities notes about the launch and summarise them"],
  // The badge on Capacities objects wherever they show up (Notes tab, [[ picker, Today).
  kinds: { capacities: { label: "Capacities", color: "#0d9488", icon: "M4 6l8-3 8 3-8 3-8-3zM4 12l8 3 8-3M4 18l8 3 8-3" } },
};
