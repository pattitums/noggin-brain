import { useState } from "react";
import { openSignIn, spaceUrl } from "./api.js";

// A plugin's action link (such as "Sign in with Google"). Sign-in links get a one-time ticket
// on click, so they work only from a signed-in dashboard (see openSignIn in api.js).
export default function ActionLink({ action, className }) {
  const [error, setError] = useState("");
  const click = (e) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
    e.preventDefault();
    setError("");
    openSignIn(action.url).catch((err) => setError(err.message));
  };
  return (
    <>
      <a className={className} href={spaceUrl(action.url)} onClick={click}>{action.label}</a>
      {error && <span className="error small-text"> {error}</span>}
    </>
  );
}
