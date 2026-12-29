import { useRef } from "react";

// Swipe left or right on a phone: spread the result on an element. onSwipe(1) is a swipe to the left
// (next), onSwipe(-1) to the right (previous). Up and down still scrolls, and a swipe that starts at the
// screen's edge is left to the phone's own Back gesture.
const EDGE = 24, FAR = 56;

export default function useSwipe(onSwipe) {
  const start = useRef(null);
  return {
    onTouchStart: (e) => {
      const t = e.touches[0];
      const edge = t.clientX < EDGE || t.clientX > window.innerWidth - EDGE;
      start.current = e.touches.length === 1 && !edge ? { x: t.clientX, y: t.clientY } : null;
    },
    onTouchEnd: (e) => {
      const s = start.current;
      start.current = null;
      if (!s) return;
      const dx = e.changedTouches[0].clientX - s.x, dy = e.changedTouches[0].clientY - s.y;
      if (Math.abs(dx) > FAR && Math.abs(dx) > Math.abs(dy) * 2) onSwipe(dx < 0 ? 1 : -1);
    },
    onTouchCancel: () => { start.current = null; },
  };
}
