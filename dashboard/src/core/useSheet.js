import { useEffect, useRef, useState } from "react";

// Shared behaviour for bottom sheets and dialogs:
// - Back (the phone's back gesture or button) closes the sheet instead of leaving the page.
// - Esc closes it.
// - Dragging it down by more than ~90px closes it; less springs back.
// - The page behind can't scroll, and Chrome's pull-to-refresh is off while it's open
//   (html.sheet-open in styles.css), so a swipe down doesn't reload the page.
// - With a sheet open over another (an edit pop-up over a list), Esc and Back close the top one only.
// Spread `sheetProps` on the sheet element.

let open = 0; // sheets open now; the page is locked while any is
const stack = []; // open sheets, newest last: only the top one answers Esc and Back (a pop-up over a sheet)
let backing = null; // a history.back() a closing sheet started, still in flight

function stepBack() {
  const url = window.location.href; // keep a tab picked inside the sheet
  backing = new Promise((resolve) => {
    const done = () => {
      window.removeEventListener("popstate", done);
      window.history.replaceState(window.history.state, "", url);
      backing = null;
      resolve();
    };
    window.addEventListener("popstate", done);
    window.history.back();
  });
}

export default function useSheet(onClose) {
  const close = useRef(onClose);
  close.current = onClose;
  const [drag, setDrag] = useState(0);
  const start = useRef(null);

  useEffect(() => {
    let live = true, pushed = false, popped = false;
    const me = {};
    stack.push(me);
    const top = () => stack[stack.length - 1] === me;
    const pop = () => {
      // A Back that a closing sheet above started itself, or one meant for the sheet above, isn't ours.
      if (backing || !top()) return;
      popped = true; close.current();
    };
    (backing || Promise.resolve()).then(() => {
      if (!live) return;
      window.history.pushState({ ...(window.history.state || {}), kmsSheet: true }, "");
      pushed = true;
      window.addEventListener("popstate", pop);
    });
    const key = (e) => e.key === "Escape" && top() && close.current();
    document.addEventListener("keydown", key);
    const root = document.documentElement;
    open += 1;
    root.classList.add("sheet-open");
    return () => {
      live = false;
      stack.splice(stack.indexOf(me), 1);
      window.removeEventListener("popstate", pop);
      document.removeEventListener("keydown", key);
      open -= 1;
      if (!open) root.classList.remove("sheet-open");
      if (pushed && !popped) stepBack();
    };
  }, []);

  const sheetProps = {
    onTouchStart: (e) => {
      const sheet = e.currentTarget;
      // Only a drag that starts with the sheet scrolled to the top moves it; otherwise it scrolls.
      start.current = sheet.scrollTop <= 0 ? e.touches[0].clientY : null;
    },
    onTouchMove: (e) => {
      if (start.current == null) return;
      const dy = e.touches[0].clientY - start.current;
      if (dy > 0 && e.currentTarget.scrollTop <= 0) setDrag(dy);
      else if (drag) setDrag(0);
    },
    onTouchEnd: () => {
      if (start.current == null) return;
      start.current = null;
      if (drag > 90) close.current();
      setDrag(0);
    },
    style: drag ? { transform: `translateY(${drag}px)`, transition: "none" } : undefined,
  };
  return { sheetProps, dragging: drag > 0 };
}
