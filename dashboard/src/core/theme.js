// Light or dark. With no choice saved, the dashboard follows the device. A choice is kept in this
// browser (localStorage kms.theme); picking the look the device already has goes back to following it.
// index.html applies a saved choice before the page draws, so it never flashes the wrong colours.
import { useEffect, useState } from "react";
import useMedia from "./useMedia.js";

const KEY = "kms.theme";
const COLORS = { light: "#f6f5f2", dark: "#161615" }; // --bg in styles.css, for the browser's bar

function saved() {
  try {
    const v = localStorage.getItem(KEY);
    return v === "light" || v === "dark" ? v : null;
  } catch { return null; }
}

function apply(choice) {
  const root = document.documentElement;
  if (choice) root.dataset.theme = choice;
  else delete root.dataset.theme;
  // The theme-color tags follow the device; pin them to the choice while there is one.
  document.querySelectorAll('meta[name="theme-color"]').forEach((m) => {
    if (!m.dataset.media) m.dataset.media = m.getAttribute("media") || "";
    if (choice) { m.removeAttribute("media"); m.setAttribute("content", COLORS[choice]); }
    else {
      m.setAttribute("media", m.dataset.media);
      m.setAttribute("content", m.dataset.media.includes("dark") ? COLORS.dark : COLORS.light);
    }
  });
}

// { theme: "light" | "dark" (what shows now), choice: the saved one or null, toggle() }
export function useTheme() {
  const deviceDark = useMedia("(prefers-color-scheme: dark)");
  const [choice, setChoice] = useState(saved);
  useEffect(() => { apply(choice); }, [choice]);
  useEffect(() => {
    const on = (e) => { if (e.key === KEY) setChoice(saved()); }; // another tab changed it
    window.addEventListener("storage", on);
    return () => window.removeEventListener("storage", on);
  }, []);
  const device = deviceDark ? "dark" : "light";
  const theme = choice || device;
  const toggle = () => {
    const next = theme === "dark" ? "light" : "dark";
    const keep = next === device ? null : next;
    try { keep ? localStorage.setItem(KEY, keep) : localStorage.removeItem(KEY); } catch { /* private mode */ }
    setChoice(keep);
  };
  return { theme, choice, toggle };
}
