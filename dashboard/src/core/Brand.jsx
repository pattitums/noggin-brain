// Noggin's name and mark: a head in profile with a spark of an idea inside.
// The same drawing is public/icon.svg (the favicon and home-screen icon).
import { useTheme } from "./theme.js";
import Icon from "./Icon.jsx";

const HEAD = "M9 21v-3.3C6.3 16.5 4.6 13.9 4.6 10.8 4.6 6.5 8.1 3 12.5 3c4 0 7.1 2.9 7.4 6.6l1.4 2.7c.2.4-.1.9-.5.9h-.9v2.4c0 1-.8 1.8-1.8 1.8H16V21";
const SPARK = "M12 6.6l.95 2.45 2.45.95-2.45.95L12 13.4l-.95-2.45-2.45-.95 2.45-.95z";

export function Mark({ size = 26 }) {
  return (
    <svg className="noggin-mark" viewBox="0 0 24 24" width={size} height={size} aria-hidden="true">
      <rect width="24" height="24" rx="6" fill="var(--accent)" />
      <g transform="translate(1.2 1.4) scale(.9)">
        <path d={HEAD} fill="none" stroke="var(--accent-text)" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" />
        <path d={SPARK} fill="var(--accent-text)" />
      </g>
    </svg>
  );
}

// The logo: mark plus name. `tag` adds the small line under the name (the setup guide).
export function Wordmark({ tag, size }) {
  return (
    <h1 className="wordmark" title="Noggin, your second brain">
      <Mark size={size} />
      <span className="wordmark-text">
        <span className="wordmark-name">Noggin</span>
        {tag && <span className="wordmark-tag">{tag}</span>}
      </span>
    </h1>
  );
}

const SUN = "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2.5v2M12 19.5v2M4.6 4.6l1.4 1.4M18 18l1.4 1.4M2.5 12h2M19.5 12h2M4.6 19.4L6 18M18 6l1.4-1.4";
const MOON = "M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z";

// The light/dark switch at the top of the dashboard.
export function ThemeToggle({ className = "" }) {
  const { theme, toggle } = useTheme();
  const next = theme === "dark" ? "light" : "dark";
  return (
    <button type="button" className={`ghost icon-only theme-toggle ${className}`} onClick={toggle}
      title={`Switch to ${next} mode`} aria-label={`Switch to ${next} mode`}>
      <Icon name={`theme-${next}`} path={next === "dark" ? MOON : SUN} size={19} />
    </button>
  );
}
