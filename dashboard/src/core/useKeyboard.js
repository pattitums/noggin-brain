import { useEffect } from "react";

// Phones: knows when the on-screen keyboard is up, so the page can use the space above it.
// While it is, <html> has the class kb-open, and --vvh and --vvt hold the height and top of the part
// of the page you can still see (styles.css hides the bottom bar and moves sheets and the chat with them).
// Browsers don't report the keyboard itself: iOS and Chrome keep the window's height and shrink only the
// visual viewport, others shrink the window, so this compares with the tallest window seen at this width.
const KEYBOARD_MIN = 150; // px; a browser's own bars sliding away change the height by less than this

const typesInto = (el) => !!el && (el.isContentEditable || el.tagName === "TEXTAREA" || el.tagName === "SELECT"
  || (el.tagName === "INPUT" && !/^(checkbox|radio|button|submit|file|range|color)$/.test(el.type)));

export default function useKeyboard(on) {
  useEffect(() => {
    const vv = window.visualViewport;
    if (!on || !vv) return undefined;
    const root = document.documentElement;
    let width = 0, tallest = 0, open = false;
    const update = () => {
      if (window.innerWidth !== width) { width = window.innerWidth; tallest = 0; } // turned sideways
      tallest = Math.max(tallest, window.innerHeight);
      const zoomed = vv.scale > 1.05;
      const covered = !zoomed && tallest - vv.height > KEYBOARD_MIN;
      // Opens only while you're in a field, but stays until the keyboard is gone: closing on blur would
      // move a button out from under the tap that caused the blur.
      const next = covered && (open || typesInto(document.activeElement));
      if (next) {
        root.style.setProperty("--vvh", `${vv.height}px`);
        root.style.setProperty("--vvt", `${vv.offsetTop}px`);
      }
      if (next === open) return;
      open = next;
      root.classList.toggle("kb-open", open);
      // The sheet just got shorter: bring the field you tapped back into view.
      const el = document.activeElement;
      if (open && el?.closest(".sheet")) requestAnimationFrame(() => el.scrollIntoView({ block: "nearest" }));
    };
    update();
    vv.addEventListener("resize", update);
    vv.addEventListener("scroll", update);
    document.addEventListener("focusin", update);
    return () => {
      vv.removeEventListener("resize", update);
      vv.removeEventListener("scroll", update);
      document.removeEventListener("focusin", update);
      root.classList.remove("kb-open");
    };
  }, [on]);
}
