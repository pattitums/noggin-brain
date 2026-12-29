import { useLayoutEffect, useRef, useState } from "react";
import { addDays, dayKey, sameDay, timeLabel } from "./dates.js";

const MAX_PILLS = 3; // when the grid isn't stretched to fill the window
const PILL_H = 22; // px per event line, gap included
const MAX_DOTS = 4;

// A month grid. Wide screens show event titles in each day; phones show coloured dots.
// With fit, the weeks share the grid's height and each day shows as many titles as fit.
export default function MonthView({ start, anchor, selected, byDay, onSelect, onOpen, onAdd, onMore, fit = false }) {
  const grid = useRef(null);
  const [cellH, setCellH] = useState(0);
  useLayoutEffect(() => {
    if (!fit || !grid.current) return undefined;
    const measure = () => setCellH(grid.current?.querySelector(".month-cell")?.clientHeight || 0);
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(grid.current);
    return () => ro.disconnect();
  }, [fit]);
  const today = new Date();
  // Only the weeks that hold days of this month (4 to 6 of them).
  const last = new Date(anchor.getFullYear(), anchor.getMonth() + 1, 0);
  const weeks = Math.ceil((Math.round((last - start) / 86400000) + 1) / 7);
  const days = Array.from({ length: weeks * 7 }, (_, i) => addDays(start, i));
  const names = days.slice(0, 7).map((d) => d.toLocaleDateString(undefined, { weekday: "short" }));
  // Room for titles under the day number (about 30px with the padding); the last line becomes "+n more" when needed.
  const room = fit && cellH ? Math.max(1, Math.floor((cellH - 30) / PILL_H)) : MAX_PILLS;

  return (
    <div ref={grid} className={`month ${fit ? "fit" : ""}`} style={fit ? { gridTemplateRows: `auto repeat(${weeks}, minmax(0, 1fr))` } : undefined}>
      {names.map((n) => <div key={n} className="month-dow">{n}</div>)}
      {days.map((d) => {
        const evs = byDay.get(dayKey(d)) || [];
        const max = evs.length > room ? Math.max(0, room - 1) : room;
        const cls = ["month-cell", d.getMonth() !== anchor.getMonth() && "out", sameDay(d, today) && "today",
          selected && sameDay(d, selected) && "selected"].filter(Boolean).join(" ");
        return (
          // A click anywhere in the cell picks the day; for the keyboard and screen readers the day
          // number is the button, so the event buttons aren't nested inside another button.
          <div key={dayKey(d)} className={cls} onClick={() => onSelect(d)} onDoubleClick={() => onAdd(d)}>
            <button type="button" className="month-num" aria-pressed={!!selected && sameDay(d, selected)}
              aria-label={`${d.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" })}, ${evs.length} event${evs.length === 1 ? "" : "s"}`}
              onClick={(e) => { e.stopPropagation(); onSelect(d); }}>{d.getDate()}</button>
            <div className="month-pills">
              {evs.slice(0, max).map((ev) => (
                <button key={ev.uid} type="button" className={`pill-ev ${ev.allDay ? "all-day" : ""}`}
                  style={{ "--c": ev.color || "var(--accent)" }} title={ev.title}
                  onClick={(e) => { e.stopPropagation(); onOpen(ev); }}>
                  {!ev.allDay && sameDay(ev.s, d) && <span className="pill-time">{timeLabel(ev.s).replace(/:00(?=\D|$)/, "")}</span>}{ev.title}
                </button>
              ))}
              {evs.length > max && (onMore
                ? <button type="button" className="more-ev more-btn" onClick={(e) => { e.stopPropagation(); onMore(d); }}>+{evs.length - max} more</button>
                : <span className="more-ev">+{evs.length - max} more</span>)}
            </div>
            <div className="month-dots" aria-hidden="true">
              {evs.slice(0, MAX_DOTS).map((ev) => <i key={ev.uid} style={{ background: ev.color || "var(--accent)" }} />)}
              {evs.length > MAX_DOTS && <b>+</b>}
            </div>
          </div>
        );
      })}
    </div>
  );
}
