import { useEffect, useRef, useState } from "react";
import { DAY, dayKey, sameDay, startOfDay, timeLabel } from "./dates.js";

const MIN_HEIGHT = 20;

// Day or week view: an all-day row, then hours down the side and one column per day.
// Tapping an empty spot starts a new event at that half hour.
// maxAllDay caps the all-day row per day (the rest show as "+n", which opens that day); compact narrows it for phones.
export default function TimeGrid({ days, byDay, onOpen, onAdd, onPickDay, maxAllDay = Infinity, compact = false, hour: HOUR = 48 }) {
  const scroller = useRef(null);
  const [now, setNow] = useState(new Date());
  useEffect(() => { const t = setInterval(() => setNow(new Date()), 60000); return () => clearInterval(t); }, []);

  // Open at 7 AM, or an hour before now when today is shown.
  const first = dayKey(days[0]);
  useEffect(() => {
    const showsToday = days.some((d) => sameDay(d, new Date()));
    const h = showsToday ? Math.max(0, new Date().getHours() - 1) : 7;
    if (scroller.current) scroller.current.scrollTop = Math.max(0, h * HOUR - 10);
  }, [first, days.length]);

  const cols = { gridTemplateColumns: `${compact ? "2.4em" : "3.2em"} repeat(${days.length}, minmax(0, 1fr))` };

  function slot(e, d) {
    if (e.target !== e.currentTarget) return; // a tap on an event opens it instead
    const y = e.clientY - e.currentTarget.getBoundingClientRect().top;
    const half = Math.max(0, Math.min(47, Math.floor(y / (HOUR / 2))));
    const s = new Date(d.getFullYear(), d.getMonth(), d.getDate(), Math.floor(half / 2), (half % 2) * 30);
    onAdd(s);
  }

  return (
    <div className={`tg ${days.length === 1 ? "one" : ""} ${compact ? "compact" : ""}`}>
      <div className="tg-head" style={cols}>
        <span />
        {days.map((d) => (
          <button key={dayKey(d)} type="button" className={`tg-day ${sameDay(d, now) ? "today" : ""}`}
            onClick={() => onPickDay?.(d)} disabled={!onPickDay}>
            <span>{d.toLocaleDateString(undefined, { weekday: "short" })}</span><b>{d.getDate()}</b>
          </button>
        ))}
      </div>
      <div className="tg-allday" style={cols}>
        <span className="tg-label">all day</span>
        {days.map((d) => (
          <div key={dayKey(d)} className="tg-allday-cell">
            {(() => {
              const all = (byDay.get(dayKey(d)) || []).filter((ev) => ev.allDay || ev.e - ev.s >= DAY);
              const shown = all.length > maxAllDay ? all.slice(0, maxAllDay - 1) : all;
              return (
                <>
                  {shown.map((ev) => (
                    <button key={ev.uid} type="button" className="pill-ev all-day" style={{ "--c": ev.color || "var(--accent)" }}
                      title={ev.title} onClick={() => onOpen(ev)}>{ev.title}</button>
                  ))}
                  {all.length > shown.length && (
                    <button type="button" className="more-ev more-btn" onClick={() => onPickDay?.(d)}
                      title={`${all.length - shown.length} more`}>+{all.length - shown.length}</button>
                  )}
                </>
              );
            })()}
          </div>
        ))}
      </div>
      <div className="tg-scroll" ref={scroller}>
        <div className="tg-body" style={{ ...cols, height: 24 * HOUR }}>
          <div className="tg-hours">
            {Array.from({ length: 23 }, (_, i) => (
              <span key={i} style={{ top: (i + 1) * HOUR }}>{timeLabel(new Date(2026, 0, 1, i + 1)).replace(":00", "")}</span>
            ))}
          </div>
          {days.map((d) => {
            const timed = (byDay.get(dayKey(d)) || []).filter((ev) => !ev.allDay && ev.e - ev.s < DAY);
            return (
              <div key={dayKey(d)} className="tg-col" style={{ "--hour": `${HOUR}px` }} onClick={(e) => slot(e, d)}>
                {layout(timed, d, HOUR).map(({ ev, top, height, left, width }) => (
                  <button key={ev.uid} type="button" className={`tg-ev ${height < 36 ? "short" : ""}`}
                    style={{ top, height, left: `${left}%`, width: `${width}%`, "--c": ev.color || "var(--accent)",
                      // Whole lines of title that fit above the time, so a long title never shows half a line.
                      "--lines": Math.max(1, Math.floor((height - 24) / 17)) }}
                    title={`${timeLabel(ev.s)} ${ev.title}`} onClick={() => onOpen(ev)}>
                    <b>{ev.title}</b><span>{timeLabel(ev.s)}</span>
                  </button>
                ))}
                {sameDay(d, now) && <div className="tg-now" style={{ top: ((now - startOfDay(now)) / 3600000) * HOUR }} />}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

// Places timed events in a day column. Overlapping events share the width side by side.
function layout(events, day, HOUR) {
  const d0 = startOfDay(day).getTime();
  const items = events
    .map((ev) => {
      const s = Math.max(ev.s.getTime(), d0), e = Math.min(ev.e.getTime(), d0 + DAY);
      return { ev, s, e: Math.max(e, s + 15 * 60000) };
    })
    .sort((a, b) => a.s - b.s || b.e - a.e);

  const out = [];
  let cluster = [], colEnds = [], clusterEnd = -Infinity;
  const flush = () => {
    for (const it of cluster) out.push({ ...it, n: colEnds.length });
    cluster = []; colEnds = [];
  };
  for (const it of items) {
    if (it.s >= clusterEnd) { flush(); clusterEnd = -Infinity; }
    let col = colEnds.findIndex((end) => end <= it.s);
    if (col === -1) { col = colEnds.length; colEnds.push(it.e); } else colEnds[col] = it.e;
    cluster.push({ ...it, col });
    clusterEnd = Math.max(clusterEnd, it.e);
  }
  flush();

  return out.map(({ ev, s, e, col, n }) => ({
    ev,
    top: ((s - d0) / 3600000) * HOUR,
    height: Math.max(MIN_HEIGHT, ((e - s) / 3600000) * HOUR - 2),
    left: (col / n) * 100,
    width: 100 / n,
  }));
}
