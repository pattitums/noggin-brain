import { useEffect, useState } from "react";

// True while the page is being read downwards or a field on it is in use, so a floating button can step
// out of the way (it would sit on a form's Add button).
// Scrolling back up a little, reaching either end of the page, or a new `key` (another tab) brings it back.
export default function useScrollAway(key) {
  const [away, setAway] = useState(false);
  useEffect(() => {
    setAway(false);
    let last = window.scrollY;
    const on = () => {
      const y = window.scrollY;
      const end = document.documentElement.scrollHeight - window.innerHeight;
      if (inField()) setAway(true);
      else if (y < 24 || y > end - 24) setAway(false);
      else if (Math.abs(y - last) < 8) return; // a finger resting on the page
      else setAway(y > last);
      last = y;
    };
    const inField = () => !!document.activeElement?.closest?.("main form");
    const focus = () => { if (inField()) setAway(true); };
    window.addEventListener("scroll", on, { passive: true });
    document.addEventListener("focusin", focus);
    return () => { window.removeEventListener("scroll", on); document.removeEventListener("focusin", focus); };
  }, [key]);
  return away;
}
