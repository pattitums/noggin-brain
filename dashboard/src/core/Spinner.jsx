// A small spinning ring for anything that is loading or running. It takes the colour of the text
// around it, so it works on a main button, a grey button and in light or dark.
export default function Spinner({ size }) {
  return <span className="spinner current" aria-hidden="true" style={size ? { width: size, height: size } : undefined} />;
}

// A button's label while it works: the spinner, then the words ("Saving…").
export function Busy({ children }) {
  return <span className="busy"><Spinner />{children}</span>;
}

// "Loading…" in place of a list or a tab that is still on its way. Screen readers hear it once.
export function Loading({ text = "Loading…", small }) {
  return <p className={`loading muted ${small ? "small-text" : ""}`} role="status"><Spinner />{text}</p>;
}
